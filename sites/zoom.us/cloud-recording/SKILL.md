---
name: zoom-recording-download
description: |
  從 Zoom 雲端錄影分享連結（`*.zoom.us/rec/play/...` 或 `/rec/share/...`）下載 MP4 影片、
  M4A 音訊與 VTT 逐字稿到本機。走 safari-browser 借使用者已登入的 Safari session。
  當使用者貼出 zoom.us 錄影連結並說「可以下載嗎」「幫我抓下來」「下載這個 Zoom 錄影」
  「這個會議錄影存一下」時使用；即使沒明講「用 safari-browser」也要觸發。
  適用於錄影擁有者有開放下載的情況；沒開放時本 skill 會明確告知拿不到，不做繞過。
---

# Zoom 雲端錄影下載

## 一句話

頁面上有「下載 (N 檔案)」按鈕就 `safari-browser click` 它，一次抓完；**不要試圖 curl
`<video>` 的 src**，那條路必定 403。

## 授權分層定位

Zoom 屬於**第 3 層：cookie 匯不出來**（見 repo 根 README 的分層表）。原因在下面「為什麼
curl 不行」。這決定了唯一可行的路徑是讓 Safari 自己去發請求。

## 前置需求

- `safari-browser` 在 PATH。
- Safari 能開該連結：分享連結本身可存取（若有 passcode，使用者需先在 Safari 手動輸入過）。
- 選用：`ffprobe`（驗證下載結果）。

## 任務追蹤（執行前先建）

開工前用 `TaskCreate` 建下列任務，逐步 `TaskUpdate`。理由：這條流程有一個**沉默失敗點**
—— 步驟 3 點下去之後沒有進度回報，檔案要一分鐘後才出現。沒有任務狀態的話，中途放棄與
還在下載無法區分。

1. 開啟錄影頁並定位分頁（`wN.tM`）
2. 判斷下載權限（`a.download-btn` 是否存在）
3. 觸發下載
4. 驗證產出（`file` + `ffprobe`，逐一對照 `record.yaml` 的 `artifacts`）
5. 更新 `record.yaml` 的 `snapshot.last_verified_at`（`verified_by: download`）

第 2 步判定為「未開放」時，直接結束並把後續任務標為不需要 —— 不要留著看起來像沒做完。

## 標準流程

### 1. 開啟錄影頁

```bash
safari-browser open --new-tab "<zoom-rec-url>"
sleep 6
safari-browser documents | grep -i zoom     # 找出 wN.tM
```

> 使用者常常自己已經開了一個同 URL 的分頁。`--url zoom.us` 這種 targeting 會因為多重
> 命中而失敗，用 `--window N --tab-in-window M` 精確指定。

### 2. 確認有沒有下載權限

```bash
safari-browser snapshot -c --window 1 --tab-in-window 43
```

看有沒有這一行：

```
@e4  a  .download-btn  "下載 (3 檔案)"
```

- **有** → 擁有者已開放下載，往下走。
- **沒有** → 這份錄影只開放線上播放。**告訴使用者拿不到**，唯一替代是螢幕錄製。不要
  嘗試從 m3u8 / blob / MSE buffer 繞。

### 3. 觸發下載

```bash
safari-browser click "a.download-btn" --window 1 --tab-in-window 43
```

一次點擊會把**全部 N 個檔案**同時送進 Safari 的下載佇列，落到 `~/Downloads/`。不會跳
對話框、不會有檔案清單 modal —— 點下去就開始。

典型 3 個檔案（時長相同）：

| 檔名 pattern | 內容 |
|---|---|
| `GMT<YYYYMMDD>-<HHMMSS>_Recording_<W>x<H>.mp4` | 影片 |
| `GMT<YYYYMMDD>-<HHMMSS>_Recording.m4a` | 純音訊 |
| `GMT<YYYYMMDD>-<HHMMSS>_Recording.transcript.vtt` | Zoom 自動逐字稿 |

