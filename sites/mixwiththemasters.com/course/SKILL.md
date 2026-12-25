---
name: mwtm-download
description: |
  從 Safari 當前播放中的 Mix with the Masters（mixwiththemasters.com）影片下載 1080p/720p/576p MP4 與 WebVTT 字幕（自動轉 SRT），並把整門課彙整成單一 `course.md`（含課程介紹、每部 part 的主題與引用 mix、語意分段的逐字稿）。歸檔到 `references/mix-with-masters/<course-slug>/`。
  當使用者提到「抓 mwtm」「下載 Mix with the Masters」「抓 Jaycen/Chris Lord-Alge/Manny/任何 MwtM 講師的影片」「MwtM 字幕」「MwtM 影片」「抓這部 workshop 的 part N」「整理這門 MwtM 課」「彙整字幕成 markdown」時使用此 skill。
  使用者必須已在 Safari 登入且影片正在播放（`<video>` 元素有 src）。所有網頁存取一律走 `safari-browser`（共用 Safari 登入 session），**不使用 curl/urllib/requests 等爬蟲**。只適合個人離線使用已訂閱內容。
---

# MwtM Download

從 Safari 播放中的 Mix with the Masters 影片抓 1080p MP4 + 英文 SRT（可切換語言/畫質），自動歸檔，並把整門課彙整成單一 `course.md`。

完整一門課的標準流程：

1. **逐 part 下載** — `download_part.sh`（每切到下一個 part 重跑一次）
2. **彙整成 course.md** — `build_course_md.py`（全部 part 抓完後跑一次）

兩個步驟都只透過 `safari-browser` 操作 Safari，沒有額外的爬蟲。

## 核心機制（為什麼這樣做）

MwtM 走 HLS 串流：
- **Master m3u8** URL 帶簽章（`_hash` + `userId`），只能透過 Safari 已登入的 session 存取——curl 不行。
- **Sub-playlists（variant、字幕）與 segments** 不需要簽章，有 URL 就能直接抓——yt-dlp 可獨立下載。
- 字幕是單檔 WebVTT（不是分段），需用 ffmpeg 轉成 SRT。

所以流程分兩段：
1. 透過 Safari session 抓 master m3u8 + 字幕 VTT。
2. 拿到 variant URL 後，yt-dlp 不需 cookie 直接下載影片。

## 前置需求

- Safari 開著 MwtM 影片頁，**且影片正在播放**（未播放時 `<video>.src` 可能為空）。
- `safari-browser`、`yt-dlp`、`ffmpeg`、`python3` 在 PATH。

## 任務追蹤（執行前先建）

開工前用 `TaskCreate` 建任務，逐步 `TaskUpdate`。這條流程比多數站台長，且**每個 part
是獨立的失敗單位** —— 抓到第 5 part 掛掉時，任務狀態是唯一能看出前 4 part 已完成的地方。

1. 取得 master m3u8（借 Safari session；唯一需要瀏覽器的一步）
2. 挑 variant URL
3. **每個 part 各一個任務**：下載 MP4 + 字幕轉 SRT + 驗證產出
4. 彙整 `course.md`
5. 更新 `record.yaml` 的 `snapshot.last_verified_at`（`verified_by: download`）

## 使用方式

### 先設定 `$REC`

底下所有指令都用 `$REC` 指向**本記錄自己的目錄**。設一次，之後沿用：

```bash
REC="<語料庫根>/sites/mixwiththemasters.com/course"
```

`<語料庫根>` 是放著 `sites/` 的那個目錄，也就是 `match.py` 印出的「步驟」路徑裡
`/sites/` 前面那一段。不寫死絕對路徑，因為語料庫可能
被 clone 到任何位置、或以 plugin 形式安裝 —— 硬編的路徑在作者本機以外一律是錯的，而且
錯得很安靜（`No such file or directory` 看起來像環境問題，不像配方問題）。

### 推薦：一行指令

切到音樂 workspace（或任何你想要存檔的目錄），執行：

```bash
"$REC/scripts/download_part.sh"
```

預設輸出到相對路徑 `references/mix-with-masters/<slug>/partN.{mp4,srt}`，英文字幕、1080p。

Flags：

