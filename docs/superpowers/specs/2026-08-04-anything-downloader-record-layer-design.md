# anything-downloader 記錄層設計

日期：2026-08-04
狀態：已核准，待實作計畫

## 1. 問題

2026-08-03 建立的 `anything-downloader` v0.1.0 是「N 個手寫的站台 SKILL.md」。這個形狀有兩個
問題：

1. **不可驗證。** 沒有任何機制能回答「這筆配方現在還準嗎」。站台改版後，SKILL.md 會安靜地
   繼續存在並給出錯誤指示。
2. **不可累積。** 每加一站就是一次手寫，而且新寫的 skill 會佔用常駐 context。外部貢獻無處可放。

目標形狀：一個**可驗證、可共享、越用越準**的下載配方語料庫，加上一個入口 skill 負責查詢與
執行。參考 `livedocs`（不靠預建索引，執行時取得事實）與 `live-submission-guidelines`
（可驗證 provenance 的一手來源語料庫）。

## 2. 已定的四個決定

| # | 決定 | 理由 |
|---|---|---|
| 1 | 記錄 = 結構化 metadata + skill 形式的步驟 | 可驗證的部分用 schema 鎖住；操作步驟需要判斷力，鎖不住也不該鎖 |
| 2 | 公開 repo，接受外部 PR | 需要明確收錄標準與 CI（見 §5） |
| 3 | 3 個註冊 skill + corpus 內不註冊的步驟檔 | 每個註冊 skill 的 description 常駐 context；corpus 要能無限長大 |
| 4 | 樂觀執行 + 斷言絆線 + 失敗自癒 | 下載有即時地面真相（見 §3），不需要 cron |

## 3. 核心洞察：下載有即時地面真相

`live-submission-guidelines` 必須靠 `verify.py` 定期重抓 + hash diff，因為投稿須知**沒有**
即時地面真相 —— 讀了一份須知無法得知它是否過期，只能重抓比對。

下載**有**：檔案要嘛是合法的媒體容器、要嘛是錯誤頁。因此 `validity` 斷言身兼兩職：

- **入庫檢查** —— 這次下載成功了嗎
- **過期偵測器** —— 配方還準嗎

推論：**語料庫在正常使用中自我驗證**。每次成功下載即一次 verify，順手更新 `last_verified_at`。
不需要 cron，也不該有 —— 驗證一筆 Zoom 配方要真的下載 82 MB。

這個位置比 `live-submission-guidelines` 好，而且是白拿的：它想要而拿不到。

### 借來的失效模式

`venue.schema.json` 的 `fetch.validity` 註解記錄了一個關鍵陷阱：

> bot 挑戰頁會以 HTTP 200 回傳空殼，對它取 hash 會得到穩定不變的值 —— freshness 檢查於是
> 永遠說「沒變動」，而實際上什麼都沒監看。

下載端有**完全同構**的失效：Zoom 下載失敗時回 HTTP 200 的錯誤頁，副檔名照樣是 `.mp4`。
只檢查「檔案存在」或「size > 0」會被騙。所以 `validity` 必須斷言**內容形態**（`file` 輸出
含 `ISO Media`）而非僅長度 —— 對應 `must_contain` + `min_extracted_chars` 兩者缺一不可的
教訓。

## 4. 記錄結構

一筆記錄是一個目錄，含兩個檔案：

```
sites/<domain>/<variant>/
├── record.yaml     ← schema 強制，CI 驗
└── SKILL.md        ← 步驟，agent 讀，含 TaskCreate
```

### 4.1 `record.yaml` 欄位

