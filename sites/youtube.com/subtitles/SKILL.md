---
name: yt-subtitle-downloader
description: |
  從 YouTube 影片或播放清單下載已有的字幕（非自動產生），存為 SRT 檔。
  當用戶提到「下載字幕」「YouTube 字幕」「SRT」「yt-dlp 字幕」「播放清單字幕」時使用此 Skill。
  僅適用於影片本身已上傳字幕的情況（非 auto-generated）。
---

# YouTube Subtitle Downloader

從 YouTube 影片或播放清單下載手動上傳的字幕，存為 SRT 格式。

## 適用場景

- YouTube 影片已有上傳者提供的字幕（非 YouTube 自動產生）
- 需要下載整個播放清單的所有字幕
- 需要特定語言的字幕

## 不適用場景

- 影片沒有手動字幕，只有 auto-generated（用 plaud-transcriber 取代）
- 需要翻譯字幕（用 `--write-auto-sub` 搭配翻譯語言，但品質較差）

## 前置需求

- `yt-dlp`（`brew install yt-dlp`）

---

## 任務追蹤（執行前先建）

用 `TaskCreate` 建任務再開工。單支影片時這套很輕，但**播放清單才是常態** —— 清單裡
哪幾支有字幕、哪幾支沒有，只能靠任務狀態記住，否則重跑時會分不清「這支沒字幕」與
「這支還沒抓」。

1. 確認字幕可用性（區分「有上傳字幕」與「只有自動產生」）
2. 確認輸出目錄與命名
3. 下載（清單則每支一個任務）
4. 驗證產出（對照 `record.yaml` 的 `validity`）
5. 更新 `snapshot.last_verified_at`（`verified_by: download`）

## 使用流程

### Step 1：確認字幕可用性

先用一個影片測試，確認有手動字幕：

```bash
# 單一影片
yt-dlp --list-subs "VIDEO_URL" 2>&1 | grep -A10 "Available subtitles"

# 播放清單的第一個影片
FIRST_ID=$(yt-dlp --flat-playlist --print id "PLAYLIST_URL" 2>/dev/null | head -1)
yt-dlp --list-subs "https://www.youtube.com/watch?v=$FIRST_ID" 2>&1 | grep -A10 "Available subtitles"
```

**判斷方式**：
- `Available subtitles` = 手動上傳的字幕（優先使用）
- `Available automatic captions` = YouTube 自動產生（品質較差，通常不用）

如果只有 automatic captions，告知使用者並建議改用 plaud-transcriber。

### Step 2：確認輸出目錄與命名

```bash
# 確認目錄存在
OUTPUT_DIR="使用者指定的路徑"
mkdir -p "$OUTPUT_DIR"
```

**預設命名格式**：
```
{播放清單序號}_{影片標題}.srt
```

yt-dlp output template：
```
%(playlist_index)03d_%(title)s.%(ext)s
```

### Step 3：下載字幕

#### 單一影片

```bash
yt-dlp \
  --skip-download \
  --write-sub \
  --sub-lang LANG \
  --sub-format srt \
  --convert-subs srt \
  -o "$OUTPUT_DIR/%(title)s.%(ext)s" \
  "VIDEO_URL"
```

#### 整個播放清單

```bash
yt-dlp \
  --skip-download \
  --write-sub \
  --sub-lang LANG \
  --sub-format srt \
  --convert-subs srt \
  -o "$OUTPUT_DIR/%(playlist_index)03d_%(title)s.%(ext)s" \
  "PLAYLIST_URL"
```

#### 常用語言代碼

| 代碼 | 語言 |
|------|------|
| `zh-TW` | 繁體中文 |
| `zh-CN` | 簡體中文 |
| `en` | 英文 |
| `ja` | 日文 |
| `ko` | 韓文 |

如果不確定語言代碼，用 Step 1 的 `--list-subs` 查看。

### Step 4：驗證

```bash
# 確認檔案數量
ls "$OUTPUT_DIR"/*.srt | wc -l

# 確認檔案非空
ls -lh "$OUTPUT_DIR"/*.srt | head -10

# 抽查一個檔案內容
head -20 "$OUTPUT_DIR"/001_*.srt
```

---

## 進階選項

### 只下載部分影片

```bash
# 播放清單第 1-10 個
yt-dlp --playlist-items 1-10 ...

# 播放清單第 5 個之後
yt-dlp --playlist-start 5 ...
```

### 同時下載多種語言

```bash
--sub-lang "zh-TW,en"
```

### 檔名清理（移除特殊字元）

```bash
--restrict-filenames
```

加上此旗標會把中文和特殊字元替換為底線，通常不建議（會失去可讀性）。
如果檔名太長或含有 `/` 等問題字元，yt-dlp 會自動處理。

### 如果手動字幕不存在，改用自動字幕

```bash
yt-dlp \
  --skip-download \
  --write-auto-sub \
  --sub-lang LANG \
  --sub-format srt \
  --convert-subs srt \
  -o "$OUTPUT_DIR/%(playlist_index)03d_%(title)s.%(ext)s" \
  "PLAYLIST_URL"
```

注意：自動字幕品質不穩定，下載後可能需要用 transcript-correction skill 校正。

---

## 疑難排解

### 沒有字幕可下載

症狀：`[info] There are no subtitles for the requested languages`

解法：
1. 確認語言代碼正確（`--list-subs` 查看）
2. 確認影片確實有手動字幕（非 automatic）
3. 如果只有 automatic captions，改用 `--write-auto-sub`

### 播放清單中部分影片沒字幕

症狀：部分影片跳過，SRT 數量少於影片數

這是正常的。yt-dlp 只會下載有字幕的影片。下載完後確認哪些缺少：

```bash
# 比對序號找出缺少的
yt-dlp --flat-playlist --print "%(playlist_index)03d %(title)s" "PLAYLIST_URL" > /tmp/all_videos.txt
ls "$OUTPUT_DIR"/*.srt | sed 's/.*\///' | sed 's/_.*//' > /tmp/downloaded.txt
# 人工比對
```

### 檔名含有斜線

YouTube 標題可能含有 `⧸`（全形斜線）或 `/`。yt-dlp 會自動把 `/` 替換為 `⧸`，不會造成問題。

### 速率限制

如果播放清單很大（100+ 影片），可能遇到 YouTube 限速：

```bash
# 加入延遲
yt-dlp --sleep-interval 1 --max-sleep-interval 3 ...
```
