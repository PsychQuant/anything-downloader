---
name: messenger-e2ee-voice-download
description: |
  從 Facebook Messenger 端對端加密對話（`facebook.com/messages/e2ee/t/...`）取回語音
  訊息的音訊檔。走 safari-browser 在父頁攔截解密後的 Blob。當使用者說「Messenger 的
  語音訊息載不下來」「這段錄音存不下來」「對話框裡在播的音訊要怎麼抓」「Messenger 語音
  下載」時使用；即使沒明講工具也要觸發。
  僅適用於使用者自己收到或送出的訊息；不處理 DRM，也不提供繞過權限的方式。
---

# Messenger 端對端加密語音訊息

## 一句話

**不要試圖進到播放器 iframe 裡面** —— 那是跨來源沙箱，進不去。改在**父頁** hook
`URL.createObjectURL`，解密後的 Blob 會自己送上門。

## 授權分層定位

`browser` 層，但**失效原因與其他 browser 層的站台不同**，不要套用既有直覺。

Zoom 那類是「請求被擋」（403，缺 HttpOnly cookie）；這裡的請求**會成功**，拿到的位元組
是密文。缺的是金鑰不是憑證。所以看到 `--cookies-from-browser` 沒用時，不要往「再補什麼
header」的方向想 —— 那個方向不存在。

## 前置需求

- `safari-browser` 在 PATH，且 Safari 已登入該 Facebook 帳號
- `python3`（base64 還原）
- 選用但建議：`ffmpeg` / `ffprobe`（驗證產出）
- **語音訊息必須在可視範圍內**。Messenger 不會為視窗外的訊息解密，UI 會一直停在
  「載入中……」
- **該分頁必須是 Safari 的前景分頁**。Safari 節流背景分頁，訊息歷史不會延伸載入、
  音訊也不會解密 —— 而且**不會報錯**，只是捲軸的 `scrollHeight` 一直不變。見下方
  「為什麼捲不動」

## 任務追蹤（執行前先建）

用 `TaskCreate` 建下列任務。理由：這條流程有兩個**沉默失敗點** —— 訊息在視窗外時
UI 停在「載入中……」而不報錯；`--url` 多重命中時 safari-browser 會拒絕執行但錯誤訊息
容易被當成別的問題。沒有任務狀態的話，卡在哪一階分不出來。

1. 定位分頁（`safari-browser documents`，確認 `--url` 子字串唯一命中）
2. 捲到目標訊息並使其進入可視範圍
3. 安裝攔截器
4. 觸發播放
5. 取出 Blob 並還原檔案
6. 驗證產出（`file` + `ffprobe`，對照 `record.yaml` 的 `validity`）
7. 重新載入分頁清除攔截器
8. 更新 `record.yaml` 的 `snapshot.last_verified_at`（`verified_by: download`）

第 7 步不可省略 —— 攔截器會在活躍的 Facebook session 上持續累積資料。

## 標準流程

```bash
REC="<語料庫根>/sites/facebook.com/messenger-e2ee-voice"
```

### 1. 定位分頁

```bash
safari-browser documents
```

用 **thread id** 當 `--url` 子字串。只給 `facebook.com` 在同時開著其他 FB 分頁時會
多重命中而失敗：

```
Error: Multiple Safari windows match "facebook.com"
```

### 2. 讓訊息進入可視範圍

新訊息直接捲到即可。**舊訊息要先把歷史載回來** —— Messenger 只在捲到頂端時載入更早的
訊息，一次載幾天份。以下迴圈每輪把捲軸推到頂端觸發載入，直到目標出現：

**每一輪都要重新偵測捲動容器**，不要把它快取在 `window` 上。剛載入時該元素還不存在，
快取寫法會整輪回報 `pane lost`，看起來像頁面壞了，其實只是探測得太早：