### 4. 驗證（必做）

下載失敗時 Zoom 會給一個 HTTP 200 的錯誤頁，副檔名照樣是 `.mp4` —— 光看檔案存在會被騙。

```bash
cd ~/Downloads
file GMT*_Recording_*.mp4        # 應為 "ISO Media, MP4 v2"，不是 "HTML document"
ffprobe -v error -show_entries format=duration,size \
  -of default=noprint_wrappers=1 GMT*_Recording_*.mp4
```

MP4 與 M4A 的 `duration` 應該一致。

## 為什麼 curl 不行（核心踩坑）

`<video>` 元素的 src 長這樣：

```
https://ssrweb.zoom.us/replay02/<date>/<UUID>/GMT...-_Recording_1760x900.mp4
  ?response-content-type=video%2Fmp4&data=<hash>&cid=us06&fid=<...>
  &Policy=<base64>&Signature=<...>&Key-Pair-Id=<...>
```

看起來是一條標準的 CloudFront 簽名 URL（`Policy` 內含 `DateLessThan` 到期時間），很容易
誤判成「有 URL 就能抓」。實際上：

```
curl -I  "<signed-url>"                    → HTTP/1.1 403 Forbbiden
curl -r 0-1023 -H "Referer: https://us06web.zoom.us/" "<signed-url>"  → 403 Forbbiden
curl -r 0-1023 -H "User-Agent: <Safari UA>" "<signed-url>"            → 403 Forbbiden
```

- **`Forbbiden` 這個拼字錯誤是辨識特徵** —— 那是 Zoom 自家 edge 的錯誤頁，不是 CloudFront
  的。代表請求連 CDN 都還沒到就被擋了。
- 簽章之外，Zoom edge 還會驗 session cookie，而該 cookie 是 **HttpOnly** —— `document.cookie`
  讀不到、`safari-browser cookies get` 也拿不到。
- 補 Referer 或偽造 Safari UA 都沒用，因為缺的是 cookie 不是 header。

**結論**：這條路沒有 header 組合能救。直接用步驟 3 的按鈕。

## 為什麼不能解析下載按鈕的 href

```html
<a data-v-29f172bc="" href="" class="download-btn"> 下載 (3 檔案) </a>
```

`href` 是空字串、`onclick` 是 `null` —— 網址不在 DOM 裡，是 Vue 用 `addEventListener`
綁的 handler 在執行時才組出來的。所以：

- ❌ 抓 `href` attribute → 空的
- ❌ 解析 page source 找下載連結 → 找不到
- ✅ `safari-browser click` 觸發真正的 handler

這個 pattern（框架綁事件、DOM 上看不到 URL）在現代 SPA 很常見，遇到 `href=""` +
`onclick=null` 的下載按鈕就直接改用 click，不要浪費時間解析。

## 後續處理

Zoom 附的 `.transcript.vtt` 是它自己的即時辨識，品質一般（尤其非英語）。要做正式記錄時，
拿 `.m4a` 重跑會準得多：

```
bestasr:transcript        → 重新轉錄成 SRT
bestasr:srt-proofread     → 依領域 context 校對
bestasr:transcript-record → 直接產出可讀的 .md 記錄
```

## 誠實邊界

- 只處理**擁有者已開放下載**的錄影。沒有下載按鈕就是沒有權限，本 skill 不提供繞過方式。
- 簽名 URL 有到期時間，但那不是限制因素 —— 反正也不能直接抓。
- 僅適合個人離線使用自己有權存取的內容。

## 驗證紀錄

2026-08-03 實測（`us06web.zoom.us/rec/play/...`，36 分 49 秒的會議）：點一次按鈕在約
1 分鐘內取得 82.2 MB MP4、24.7 MB M4A、34 KB VTT，`ffprobe` 兩者 duration 皆
2209.002667 秒，`file` 確認為真實 ISO Media 容器。
