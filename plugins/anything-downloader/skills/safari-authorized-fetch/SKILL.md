---
name: safari-authorized-fetch
description: |
  借使用者已登入的 Safari session 抓一條需要授權的 URL（簽名 m3u8、HttpOnly cookie 綁定的
  media URL、登入後才給的 JSON API），把 response body 印到 stdout。當 curl / wget /
  agent-browser 對某條 URL 回 401/403，但同一條 URL 在使用者的 Safari 裡點得開時使用。
  也是本 plugin 各站 skill 的共用原語。觸發語句：「curl 403 但瀏覽器可以」「借 Safari
  session 抓」「這條簽名網址抓不到」「fetch via safari」。
---

# 借 Safari session 抓 URL

## 什麼時候需要這個

當一條 URL 滿足：**Safari 裡開得起來，但 curl 回 401/403**。

原因幾乎都是同一個：授權綁在 **HttpOnly cookie** 上。這種 cookie `document.cookie` 讀不到、
`safari-browser cookies get` 拿不到、`yt-dlp --cookies-from-browser` 對 Safari 也常失效。
唯一可行的做法是**讓 Safari 自己在頁面 context 內發 `fetch()`**，因為瀏覽器會自動帶上。

> 先試便宜的：`yt-dlp --cookies-from-browser safari "<url>"`。能過就不用這個 skill。
> 過不了再來。

## 用法

```bash
scripts/fetch_via_safari.sh <分頁-URL-子字串> <要抓的-URL>
```

- 第一個參數是**已登入的分頁**的 URL 子字串（用來定位 session context，例如
  `mixwiththemasters`）。fetch 會在那個分頁的 origin 底下執行。
- Response body 印到 stdout，失敗回非零。

```bash
# 例：抓需要簽章的 master playlist
scripts/fetch_via_safari.sh "mixwiththemasters" "$MASTER_M3U8" > master.m3u8

# 例：抓 WebVTT 字幕再轉 SRT
scripts/fetch_via_safari.sh "example.com" "$VTT_URL" > sub.vtt
ffmpeg -y -i sub.vtt sub.srt
```

## 典型組合技

多數影音站只有 **master playlist** 需要簽章，**variant playlist 與 segment 不需要**。
所以最省事的組合是：

1. 用本 skill 抓 master m3u8（需授權）
2. 從中挑出想要的畫質 variant URL
3. 把 variant URL 丟給 `yt-dlp`（**不需要任何 cookie**）

```bash
MASTER=$(scripts/fetch_via_safari.sh "example.com" "$MASTER_URL")
VARIANT=$(printf '%s\n' "$MASTER" | grep -m1 '^https.*1080')
yt-dlp --hls-prefer-native -f b -o out.mp4 "$VARIANT"
```

這樣只有第一步需要 Safari，後面全部走標準工具鏈，快很多也穩很多。

## 實作上的兩個坑（這支腳本存在的理由）

### 1. `safari-browser js` 不 await Promise

`fetch()` 回的是 Promise，`safari-browser js` 不等它 —— 直接回傳會拿到 `[object Promise]`
或空字串。

解法：把結果 stash 進全域變數再輪詢。

```js
window.__sb_fetch_body = null;
window.__sb_fetch_error = null;
fetch(url).then(r => r.text())
          .then(t => { window.__sb_fetch_body = t; })
          .catch(e => { window.__sb_fetch_error = String(e); });
return "started";
```

然後每 0.5 秒查一次 `__sb_fetch_body` / `__sb_fetch_error`，最多 60 秒。

### 2. `--output` / `--large` 對某些 response 寫 0 bytes

`safari-browser js --output file` 在某些 response 上會寫出空檔。**改用 stdout 重導向
（`> file`）比較穩。**

### 3. JS 用檔案傳，不要用 shell heredoc

URL 裡的 `$`、`&`、反引號會被 shell 或 AppleScript 吃掉。腳本用 Python 的 `json.dumps()`
把 URL 安全嵌進 JS、寫成暫存 `.js` 檔，再用 `safari-browser js --file` 載入。

## 限制

- macOS + Safari only。
- 需要使用者**已經在 Safari 登入**該站，這個 skill 不處理登入。
- 大 response（>1MB）可能被 Safari 的 `do JavaScript` 截斷 —— 適合 playlist / VTT / JSON，
  **不適合直接抓影片二進位檔**。影片本體請走 yt-dlp 或 curl ranged chunk。
- 有些站連 fetch 都擋（同源政策、CSP `connect-src`）。這種情況本 skill 也救不了，
  改找頁面上原生的下載按鈕（見 `zoom-recording-download` 的做法）。