```bash
TAB="<thread-id>"

for i in $(seq 1 20); do
  R=$(safari-browser js --url "$TAB" "
  (() => {
    if (document.querySelector('[aria-label=\"音訊滑桿\"]')) return 'FOUND';
    // 每輪重新找：不是左側聊天室清單，用 left 座標區分
    let p = null;
    document.querySelectorAll('div').forEach(e => {
      const r = e.getBoundingClientRect();
      if (e.scrollHeight > e.clientHeight + 100 && e.clientHeight > 250
          && r.left > 360 && r.width > 700) p = e;
    });
    if (!p) return 'pane not ready';   // 訊息串還在載入，下一輪會有
    p.scrollTop = 0;                    // 推到頂端觸發載入更早的訊息
    return 'sH=' + p.scrollHeight;
  })()")
  echo "[$i] $R"; [ "$R" = "FOUND" ] && break; sleep 3
done

# 找到之後務必捲進畫面中央，否則不會解密
safari-browser js --url "$TAB" \
  "document.querySelector('[aria-label=\"音訊滑桿\"]').scrollIntoView({block:'center'}); 'ok'"
```

> `音訊滑桿` / `播放` 是**繁體中文介面**的 aria-label，依 Safari 的語言設定而異
> （英文為 `Audio scrubber` / `Play`）。這是本配方唯一依賴語系的部分。

### 3-5. 安裝攔截器、等待、還原

```bash
"$REC/scripts/grab-voice.sh" "$TAB" imps_0724_recording ~/Downloads
```

腳本會安裝攔截器、輪詢 `window.__adBig`、轉 base64 帶出、還原檔案，並**依 `file` 的
輸出決定副檔名**。等待期間請按下播放。

手動等價流程（腳本失效時的退路）：

```bash
safari-browser js --url "$TAB" --file "$REC/scripts/hook-parent.js"
# 按播放，然後：
safari-browser js --url "$TAB" "JSON.stringify({size: window.__adBig.size, type: window.__adBig.type})"
```

### 6. 驗證（必做）

```bash
file <產出檔>     # 應含 "MPEG ADTS, layer III"
ffprobe -v error -show_entries format=duration,size \
  -of default=noprint_wrappers=1 <產出檔>
```

`duration` 應與 Messenger UI 顯示的長度相符（實測 UI 的秒數與實際容器長度可能差數十秒，
以 `ffprobe` 為準）。

### 7. 清除攔截器

```bash
safari-browser reload --url "$TAB"
safari-browser js --url "$TAB" "String(!!window.__adHooked)"   # 應為 false
```

## 為什麼捲不動（第二個沉默失敗點）

上面的迴圈每輪回報的 `sH=` 應該要一路變大（實測 3397 → 4749 → 5401 → … → 15213，
八輪載回兩週）。**如果數字二十輪都不動，不是迴圈壞了，是分頁在背景。**

Safari 節流背景分頁：訊息歷史不會延伸載入、音訊也不會解密，而且**完全不報錯**。

```bash
safari-browser documents --json    # 看 is_current 是哪一個
```

目標分頁不是前景時，先切過去再跑。這條與「訊息必須在可視範圍」是同一類陷阱的兩個面向
—— Messenger 只為使用者真正看得到的內容做事。

## 為什麼 yt-dlp / curl 不行（核心踩坑）

**不是 403，是密文。** 端對端加密的意思就是 CDN 上的位元組本身已加密，把它抓下來也只是
亂碼。這跟「請求被擋」是**不同類別的失效**，看到 `--cookies-from-browser` 沒用時往
「再補什麼 header」想是死路。

分辨方式：請求成功（HTTP 200、長度合理）但 `file` 認不出容器 → 密文，不是權限問題。

## 為什麼不能單獨開播放器 iframe

播放發生在 `https://www.fbsbx.com/maw_proxy_page/?__cci=<token>` 這個跨來源 iframe 裡。
父頁 `document.querySelectorAll('audio').length` 是 **0**，所以在父頁找音訊元素會一無所獲。

把該 iframe 的 URL 複製出來單獨開成分頁，得到的是空殼：

```
{"title":"Facebook","bodyLen":0,"media":[]}
```

因為金鑰要靠父頁 postMessage 餵進去，離開父頁就什麼都沒有。

## 為什麼 hook 父頁一定有效（可行性的來源）

這不是碰運氣，是同源限制推出來的：

1. blob URL 是 **origin-scoped** —— `blob:https://www.facebook.com/...` 只有
   facebook.com 的文件能載入。
2. 播放器在 `fbsbx.com`，是**不同來源**。
3. 所以父頁不可能用 blob URL 把音訊交給它，只能傳**資料本身**（Blob 物件經結構化複製）。
4. 而那個 Blob 必須先在**父頁 realm** 建立 —— 那正是 `URL.createObjectURL` 與
   `MessagePort.postMessage` 攔得到的地方。