| Flag | 預設 | 說明 |
|------|------|------|
| `--lang <code>` | `en` | 字幕語言代碼（en/zh/ja/fr/it/es/pt） |
| `--quality <N>` | `1080` | 畫質（1080/720/576） |
| `--dest <dir>` | 自動 | 輸出目錄（不指定用相對路徑 `references/mix-with-masters/<slug>/`） |
| `--tab <substr>` | `mixwiththemasters` | Safari tab URL 篩選 |

例：抓中文字幕、720p：
```bash
"$REC/scripts/download_part.sh" --lang zh --quality 720
```

### 失敗 fallback：手動逐步

若 script 失敗（例如使用者已登出、影片未播放、URL 結構變動），依下列步驟除錯：

#### 1. 確認 `<video>.src` 有值
```bash
safari-browser js --url "mixwiththemasters" 'document.querySelector("video") && document.querySelector("video").src'
```
若為空字串，請在 Safari 按播放鍵後再試。

#### 2. 看有哪些字幕軌
```bash
safari-browser js --url "mixwiththemasters" 'JSON.stringify(Array.from(document.querySelector("video").textTracks).map(t=>({lang:t.language,label:t.label,mode:t.mode})))'
```

#### 3. 用 fetch_via_safari.sh 取 master playlist
```bash
"$REC/scripts/fetch_via_safari.sh" "mixwiththemasters" "<master-url>"
```
回傳的 `#EXT-X-MEDIA:TYPE=SUBTITLES` 行裡有每種語言的字幕 m3u8 URL；底下的 `hls_NNN_.m3u8` 是各畫質的 variant。

#### 4. 抓字幕 → 轉 SRT
```bash
SUB_PL=$("$REC/scripts/fetch_via_safari.sh" "mixwiththemasters" "<sub-m3u8>")
VTT_URL=$(printf '%s\n' "$SUB_PL" | grep '\.vtt')
"$REC/scripts/fetch_via_safari.sh" "mixwiththemasters" "$VTT_URL" > /tmp/x.vtt
ffmpeg -y -i /tmp/x.vtt out.srt
```

#### 5. 抓影片
```bash
yt-dlp --hls-prefer-native -f b -o part.mp4 "<variant-url>"
```

## 歸檔慣例

```
references/mix-with-masters/<course-slug>/
├── part1.mp4
├── part1.srt
├── part2.mp4
├── part2.srt
└── ...
```

Slug 從 URL 的 `/playlist/<slug>/part/<N>/` 自動解析。

## 多 part 抓法

MwtM 一個 workshop 通常有 5-10 個 parts。抓完 part 1 後：
1. 使用者在 Safari 切到 part 2 並按播放
2. 重跑 `download_part.sh`
3. Script 會自動偵測新的 part 編號並存成 `part2.{mp4,srt}`

要自動化抓全部 parts 需要 Safari 自動化（切 tab + 點播放鍵），目前 script 不做——手動切更可靠。

## 彙整成 course.md（每門課一定要做）

抓完全部 parts 後，跑 `build_course_md.py` 把整門課壓成一份 markdown：

```bash
cd references/mix-with-masters/<slug>
python3 "$REC/scripts/build_course_md.py"
```

產出 `course.md`，內容：

- 課程標題、副標、講師、總長度、字幕語言、歸檔日期
- Course description（從 overview page 抓的官方介紹）
- Parts overview 表格：`| # | Duration | Topics | Mixes referenced |`
- 每個 part 一節，header 帶主題與引用 mix，逐字稿用 `**[MM:SS]**` 標時間戳

### 為什麼 metadata 要靠 Safari overview page

每個 part 自己的頁面只看得到那 part 的標題；課程介紹、各 part 的主題行、引用了哪些 mix（artist 列表），都只在 course overview page 上：

```
https://mixwiththemasters.com/videos/<slug>
```

注意：
- 用這個**沒有 locale prefix** 的 canonical URL。Server 會根據使用者帳號的語言設定 redirect。英文帳號會看到英文版（內含 `PART 1`、`PART 2` 等錨點，parser 需要這個結構）。
- `/en/<slug>` 這種顯式 locale 形式對 course pages 會 **404**——別用。
- Script 會自動 `safari-browser open <canonical-url>`（如果還沒開），等頁面 load，再讀 `document.body.innerText`。**不用 curl/urllib/任何爬蟲**。
- 帳號要是中文/日文 locale，會抓到對應語言的頁面但 parser 不認得 `PART N` 結構——目前限定英文 locale。Script 偵測到 markers 不在會印出明確錯誤訊息。