```yaml
schema_version: 1
id: zoom.us/cloud-recording        # <domain>/<variant>，穩定 slug
status: active                     # 見 §4.1.1
access_basis: owner                # owner | subscriber | public  ← 見 §5

match:
  url_patterns:                    # 正則；download-from 用它挑記錄
    - '^https://[a-z0-9-]+\.zoom\.us/rec/(play|share)/'

auth:
  tier: browser                    # http | cookies | browser
  http_viable: false
  failure_mode: >                  # 失敗長什麼樣，讓後人一眼認出
    簽名 URL 直接 curl 回 403 Forbbiden。拼字錯誤是 Zoom 自家 edge 的辨識特徵，
    代表請求連 CDN 都沒到；缺的是 HttpOnly cookie 不是 header，補任何 header 都無效。
  requires: [safari-browser]

artifacts:                         # 預期產出清單
  - {id: video,      kind: video,    optional: false}
  - {id: audio,      kind: audio,    optional: true}
  - {id: transcript, kind: subtitle, optional: true}
  # 用途：讓「只拿到 1 個檔案但預期 3 個」可被偵測。缺少非 optional 的產出
  # 即為失敗；缺少 optional 的只記錄不報錯。

validity:                          # 產出斷言 = 過期偵測器
  must_produce: "ISO Media"        # 必填。`file` 輸出須包含此字串
  min_bytes: 1000000               # 必填。見下方「兩者皆必填」
  probe: ffprobe                   # 選配：duration 須 > 0

snapshot:
  first_recorded_at: 2026-08-03
  last_verified_at: 2026-08-03     # staleness = now − 此值
  verified_by: manual              # manual | download（download = 正常使用中自動更新）

refresh:
  check_every: P6M                 # verify-recipes 據此點名，不自動重跑

notes: >
  自由文字，放不進其他欄位的脈絡。
```

#### 4.1.1 `status` 的四個值

四者不可合併 —— 它們對 `download-from` 的意義完全不同：

| 值 | 意義 | `download-from` 的行為 |
|---|---|---|
| `active` | 配方已知可行 | 直接執行 |
| `broken` | 曾經可行，`validity` 最近失敗過，尚未修好 | 跳過配方，直接跑探測階梯 |
| `not_available` | 站方不開放，依 §5 標準不予收錄繞過方式 | 立即回報拿不到，**不跑探測**（省時且不留無謂痕跡） |
| `superseded` | 已被另一筆記錄取代（需填 `superseded_by`） | 轉向新記錄 |

把 `broken` 與 `not_available` 混為一談會造成實際損害：前者該重試，後者重試是浪費且對站方
無禮。

#### 4.1.2 `validity` 兩個欄位皆必填

`must_produce` 與 `min_bytes` **不可只填其一**。理由是 §3 那個借來的教訓的直接推論：

- 只有 `min_bytes` → 擋不住「夠大的錯誤頁」。`live-submission-guidelines` 實測
  psychometricsociety.org 的 404 頁有 28 KB，比某些真實頁面還大。
- 只有 `must_produce` → 擋不住「型別對但內容截斷」的半截檔案。一個 4 KB 的 MP4 表頭
  仍會被 `file` 認成 `ISO Media`。

兩個斷言擋的是不同的失效，缺一不可。

### 4.2 `unknown` 是一級公民

「查過，這站沒開放」與「還沒查」必須可區分。留空會讓後人以為是漏抓，於是重複去查一次不
存在的東西。查過而拿不到的站**仍然入庫**：

```yaml
id: example.com/lecture
status: not_available
access_basis: subscriber
access:
  status: not_available
  checked: 2026-08-04
  note: 站方用 Widevine DRM；依 §5 收錄標準不予收錄繞過方式。
```

Schema 規則：`status` 非 `active` 時，`access.checked` 必填。

### 4.3 `SKILL.md`

寫成 Claude skill 的形式（frontmatter + 觸發條件 + progressive disclosure），但**不註冊**
—— 由 `download-from` 讀入。內容是操作步驟與踩坑，即那些鎖不進 schema 的判斷。

**硬性要求：必須指示執行時用 `TaskCreate` 建任務。** 下載是多步驟流程（開頁 → 判斷授權 →
觸發 → 驗證產出 → 歸檔），中途失敗時要看得出停在哪一步。

## 5. 收錄標準

> 這份語料庫記錄的是**如何行使你本來就有的存取權**，不是如何取得你沒有的權限。

| 收 | 不收 |
|---|---|
| 自己的會議錄影、已訂閱內容、公開 webinar | 繞過 DRM（Widevine / FairPlay 等） |
| 站方自己提供下載功能的 | 繞過付費牆或權限控制 |
| 借使用者已登入的 session | 大量或自動化抓取；共享帳號憑證 |

`access_basis` 設為必填，目的是讓這條線在 PR review 時**可問可答**，而不是事後爭論。

具體反例：Zoom 錄影沒有下載按鈕時，從 MSE buffer 挖 —— 拒收。沒有按鈕即擁有者未開放，
繞過它就是繞過權限控制。這類站台以 `status: not_available` 入庫（見 §4.2）。

## 6. 三個註冊 skill