**iframe 進不去，反而證明父頁攔得到。**

## 為什麼副檔名不能信 `blob.type`

實測 Blob 的 MIME 是 `audio/wav`，實際內容卻是 MP3（ID3v2.4 + Lavf58 編碼的
MPEG ADTS layer III，24 kbps / 16 kHz / 單聲道）。副檔名一律依 `file` 的輸出決定。

## 為什麼 `crypto.subtle.decrypt` 不是主要攔截點

同場 hook 了它，**0 命中** —— Messenger 的解密不走 WebCrypto。`hook-parent.js` 仍保留
這個 hook，作用是讓「沒命中」本身可被觀察到：若哪天這裡開始出現數字，代表站方換了實作，
配方要重新探測。

## 為什麼「聊天室資訊 → 檔案」找不到它

那個面板只列**檔案附件**。語音訊息不是檔案附件，不會出現在清單裡（實測該面板列出的是
歷年 PDF）。訊息本身的「更多操作」選單也只有「回覆／收回訊息／釘選／檢舉」，沒有下載。

站方**完全沒有**提供下載入口，這是設計而非疏漏。

## 誠實邊界

- 只處理**使用者自己收到或送出**的訊息 —— 行使既有的存取權，不是取得沒有的權限。
- 只在 `facebook.com/messages/e2ee/` 驗證過。`messenger.com` 網域與非 E2EE 的
  `/messages/t/` 對話**未驗證**，不在 `url_patterns` 內。
- 定位訊息的部分**依 UI 語言而異**（aria-label）。捲回舊訊息的迴圈是 best-effort，
  對話很長時可能要調整輪數。
- `validity.min_bytes` 為 10 KB（≈ 3 秒 24 kbps 音訊），短於此的語音留言會被誤判為
  失敗。本配方的用途是取回值得歸檔的長錄音，接受這個下界。
- `must_produce` 斷言 MP3。若哪天遇到其他容器，**應更新斷言而非放寬** —— 放寬等於關掉
  語料庫的自我驗證。

## 後續處理

取回的音訊要做逐字稿時：

```
bestasr:transcript        → 轉錄成 SRT
bestasr:srt-proofread     → 依領域 context 校對
bestasr:transcript-record → 直接產出可讀的 .md 記錄
```

第三方語音屬 raw 素材，依隱私邊界只留 local 與雲端備份，不進有 remote 的 git repo。

## 驗證紀錄

2026-08-06 實測（一則 2026-07-24 傳送的語音訊息）：於父頁 hook `URL.createObjectURL`
截獲 Blob（5,536,773 bytes，MIME 標示 `audio/wav`），FileReader 轉 base64 帶出
7,382,386 字元後還原。

```
$ file 20260724_1933_錄音.mp3
Audio file with ID3 version 2.4.0, contains:
- MPEG ADTS, layer III, v2,  24 kbps, 16 kHz, Monaural

$ ffprobe -i 20260724_1933_錄音.mp3
Duration: 00:30:45.58, start: 0.000000, bitrate: 24 kb/s
Stream #0:0: Audio: mp3 (mp3float), 16000 Hz, mono, fltp, 24 kb/s
```

同場 `crypto.subtle.decrypt` 命中數 0、`MessagePort.postMessage` 逾 18,000 次呼叫但
未攜帶 Blob —— 唯一命中的是 `URL.createObjectURL`。

**驗證範圍的誠實聲明**：上述流程是**逐步手動執行並驗證**的（產出即上方的 `file` 與
`ffprobe` 輸出）。`scripts/grab-voice.sh` 是把該流程打包成單一指令，其 happy path
**尚未以單次呼叫端到端跑過** —— 收錄當下使用者正在使用 Safari 的其他分頁，而本流程需要
目標分頁位於前景，不宜搶奪焦點。腳本已過 `bash -n`，且其每一段都對應上述已驗證的手動
步驟。下次實跑後請把 `snapshot.verified_by` 改為 `download` 並更新
`last_verified_at`。

本檔的「為什麼捲不動」與「每輪重新偵測捲動容器」兩節，正是打包後試跑時撞出來的 ——
兩者都不報錯，只會安靜地什麼都不發生。
