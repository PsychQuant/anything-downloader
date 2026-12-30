# anything-downloader

下載配方的一手語料庫。記錄「某個站台的影音要怎麼抓下來」，可驗證、可共享、越用越準。

## 為什麼是語料庫而不是一堆說明文件

一份手寫的「怎麼從 X 下載」文件，寫完的那一刻就開始腐爛，而且**沒有任何機制能告訴你它
爛了**。站台改版之後，文件安靜地繼續存在並給出錯誤指示。

這個 repo 的每筆記錄都帶著可機器檢查的斷言與最後驗證日期。配方失效時，斷言會當場失敗，
而不是等使用者困惑地照著做。

### 核心：下載有即時地面真相

驗證一份文件是否過期，只能重新抓來比對 —— 讀了它並不會知道它錯了。

下載不一樣：**檔案要嘛是合法的媒體容器，要嘛是錯誤頁。** 所以每筆記錄的 `validity`
斷言身兼兩職：

- 這次下載成功了嗎
- 這筆配方還準嗎

推論是這個 repo 的關鍵設計：**語料庫在正常使用中自我驗證**。每次成功下載就更新一次
`last_verified_at`，不需要 cron，也不該有 —— 驗證一筆 Zoom 配方要真的抓 82 MB。

## 結構

```
sites/<domain>/<variant>/
├── record.yaml     ← 可驗證的部分（授權層、產出斷言、provenance）
└── SKILL.md        ← 操作步驟與踩坑（需要判斷力，鎖不住也不該鎖）

plugins/anything-downloader/skills/     ← 只有 3 個註冊 skill
├── download-from/                      入口
├── add-download-recipe/                收錄新站
└── verify-recipes/                     新鮮度盤點
plugins/anything-downloader/{scripts,lib,schema,sites}    ← symlink，指回 repo 根目錄的本體

schema/recipe.schema.json               記錄結構
scripts/{validate,match,verify_recipes}.py
lib/fetch_via_safari.sh                 借 Safari session 抓 URL
```

**plugin 目錄裡的四個 symlink 不是重複檔案，不要刪。** 從 GitHub 安裝時只會複製
`plugins/anything-downloader/`，symlink 會在那時換成實際內容 —— 少了它們，裝出來的
plugin 就沒有語料庫。skill 因此用 `"${CLAUDE_PLUGIN_ROOT}/scripts/..."` 查語料庫，不往上找
`../../`；收錄與寫回記錄的指令則在這個 repo 的 checkout 根目錄執行。

Windows 的 Git 預設可能不建立 symlink（`core.symlinks=false`），四個連結會變成純文字檔，
安裝仍然回報成功但查不到任何配方。加入 marketplace 或 clone 之前，先開啟開發者模式並執行
`git config --global core.symlinks true`。

**註冊 skill 刻意只有 3 個。** 每個註冊 skill 的 description 都常駐在 context 裡；把每個
站台都註冊成 skill 會讓 context 成本隨站數線性成長。語料庫則可以無限長大 —— 100 站仍然
只有 3 筆 description。

## 授權分層

站台看起來全都不一樣，但真正的變異只有一個軸：**你要怎麼證明自己有權存取。** 探測必須
由便宜到貴，不可跳級。

| `auth.tier` | 判準 | 做法 |
|---|---|---|
| `http` | 匿名可取 | `yt-dlp` 直接吃 |
| `cookies` | cookie 匯得出來 | `yt-dlp --cookies-from-browser` |
| `browser` | HttpOnly cookie，或站方 edge 有簽章以外的二次檢查 | 讓瀏覽器自己發請求 |

`browser` 層再分兩種，差別很大：

- **頁面自己有下載按鈕** → `safari-browser click` 它。最省事。
- **只有簽名的 media URL** → 借 session 抓 manifest，variant 交給 `yt-dlp`（那步不需要
  任何 cookie）。

### 辨識訣竅

**看 403 是誰發的。** 錯誤訊息拼字奇怪（Zoom 把 Forbidden 拼成 `Forbbiden`）通常是站方
自家 edge，代表請求連 CDN 都沒到 —— 缺的是 cookie 不是 header，補 Referer 或偽造 UA 是
浪費時間。

**HTTP 200 不等於成功。** bot 挑戰頁與錯誤頁都回 200，而且錯誤頁的內容穩定不變 —— 若拿
它去算 hash 做新鮮度檢查，會永遠回報「沒變動」而實際上什麼都沒監看。這就是為什麼
`validity` 要斷言內容形態而非僅長度。

## 用法

```bash
# 查某個網址有沒有配方
python3 scripts/match.py "https://..."

# 驗證整個語料庫（schema + lint + 跨記錄碰撞）
python3 scripts/validate.py

# 盤點新鮮度
python3 scripts/verify_recipes.py --stale

# 測試
python3 -m pytest tests/ -q
```

安裝成 plugin：

```bash
claude plugin marketplace add <此 repo>
claude plugin install anything-downloader@anything-downloader
```

## 收錄標準

> 這份語料庫記錄的是**如何行使你本來就有的存取權**，不是如何取得你沒有的權限。

| 收 | 不收 |
|---|---|
| 自己的會議錄影、已訂閱內容、公開 webinar | 繞過 DRM（Widevine / FairPlay 等） |
| 站方自己提供下載功能的 | 繞過付費牆或權限控制 |
| 借使用者已登入的 session | 大量或自動化抓取；共享帳號憑證 |

`access_basis`（`owner` / `subscriber` / `public`）是必填欄位，作用是讓這條線在 PR review
時**可問可答**，而不是事後爭論。

**拿不到的站台也要入庫**，用 `status: not_available` 加 `access.checked`。「查過，站方不
開放」與「還沒查」若無法區分，後人會重複去查一次不存在的東西。

### 貢獻須知

- **`examples` 必須去識別化。** 很多站的分享連結**本身就是憑證** —— Zoom 的
  `/rec/share/<token>` 任何人拿到就能看。這是公開 repo，真實網址不得寫進去。
- **`last_verified_at` 只填你真的驗過的日期。** 沒實跑就不要填今天。整個語料庫的價值
  建立在這個數字不說謊上。
- `auth.tier: browser` 的記錄 CI 無法自動驗證，會標成 `NEEDS_AGENT`。PR 請附上實際跑過
  一次的產出（`file` 與 `ffprobe` 輸出）。

詳細流程見 `add-download-recipe` skill。

## 現有記錄

| 記錄 | 層 | 產出 |
|---|---|---|
| `zoom.us/cloud-recording` | browser（原生下載鈕） | MP4 + M4A + VTT |
| `mixwiththemasters.com/course` | browser（借 session 抓 manifest） | MP4 + SRT + course.md |
| `goldcast.io/on-demand` | cookies | MP4 |
| `youtube.com/subtitles` | http | SRT |

其中只有 `zoom.us/cloud-recording` 是在本記錄層規範下實跑驗證過的；另外三筆搬遷自
`che-claude-config`，`last_verified_at` 取各自的最後編輯日，是上界而非驗證日（記錄的
`notes` 有註明）。

## 刻意不收的東西

以下都會下載檔案，但不是同一件事，收進來只會讓邊界糊掉：Google Drive 增量同步、
把本地檔案搬去 iCloud（方向相反）、綁特定專案目錄結構的下載器、轉錄 workflow 的一環、
網頁 mirror。

## 設計文件

`docs/superpowers/specs/2026-08-04-anything-downloader-record-layer-design.md`
