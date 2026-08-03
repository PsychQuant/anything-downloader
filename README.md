# anything-downloader

把「登入後才看得到的影音」抓成本地檔案的 Claude Code skill 集合。

## 這個 repo 的組織原則

**不是按站台分類，是按「授權怎麼拿」分層。**

寫了幾個站之後會發現：站台看起來全都不一樣，但真正的變異只有一個軸 —— 你要怎麼證明
自己有權存取。而這只有三種答案。授權拿到之後，下載那半段幾乎都一樣（`yt-dlp` 吃
HLS/DASH、`curl` ranged chunk 吃單一 MP4），沒什麼好抽象的。

| 層 | 判準 | 做法 | 現有例子 |
|---|---|---|---|
| **L1 免授權** | 匿名開無痕視窗也看得到 | `yt-dlp` 直接吃 | `yt-subtitle-downloader` |
| **L2 cookie 匯得出來** | `yt-dlp --cookies-from-browser` 過得了 | 同上，加 cookie 參數 | `goldcast-video-download` |
| **L3 cookie 匯不出來** | HttpOnly cookie，或站方 edge 有二次檢查 | 讓瀏覽器**自己**發請求 | `mwtm-download`、`zoom-recording-download` |

### 加新站的判斷流程

```
1. yt-dlp "<url>"                          → 過了就是 L1，收工
2. yt-dlp --cookies-from-browser safari    → 過了就是 L2，收工
3. 到這裡就是 L3，再分兩種：
   a. 頁面上有原生下載按鈕  → safari-browser click 它（最省事，見 zoom-recording-download）
   b. 沒有，但有簽名 media URL → safari-authorized-fetch 抓 manifest，
                                 再把 variant 丟給 yt-dlp（見 mwtm-download）
```

**永遠先試 1 和 2。** L3 的成本高一個數量級，不要一開始就跳過去。

### L3 的兩個共通踩坑

這兩個坑每個 L3 站都會踩，寫在 `safari-authorized-fetch` 裡：

- `safari-browser js` **不 await Promise** —— `fetch()` 的結果要 stash 到全域變數再輪詢。
- `safari-browser js --output` 對某些 response **寫出 0 bytes** —— 改用 stdout 重導向。

還有一個辨識訣竅：**看 403 頁面是誰發的**。如果錯誤訊息拼字奇怪（Zoom 是 `Forbbiden`），
那是站方自家 edge，代表請求連 CDN 都沒到，補 header 沒用、缺的是 cookie。

## 內含 skills

| Skill | 對象 | 層 |
|---|---|---|
| `zoom-recording-download` | Zoom 雲端錄影（MP4 + M4A + VTT） | L3a |
| `mwtm-download` | Mix with the Masters（含 course.md 彙整） | L3b |
| `goldcast-video-download` | Goldcast webinar / 研討會錄影 | L2 |
| `yt-subtitle-downloader` | YouTube 既有字幕（非自動產生） | L1 |
| `safari-authorized-fetch` | 共用原語：借 Safari session 抓 URL | L3 基礎 |

## 安裝

```bash
claude plugin marketplace add ~/Developer/anything-downloader
claude plugin install anything-downloader@anything-downloader
```

## 相依

- `safari-browser`（L3 必需）—— 來自 `psychquant-claude-plugins`
- `yt-dlp`、`ffmpeg`、`python3`

## 刻意不收的東西

以下都會下載檔案，但**不是**同一件事，收進來只會讓這個 repo 的邊界糊掉：

| 排除 | 理由 |
|---|---|
| `drive-download` | 檔案增量同步，不是影音；綁 `gws` OAuth 與特定研究資料夾 |
| `icloud-video-archive` | 是把本地檔案搬去 iCloud，方向相反 |
| `edupsy-downloader` | 綁 educator 教學專案的目錄結構 |
| `plaud-transcriber:plaud-download` | 是轉錄 workflow 的一環，不獨立 |
| `safari-scraper` | 網頁 mirror，不是媒體檔 |

之後若某個真的變成通用的，再搬進來。

## 誠實邊界

只處理**使用者本來就有權存取**的內容 —— 自己的會議錄影、已訂閱的課程、公開的 webinar。
遇到站方沒開放下載的（例如沒有下載按鈕的 Zoom 錄影），各 skill 一律明講拿不到，不提供
繞過 DRM 或權限控制的做法。