| Skill | 職責 |
|---|---|
| `download-from` | 認網址 → 掃 `sites/*/*/record.yaml` 的 `match.url_patterns` → 命中則載入 `SKILL.md` 執行並驗 `validity`；未命中或 validity 失敗則跑探測階梯 |
| `add-download-recipe` | 收錄新站：探測 → 填 `record.yaml` → 寫 `SKILL.md` → 跑 validate → 提議開 PR。類比 `add-venue` |
| `verify-recipes` | 依 `refresh.check_every` 與 `last_verified_at` 點名過期配方。**不自動重跑下載** |

### 6.1 核心迴圈

```
download-from <url>
  │
  ├─ 掃 sites/ 找 match.url_patterns 命中的記錄
  │    │
  │    ├─ 命中 → 載入該目錄的 SKILL.md 照做
  │    │          │
  │    │          ├─ validity 過 → 更新 last_verified_at（verified_by: download）
  │    │          └─ validity 掛 → 判定「配方失效」，落到探測階梯
  │    │
  │    └─ 未命中 → 探測階梯
  │                 │
  │                 ├─ yt-dlp 直接可行？             → tier: http
  │                 ├─ yt-dlp --cookies-from-browser？ → tier: cookies
  │                 └─ 皆否                          → tier: browser
  │                         ├─ 頁面有原生下載鈕 → click（最省事）
  │                         └─ 否則 borrow session 抓 manifest，variant 交給 yt-dlp
  │
  └─ 成功 → 寫或更新 record.yaml + SKILL.md，提議開 PR
```

**探測階梯必須由便宜到貴。** browser tier 成本高一個數量級，且會留下額外網路痕跡；不可
跳過前兩階直接用。

## 7. 既有 5 個 skill 的去向

| 現況（v0.1.0） | 去向 |
|---|---|
| `zoom-recording-download` | `sites/zoom.us/cloud-recording/` |
| `mwtm-download` | `sites/mixwiththemasters.com/course/`（`scripts/` 一併搬；`course.md` 彙整是站台專屬後處理） |
| `goldcast-video-download` | `sites/goldcast.io/on-demand/` |
| `yt-subtitle-downloader` | `sites/youtube.com/subtitles/` |
| `safari-authorized-fetch` | 降為 `lib/fetch_via_safari.sh`；其 SKILL.md 的兩個踩坑併入 `download-from` 的 browser tier 段落 |

最後一列的理由：它是一支腳本加兩個踩坑，不是決策程序，不值得佔一個註冊 skill 名額。

搬遷後 v0.1.0 的 `plugins/anything-downloader/skills/` 只剩三個入口 skill。

## 8. 錯誤處理

| 情境 | 行為 |
|---|---|
| `validity` 斷言失敗 | 報「配方失效」而非「下載失敗」。兩者不可混報 —— 後者可能只是網路問題，不該觸發配方重寫 |
| 探測階梯全敗 | 明確回報拿不到，並寫入 `status: not_available` 記錄（§4.2），讓下一個人不必重踩 |
| 記錄命中多筆 | 視為 `url_patterns` 寫太寬，報錯而非任選一筆。由 §9 的測試防範 |
| browser tier 但 `safari-browser` 不在 PATH | 前置檢查即失敗，不要走到一半才發現 |

## 9. 測試

- `validate.py` —— schema 驗證 + lint：
  - `access_basis` 必填
  - `status` 非 `active` 時 `access.checked` 必填
  - `status: superseded` 時 `superseded_by` 必填
  - `validity.must_produce` 與 `validity.min_bytes` **兩者皆必填**（理由見 §4.1.2）
  - `match.url_patterns` 至少一條，且須為合法正則
- **URL → record 比對測試** —— 給一組網址，斷言選中正確記錄。防止 `url_patterns` 寫太寬
  互相搶。每新增一筆記錄須附至少一個正例網址。
- CI 對 `auth.tier: browser` 的記錄標記 `NEEDS_AGENT` 而非假裝通過 —— 沿用
  `live-submission-guidelines` 的紀律：靜默略過等於謊報。

## 10. 不做（YAGNI）

- **不做索引產生器。** 先直接掃 `sites/*/*/record.yaml`。記錄數量到會痛的程度再說。
- **不做 cron 驗證。** §3 已說明理由。
- **不做下載引擎。** `yt-dlp` 與 `curl` 已足夠；本專案的價值在配方不在傳輸。
- **不收非影音的下載器**（Google Drive 同步、網頁 mirror 等）。理由見 v0.1.0 README 的
  「刻意不收的東西」，維持邊界清楚。