### 為什麼用「語意分段」而不是固定時間

固定時間（每 N 秒切一段）會切到句子中間，閱讀體驗破碎。MwtM 的教學節奏有個穩定的訊號：

- Jaycen 講話時的子句停頓 0.5–2 秒（不該切）
- **播音樂讓學生聽**或**討論段落結束**的停頓 ≥ 3 秒（該切）

所以 script 用 SRT cue 之間的 gap 偵測：gap > 3 秒就開新段落。實測對 11 個 parts 都產生語意連貫的分段（intro → 第一首 mix 討論 → 第二首 mix 討論 → ⋯）。

如果某門課特殊（gap 分布不同），可以調 threshold：

```bash
python3 "$REC/scripts/build_course_md.py" --gap 4.0
```

可以先這樣分析 gap 分布找適合的閾值：

```python
import os, sys; sys.path.insert(0, os.path.join(os.environ['REC'], 'scripts'))
from build_course_md import parse_srt
from pathlib import Path
for p in sorted(Path('.').glob('part*.srt')):
    cues = parse_srt(p)
    gaps = sorted([cues[i][0]-cues[i-1][1] for i in range(1, len(cues))], reverse=True)[:6]
    print(p.name, gaps)
```

### CLI flags

| Flag | 預設 | 說明 |
|------|------|------|
| `--dir <path>` | `cwd` | 課程目錄（含 `part*.srt`） |
| `--gap <sec>` | `3.0` | 段落 break 閾值（秒） |
| `--out <name>` | `course.md` | 輸出檔名（在課程目錄底下） |

### 失敗 fallback

若 metadata 抓不到：

1. **「Couldn't read overview tab」**：Safari 沒登入，或 canonical URL 載不出來。手動在 Safari 開 `https://mixwiththemasters.com/videos/<slug>`，確認看得到課程內容，再重跑。
2. **「Page not found」**：slug 寫錯了，或 canonical URL 對該課程不存在（罕見）。檢查 `pwd` 名稱與 URL 的 slug 是否一致。
3. **「doesn't contain expected English markers」**：MwtM 帳號不是英文 locale。在 mixwiththemasters.com 右上角切到 English，重跑。
4. **Parser 漏抓某個 part 的 artists**：通常是 overview page 那行不是「藝人名」格式（例：「Various Artists」、講師獨自示範）。`Mixes referenced` 會顯示 `—`，不影響其他內容。手動編輯 `course.md` 即可。

## 踩坑紀錄

- `safari-browser js` 不 await Promise；`fetch_via_safari.sh` 用 `window.__sb_fetch_body` 全域變數 + 輪詢解決。
- `safari-browser js --output` / `--large` 對某些 response 寫 0 bytes，改用 stdout 重導向 `> file` 更穩。
- yt-dlp 的 `--external-downloader-args "ffmpeg:-t N"` 在 `--hls-prefer-native` 下會被忽略——改想用別的方式限時長。
- 11 分鐘 1080p 約 340 MB（4 Mbps）；整個 workshop 5 parts 可能 1.5-2 GB。
- MwtM 的 course overview URL：用 `https://mixwiththemasters.com/videos/<slug>`（無 locale prefix），server 會根據帳號設定 redirect。`/en/<slug>` 對 course pages 會 404——只有 canonical 與 user-locale 形式有內容。
- 課程介紹和每 part 主題只在 overview page 上，個別 part 頁只有自己那 part 的標題——所以 `build_course_md.py` 必走 overview page。
- **不要用 curl/urllib/requests 等爬蟲存取 mixwiththemasters.com**。所有 page fetch 一律走 `safari-browser`，借用使用者已登入的 Safari session。`fetch_via_safari.sh` 與 `build_course_md.py` 內部都用 `subprocess.run(["safari-browser", ...])`。

## ToS 提醒

MwtM 是付費訂閱服務。此 skill 僅協助訂閱使用者離線觀看，不得分享。
