# 系統設定說明（SETUP）

> 每次修改系統都要同步更新這份文件。最後更新：2026-11-24（新增每日盤後籌碼整理 after_market.json）

本存放庫 `sam1342139-a11y/stock-prices` 是**公開的**。
**只放市場公開資料，不放任何客戶或個人持股資料；不放密碼或 API 金鑰。**

## 共同規則
- **Claude 回覆給使用者的訊息一律用繁體中文**；程式碼與 commit 可用英文（完整工作規則見根目錄 `CLAUDE.md`）
- 只放市場公開資料，不放任何客戶或個人持股資料
- API 金鑰只從 GitHub Secrets 讀（程式透過環境變數取得）
- 檔名一律英文
- 每個輸出 JSON 都有 `generated_at_utc`、`problems`（抓不到的原因）、`sources`（來源名稱與網址）
- 抓不到不估算，寫進 `problems`
- 每支程式都能加 `--dry-run` 執行：輸出改寫到 `.dryrun/`（不進版控），不動正式檔案

## 系統架構

| 功能 | 執行時間（台灣） | 程式 | 輸出 |
|---|---|---|---|
| 每日美股收盤價 | 週二～六 05:45（06:45、09:15 備援，美股收盤後已有完整資料就略過） | `fetch_prices.py` | `latest.json`（26 檔） |
| FCN 燈號監控 | 股價抓完後自動接著執行（同一收盤日只寄一封） | `fcn-monitor/monitor.py` | 寄 Email |
| 總經數據 | 週二～六 05:50（06:50、09:25 備援） | `macro/fetch_macro.py` | `macro/macro.json` |
| 總經儀表板（FCN「總經」分頁） | 同上，接在總經數據後面 | `macro/fetch_dashboard.py` | `macro/dashboard.json` |
| **匯率位置** | 週二～六 05:55（06:55、09:35 備援） | `fx/fetch_fx.py` | `fx/position.json`、`fx/history/*.csv` |
| 財報日曆 | **自動排程已停用**，只能手動執行 | `calendar/fetch_earnings.py` | `calendar/earnings.json` |
| **市場風險燈號** | 週二～六 06:05（07:05、09:45 備援） | `regime/fetch_regime.py` | `regime/regime.json`、`regime/history.csv`、`regime/spy_history.csv` |
| **台股每日資料** | 平日 17:30（沒抓到最新日期，18:00 再試一次） | `tw/fetch_tw.py` | `tw/latest.csv`、`tw/revenue.csv`、`tw/meta.json` |
| **台股模型資料＋水位燈號** | 平日 18:30（21:30、23:30 備援） | `tw-models/update_daily.py`、`fetch_us_market.py`、`regime_tw.py` | `tw-models/data/daily/`、`tw-models/latest/regime_tw.json` |
| **盤後籌碼整理** | 平日 18:30 排程內 | `tw-models/after_market.py` | `tw-models/latest/after_market.json` |
| **33 檔觀察名單評分** | 平日 18:30 排程內 | `tw-models/models.py --screen` | `tw-models/latest/old_screen.json` |
| **模擬資金追蹤** | 平日 18:30 排程內 | `tw-models/paper.py` | `tw-models/paper/latest.json`（含最近 30 筆 recent_trades）、`nav.csv`、`trades.csv`（每筆模擬成交，只追加）、`docs/PAPER.md` |
| **大盤總覽** | 每個平日 18:30 排程內 | `tw-models/market_overview.py` | `tw-models/latest/market_overview.json`（大盤位置、籌碼、市場寬度、資料健康燈號） |
| **波段／長期名單** | 每個平日 18:30 排程內都重算（波段名單每週換一次，以最近一週的最後一個交易日計算） | `tw-models/models.py --latest` | `tw-models/latest/swing.json`、`long.json`、`core_satellite.json` |

排程設定都在 `.github/workflows/`。所有排程寫入 main 時都會「先合併最新版本再推送，失敗重試 5 次」，避免互相衝突。
每個排程各自一個 concurrency 群組（2026-12-15 起，原本幾個排程共用 `write-main`）：GitHub 同一群組只保留一個「等待中」的執行，共用群組時後排進來的排程會把別的排程擠掉（12/12 update-prices 就是這樣被取消）。

### 晨間補跑（外部定時服務觸發，2026-12-15 起）
GitHub 內建排程（schedule）在 2026-12 多次延遲 12～15 小時或整批沒觸發，所以早上改由**外部定時服務（cron-job.org）**呼叫 `morning-kick` 工作流程；GitHub 內建排程保留當備援（重複執行沒關係，資料已新會自動略過）。
- `update-fcn-feeds`（2026-12-21 修正，測試版 `update-fcn-feeds-test` 已驗證）：①備援那次先抓最新 main，當天（台灣日期）已存過就跳過；②存檔衝突時先中止、再保留這次的新檔重試（之前 12/18～12/21 備援都因衝突失敗寄信）；③法說會行事曆步驟最多 20 分鐘；④Nasdaq 財報日曆連續 3 天抓不到就其餘日期跳過並寫進 problems（12/18 起 Nasdaq 對 GitHub 一直逾時，原本會空等約 4 小時；美股財報日期要另找來源）。測試版只在推送 `RUN_FEEDS_TEST` 或手動時執行，不推送、不改 main
- `morning-kick`（`lib/morning_kick.py`）：檢查 `latest.json`、`macro/macro.json`、`fx/position.json`、`regime/regime.json` 是否在今天台灣 05:00 之後更新過；沒有的依序觸發 update-prices → update-macro → update-fx → update-regime（一個跑完再下一個，避免撞 Twelve Data 每分鐘額度）。最後檢查 `latest.json` 是否 `complete` 且資料日＝前一個美股交易日（跳過週末與 NYSE 休市日，休市日清單在程式裡，每年底要補下一年），不是就寄信提醒。手動執行可勾「force」全部重跑。不寫入任何檔案。
- 外部服務設定（只做一次，權杖不放進存放庫）：
  1. GitHub → 右上頭像 → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token：Repository access 選 **Only select repositories → stock-prices**；Permissions → Repository permissions → **Actions: Read and write**（其他都不要開）；期限建議 1 年，到期前要換新。
  2. cron-job.org 註冊 → Create cronjob：URL `https://api.github.com/repos/sam1342139-a11y/stock-prices/actions/workflows/morning-kick.yml/dispatches`；Schedule 選自訂，時區 **Asia/Taipei**，星期二～星期六，**05:40**；Advanced → Request method **POST**；Headers：`Authorization: Bearer <權杖>`、`Accept: application/vnd.github+json`、`X-GitHub-Api-Version: 2022-11-28`；Request body：`{"ref":"main"}`。
  3. 再建一個一樣的，時間 **06:50**（第二次檢查；第一次已補好就只檢查不重跑）。
  4. 成功時 GitHub 回 204（cron-job.org 會顯示成功）；可在 GitHub → Actions → morning-kick 看到執行紀錄。
- 限制：外部服務本身沒呼叫成功時不會寄信（GitHub 內建排程仍是備援）；權杖到期要記得換。
共用工具在 `lib/common.py`。

## 各功能說明

### FCN 晨間用資料檔（fcn/）與 email 通知
- `fcn/prices_checked.json`：`update-prices` 抓完 `latest.json` 後由 `fcn/check_prices.py` 檢查（終值修正、拆合股、±25% 請留意、國泰世華牌告匯率），欄位見 `docs/FCN_FEEDS.md`
- `fcn/split_adjust.json`：同一個排程接著由 `fcn/build_split_adjust.py` 產生的拆股換算表（舊價→還原價），晨間照表換，說明見 `docs/FCN_FEEDS.md`
- `update-fcn-feeds` 排程（每天台灣 05:20，06:20 備援）：`news/raw.json`（新聞標題）、`earnings/calendar.json`（法說會）、`earnings/tw_financials.json`（台股財報）
- `weekly-report` 排程（週一台灣 06:10）：`tw-models/latest/weekly_report.md`
- `notify` 排程：其他排程跑完後，失敗或燈號轉色、長期換股、資料檢查未通過時寄 email（`lib/notify.py`）

### 台股每日資料（tw/）
- `tw/closes/YYYY-MM.csv`（`date,code,close`）：上市全部證券（含 ETF，不含權證）每日收盤價，來源證交所每日收盤行情（MI_INDEX）；`update-tw` 排程每天加一天，從 2026-10-01 起。給台股儀表板逐日算帳戶價值用；手動補抓：執行 `update-tw` 時填「收盤價補抓起始日」
- `tw-models/stock_analysis.py`：33 檔大型股＋0050 個股分析（近一年收盤與均線、52 週高低、黃金分割、月營收、近 8 季 EPS 與利潤率、法人 20 日、本益比 5 年百分位），`update-tw-models` 每個交易日產生 `tw-models/latest/stock_analysis.json`；新聞標題由 `news/fetch_news.py` 存在 `news/tw_stocks.json`（近 7 天）
- `tw-models/build_dashboard.py`：組出儀表板用的公開資料檔（水位燈號、名單、模擬資金、33 檔、盤後籌碼＋收盤價歷史），由儀表板排程上傳，不存進 GitHub
- 來源：證交所 OpenAPI `STOCK_DAY_ALL`（日成交）、`BWIBBU_ALL`（本益比／殖利率／淨值比）、`T86`（三大法人）、`t187ap05_L`（月營收）
- `tw/latest.csv` 欄位：`code,name,date,close,volume,high,low,pe,dy,pb,foreign,trust,dealer`
  - 日期為西元 YYYY-MM-DD；`volume` 與法人買賣超單位為「張」
  - `foreign` = 外資及陸資買賣超（含外資自營商）；`dealer` = 自營商買賣超（自行買賣＋避險）
  - 檔案控制在 90KB（90,000 bytes）內：一般股票（4 碼）優先，其餘依成交金額由大到小，超過就省略，省略數量寫進 `problems`
  - 本益比資料日期與成交資料不同時，`pe/dy/pb` 留空
- `tw/revenue.csv`：`code,ym,revenue,yoy,ytd`，**只在每月 10～16 日更新**；`revenue`、`ytd`（累計營收）單位為千元，`yoy` 為去年同月增減 %
- 18:00 的重試加上 `--if-stale`：今天的資料已抓到就直接結束
- 手動補抓月營收：`python3 tw/fetch_tw.py --revenue`

### 財報日曆（calendar/earnings.json）
- **自動排程已停用**（2026-11-22）：財經日曆改用財經M平方，由專案那邊負責。要手動執行：GitHub → Actions → update-earnings → Run workflow
- 要恢復每天自動執行：在 `.github/workflows/update-earnings.yml` 加回 `schedule`（每天台灣 06:50）
- 標的：從 `fetch_prices.py` 的 `SYMBOLS` 讀出（不寫死）
- 來源：Twelve Data `/earnings_calendar`
- ⚠️ **目前 Twelve Data 方案不支援**（需要 Grow 以上），清單為空，原因寫在 `problems`。升級方案後不用改程式就會開始有資料
- 欄位：`symbol, company, date, time(bmo/amc/unknown), date_tw, confirmed, source`；另有 `next_7_days`、`next_14_days`
- `date_tw`：bmo（盤前）= 美國同一天；amc（盤後）= 美國日期的隔天；unknown 留 null

### 匯率位置（fx/position.json）
- 貨幣：USD/TWD、AUD/TWD、JPY/TWD（以 100 日圓計）、AUD/USD；來源 Twelve Data 日收盤
- 第一次抓 5 年歷史存在 `fx/history/<PAIR>.csv`，之後每天補最近幾天
- 只保留週一～五；當天 K 棒要到 UTC 22:00（約紐約收盤）後才算完成
- 每個貨幣：最新值與日期、近 1／3／5 年百分位／最高／最低／平均、近 20／60 個交易日漲跌幅、一句白話（以近 3 年百分位判斷：<20 偏低、20～40 略低、40～60 中間、60～80 略高、≥80 偏高）

### 台股模型（tw-models/）
- **完整規則見 `docs/TW_MODELS.md`**；參數在 `tw-models/config.json`
- 歷史資料（2019 起，暖身資料 2014 起）：FinMind 一次性回補（證交所網站會封鎖雲端主機的大量抓取）；之後每日 18:30 用證交所 OpenAPI 累加
- **原始資料不公開**（FinMind 條款未明確允許公開轉載）：存在 GitHub Actions 快取，只公開計算結果與報告；回補排程 `tw-models-backfill` 已補完，2026-12-15 起取消每小時排程（會和 update-tw-models 共用群組、把它等待中的執行擠掉），改成只在季報期限後 3 天（4/1～3、5/16～18、8/15～17、11/15～17）台灣 08:17 各跑一次做季報重抓；可手動執行
- 回測引擎 `tw-models/backtest.py`：隔天開盤成交、手續費 ×0.6 折、證交稅、滑價 0.1%、含息、樣本內 2019–2023／樣本外 2024～今分開報告
- 台股水位燈號 `tw-models/latest/regime_tw.json`：5 項指標、總分換「參考水位」（樣本外擇時效果與固定比例幾乎相同：97.6% vs 97.2%）；回測報告 `docs/BACKTEST_regime_tw.md`
- 選股模型 `tw-models/models.py`：D 波段（每週一份名單，平日每天更新日期、紅燈只列前 3 名）、E 長期（每季換股、同產業最多 3 檔）、F 舊篩選法（33 檔、每月前 8 名，只做回測）；回測報告 `docs/BACKTEST_swing.md`、`BACKTEST_long.md`、`BACKTEST_old_screen.md`、`BACKTEST_comparison.md`
- **開源套件**（`tw-models/requirements.txt`）：quantstats（進階績效報告）、pandera（欄位格式檢查）；每日排程會先安裝，裝不起來也不影響每日更新
- **資料合理性檢查** `tw-models/sanity.py`：每日輸出 commit 前檢查；沒通過就維持前一次的檔案、在 problems 寫明原因，並開 GitHub issue。規則見 `docs/DATA_CHECKS.md`
- 後續回測 `tw-models/extra_backtests.py`：波段低換手版 `docs/BACKTEST_swing_lowturn.md`、0050 70%＋長期 30% 組合 `docs/BACKTEST_combo.md`（手動執行，不排程）
- 季報（`fin`）與除權息（`dividends`）在每個季報法定期限後（4/1、5/16、8/15、11/15）由回補排程自動重抓一次（約 2,440 次請求、5 小時左右），期間模型照常產生
- 驗收抽查：GitHub Actions → tw-models-spot-check → Run workflow

### 市場風險燈號（regime/）
- 7 項指標，每項 0／1／2 分，總分 0～3 綠、4～6 黃、7 以上紅
- **完整規則見 `docs/REGIME.md`**

### 總經數據（macro/）
- DGS2、DGS10：美國財政部 Daily Treasury Par Yield Curve；VIX：CBOE 官方。抓不到才退回 FRED，`source` 欄位註明來源
- 其餘：FRED；USDTWD：Twelve Data
- FRED 從 2026-12-19 起擋 GitHub 主機抓公開 CSV（回 403）。程式改成：有 GitHub 密鑰 `FRED_API_KEY` 就用 FRED 官方 API，沒有才用公開 CSV（`lib/common.py` 的 `fred()`，macro／dashboard／regime 共用）。金鑰申請：到 fred.stlouisfed.org 註冊免費帳號 → My Account → API Keys → Request API Key，拿到 32 碼金鑰後放進 GitHub 存放庫 Settings → Secrets and variables → Actions → New repository secret，名稱 `FRED_API_KEY`。update-macro、update-regime 會自動讀
- 市場風險燈號的「10 年減 3 個月利差」與衰退機率改用美國財政部殖利率曲線（10 Yr − 3 Mo）計算，抓不到才退回 FRED T10Y3M
- 總經儀表板 `macro/dashboard.json`：美國 26 個指標（FRED＋Twelve Data）＋台灣 15 個指標（主計總處、央行、國發會、財政部、經濟部、FinMind），近 5 年走勢，欄位見 `macro/README.md`；不改動 macro.json

### 基金淨值（funds/）
- 排程 `update-fund-nav`：台灣時間每天 07:05 抓，15:35、19:35 補抓；輸出 `funds/nav.json`（最新淨值、單日／近 1 個月／3 個月／1 年漲跌、近一年走勢）與 `funds/history/<代碼>.csv`（完整每日淨值）
- 追蹤清單 `funds/funds.json`：只放基金代碼、ISIN、名稱、幣別、來源，**不放客戶、單位數、申購淨值、金額**（客戶資料只放在頁面裡）
- 追蹤範圍：客戶持有的基金（group = holding）＋國泰世華主軸基金 10 檔（group = core，2026-12-22 名單，名單變動時改 funds.json）。持有區的基金也是主軸基金時加 `"core": true`（例如 PIMCO 收益增長 BM）
- 主軸基金中貝萊德環球債券機會、貝萊德智慧數據收益成長、PIMCO 收益增長改追蹤配息級別（A6 美元 00400208、A6 美元 00400201、BM 美元 0084B010），2026-12-23 起；舊的累積級別歷史檔留在 `funds/history/` 不再更新
- 配息：從國泰世華基金頁「配息頻率」與「近期配息紀錄」抓除息日、每單位配息、當期配息率，寫進 nav.json 的 `div_*` 欄位。`div_annualized_est_pct`＝最近一次當期配息率 × 每年次數、`div_ytd_avg_annualized_est_pct`＝今年各期平均 × 每年次數，都是**推算值，不是官網數字**；配息可能來自本金，不代表報酬率。抓不到寫進 problems
- 來源：貝萊德的基金用貝萊德台灣官網的歷史淨值下載檔（成立以來每日淨值）；其他用國泰世華官網基金頁內嵌的近 3 個月每日淨值，之後每天累積。兩種都先核對 ISIN，對不上就寫進 problems。品浩台灣官網擋自動讀取，所以 PIMCO 用國泰世華官網
- 月配息基金的淨值漲跌不含配息，不等於總報酬
- 頁面顯示（收入總覽）目前是測試版，使用者同意後才接進晨間更新

### 債券參考報價（bonds/）
- 跟基金同一個排程 `update-fund-nav` 一起跑：`bonds/fetch_quotes.py` 讀國泰世華官網「國外債券參考報價」，輸出 `bonds/quotes.json`（最新申購／贖回參考報價、報價日期、參考殖利率、近一年贖回價走勢：近 92 天每天一點，更早每 5 個交易日一點）
- 追蹤清單 `bonds/bonds.json`：只放債券代碼、幣別、票面利率、到期日，**不放客戶、面額、金額**；抓到的資料會核對幣別／票面利率／到期日，對不上就寫進 problems、不採用
- 國泰世華沒有報價的債券不放在清單裡；頁面上這些債券沿用庫存截圖的價格並顯示日期

### 頁面自動更新用的小程式（funds/page_patch.py，尚未啟用）
- 給「FCN 晨間總更新」用：`python3 -I funds/page_patch.py <頁面工作檔>`，只替換頁面中 `const FUND_NAV = ` 與 `const BOND_PX = ` 兩行（資料來自 GitHub 的 funds/nav.json、bonds/quotes.json），其他行不動；檢查不通過的那一行不改，輸出 OK／SKIP
- 要使用者同意後，才把這一步加進晨間更新

### FCN 燈號監控（fcn-monitor/）
- 同一個收盤日只寄一封：寄出後用 GitHub 快取記下 `fcn-mail-<收盤日>`，股價排程之後的備援／補跑再觸發時就略過；手動執行勾 force 才重寄（2026-12-24 起）
- 商品條件放在 GitHub 密鑰 `FCN_PRODUCTS`（只有商品代號與條件，**不含客戶姓名**）
- 燈號規則與「FCN 持股燈號追蹤」網頁一致（歐式 KI、到期停止監控、換股追蹤）
- 商品有變動時：先更新燈號網頁，再請 Claude「同步 FCN 密鑰」，把產生的內容貼回 GitHub

## GitHub 密鑰（只列名稱，值不記錄）
位置：GitHub → stock-prices → Settings → Secrets and variables → Actions

| 名稱 | 用途 |
|---|---|
| `TWELVEDATA_KEY` | Twelve Data API 金鑰（股價、匯率、SPY／SOXX、財報日曆） |
| `FCN_PRODUCTS` | FCN 商品條件，不含客戶姓名 |
| `GMAIL_USER` | 寄信用的 Gmail 帳號 |
| `GMAIL_APP_PASSWORD` | Gmail 應用程式密碼 |
| `MAIL_TO`（選填） | 通知信收件人，沒設就寄給 `GMAIL_USER` |
| `FINMIND_TOKEN` | FinMind API token（台股模型：每日市場層級資料） |
| `SHIOAJI_API_KEY` | 永豐 Shioaji API Key（只給模擬下單測試用） |
| `SHIOAJI_SECRET_KEY` | 永豐 Shioaji Secret Key（只給模擬下單測試用） |

## Twelve Data 每日用量（免費方案上限 800 次／天、8 次／分鐘）
股價 4 次（26 檔分批）＋ 拆合股偵測 4～5 次（26 檔原始價，有異常跳動的再抓還原價）＋ 總經匯率 1 次 ＋ 匯率位置 4 次 ＋ 風險燈號 2 次 ≈ 16 次／天（以點數算約 80 點，上限 800；財報日曆已停用）

## Claude 雲端環境「stock-prices」（只供 Claude 測試用）
- 個人環境，允許連線：`api.twelvedata.com`、`fred.stlouisfed.org`、`home.treasury.gov`、`cdn.cboe.com`、`cdn-api.cboe.com`、`openapi.twse.com.tw`、`www.twse.com.tw`、`mopsov.twse.com.tw`、`mops.twse.com.tw`、`api.finmindtrade.com`（另允許套件庫）
- 網路密鑰：Twelve Data API 金鑰、FinMind API token（由環境代為附加，不在程式中）
- 環境變數：無；設定指令碼：無（程式只用 Python 內建功能）

## 分工
- **Claude Code（雲端）**：寫程式、改 GitHub、設定自動排程；每次修改都開修改申請單，按 Merge 才生效
- **理專助手（claude.ai 專案）**：客戶相關工作（燈號網頁、客戶報告、圖卡）、新聞、財經日曆、**晨間簡報**（可讀取本存放庫的公開資料）
- 客戶姓名、持倉、貸款資料一律不進 GitHub
- 用量守則（一個任務一個對話、交接放 `docs/handoff/`、重複工作放 GitHub Actions 等）寫在 `CLAUDE.md`

## 安全紀錄
- 2026-11-22：已用 git filter-repo 從所有歷史 commit 清除含客戶資料的 backfill 檔案並強制推送；確認無 fork。
  GitHub 的舊修改申請單（#1～#5）頁面可能仍保留舊 commit 的快取，需向 GitHub Support 申請清除。

## 待辦
- 燈號網頁與 GitHub 股價尚未自動同步（網頁股價需手動更新，更新時覆蓋最近 5 天）
- 建議更換一次 Gmail 應用程式密碼
- 向 GitHub Support 申請清除舊修改申請單的快取

## 修改紀錄
- #1 移除含客戶資料的 backfill 檔案，新增中文目錄
- #2 新增總經數據
- #3 新增 FCN 每日燈號監控
- #4 燈號信改為手機好讀的 HTML 版
- #5 總經：公債殖利率改抓財政部、VIX 改抓 CBOE；排程改為 06:40
- #6 第一階段：台股每日資料、財報日曆、匯率位置、市場風險燈號；新增 docs/SETUP.md、docs/REGIME.md
- #7 新增 CLAUDE.md：Claude 工作規則（一律繁體中文回覆、資料安全、修改流程）
- #8 停用財報日曆自動排程（改用財經M平方），保留手動執行；刪除 Claude Code 這邊的「晨間簡報」排程（改由專案負責）
- #9 台股模型第一階段：A 歷史資料、B 回測引擎、C 台股水位燈號；docs/TW_MODELS.md
- 台股模型第二階段：D 波段、E 長期、F 舊篩選法；季報資料；每週五名單
- 台股模型後續回測：波段低換手版、組合回測、成本占報酬比例；swing.json 加註「回測未勝過 0050，僅供觀察」
- 新增 core_satellite.json（0050 70%＋長期 30%）；regime_tw.json 的建議持股水位改為參考水位
- 驗收抽查通過（18 筆一致），規則凍結 v1.0；修正抽查程式的民國日期格式
- 新增資料合理性檢查（docs/DATA_CHECKS.md）
- 導入 quantstats（docs/BACKTEST_quantstats.md、模擬資金進階指標）與 pandera（欄位格式檢查）
- 新增每日盤後籌碼整理（三大法人、融資餘額、個股法人買賣超排行）
- 新增模擬資金追蹤（七三組合、長期 100%、0050，各 100 萬元，從 2026-11-23 起）
- 修正每日資料檔名比對：market_taiex 會誤吃 market_taiex_tri（報酬指數），造成 11 月水位燈號第 1 項錯誤
- regime_tw.json 加整體燈號 overall_light；swing.json 停損價改名 stop_price_est 並說明實際以進場價計（只改輸出，不改規則）
- 用量守則寫進 CLAUDE.md；新增 docs/handoff/（交接文件），第一份是「儀表板排程改用 GitHub Actions」
- 新增 FCN 晨間用資料檔：fcn/prices_checked.json、earnings/calendar.json、earnings/tw_financials.json、news/raw.json、tw-models/latest/weekly_report.md；notify 排程（email 通知）；docs/FCN_FEEDS.md
- 收盤價檢查：個別代號對不上改列 mismatch（不整檔失敗）、近 30 天拆合股偵測、Nasdaq 第二來源；美股／總經／匯率／燈號排程提早並加備援；latest.json history 改為約 10 天
- 拆合股：偵測範圍改為近約 90 天、新增永久紀錄 fcn/splits.json、還原後歷史價從 2026-06-22 起；email 通知改用排程起點版本比對（修正 11/25 未寄信）
- 台股儀表板改造第一步：tw/closes/（上市全部證券每日收盤價，自 2026-10-01）與 tw-models/build_dashboard.py；儀表板新增「帳戶每日價值（新算法）」與舊快照並行比較
- 股票交易助手資料：新增 33 檔＋0050 個股分析、個股新聞標題、美股燈號併入儀表板資料檔；docs/DASHBOARD_DATA.md
- 台股模型 v1.1 研究：tw-models/research/（v11.py、config_v11.json）、research-v11 排程（只在手動或改 RUN 檔時跑）、docs/RESEARCH_v1.1.md；正式規則 v1.0 不變
- 台股模型 v1.2 研究（第三項）：目標改為「報酬接近 0050、回撤明顯較小」；tw-models/research/（v12.py、config_v12.json）、research-v12 排程（只在手動或改 RUN12 檔時跑，研究時另抓 00719B）、docs/RESEARCH_v1.2.md；正式規則、名單、模擬資金不變
- 修正（12/16）：freshness.py 在資料檢查前也先執行一次。原本新產生的檔案還沒有 stale_days 欄位，資料檢查把它當成「少了欄位」而不發布、在 problems 寫「資料檢查未通過」
- 台股儀表板大盤總覽（優化第 2 項）：新增 tw-models/latest/market_overview.json（加權指數對季線／年線、外資投信買賣超、融資、站上 20／60 日線比例、資料健康燈號），update-tw-models 排程多一步（失敗不影響其他輸出）；現有檔案欄位不變
- 門檻再平衡研究（優化第 3 項）：比較七三組合「每季固定」與「0050 比例偏離 ±5／±10 個百分點才拉回」及兩者合併，看報酬、回撤、週轉、交易筆數、成本；tw-models/research/（rebalance.py、config_rebalance.json）、research-rebalance 排程（只在手動或改 RUN_REBAL 檔時跑）、docs/RESEARCH_rebalance.md；正式規則、名單、模擬資金不變
- 新資金分批投入研究（優化第 4 項）：回測引擎 tw-models/backtest.py 新增可選的「每月投入新資金」參數（不帶參數時結果完全不變）；比較一律一次投入、一律分 3／6 個月、看燈號（綠一次、黃 3 個月、紅 6 個月），情境為每月定期投入與一筆新資金；tw-models/research/（newmoney.py、config_newmoney.json）、research-newmoney 排程（只在手動或改 RUN_NEWMONEY 檔時跑）、docs/RESEARCH_newmoney.md；正式規則、名單、模擬資金不變
- 模擬資金買賣紀錄：新增 tw-models/paper/trades.csv（每一筆模擬成交，只追加不覆蓋；欄位 date,portfolio,side,code,name,shares,price,amount,fee,tax,reason,slippage）與 paper/latest.json 的 recent_trades（最近 30 筆）；回測引擎只多記錄成交、不改計算（淨值差異 0）；上線前檢查用 paper-trades-check 排程（只在手動或改 tw-models/RUN_PAPER_CHECK 時跑，報告 tw-models/reports/paper_trades_check.md）；規則、成本、換股日、既有欄位不變
- 修正台股個股行情缺漏（12/17）：證交所 OpenAPI 只提供最新一天，12/07 當晚晚更新，導致所有個股少了 2026-12-07，隔天的漲跌被誤判成除息、還原股價少算那天的下跌（模擬資金淨值約高估 3～5%）。update_daily.py 每天檢查近 60 天有沒有整天缺漏的交易日，有就用證交所指定日期報表（MI_INDEX、T86）補回；twdata.py 遇到整天缺漏的日子不再把跨日漲跌當成除權息。補回後模擬資金重算，淨值會下修到正確數字
- 台股模型 v1.3 研究：設計 1 品質＋動能衛星、設計 2 趨勢保護、設計 3 波動度控制（附錄：槓桿版），樣本內選參數、樣本外各跑一次；tw-models/research/（v13.py、config_v13.json）、research-v13（不是定時排程，只在手動或改 RUN13 檔時跑；營業利益研究時另抓，存在研究專用快取，抓取速度限制在 FinMind 額度一半）、docs/RESEARCH_v1.3.md；正式規則、latest/、模擬資金不變
- v1.2 研究補充：2022 空頭與 2020 疫情急跌壓力測試（最大跌幅、期間報酬、回到前高天數）、成本設定說明，寫在 docs/RESEARCH_v1.2.md
- 財報資料檔第一階段（台股）：financials/（tw_fetch.py、watchlist.json）、update-financials 排程（每天 18:50，可手動輸入代號臨時查詢）、docs/FINANCIALS.md
- 拆股換算表：新增 fcn/split_adjust.json、fcn/build_split_adjust.py，update-prices 排程多一步；不改動既有檔案格式；docs/FCN_FEEDS.md
- 總經儀表板資料檔：新增 macro/fetch_dashboard.py、macro/dashboard.json，update-macro 排程多一步；macro.json 不變
- 總經儀表板第二階段：加入台灣 15 個指標（macro/fetch_dashboard_tw.py），groups 加 region（US／TW）；update-macro 的儀表板步驟加 FINMIND_TOKEN
- 排程穩定性（12/11）：美股收盤價、總經、匯率、燈號各加一次台灣 09:15～09:45 的較晚備援（GitHub 排程曾延遲 12 小時或整批沒跑）；Twelve Data 回 HTTP 429 時等一分鐘重試（共用下載函式、fetch_prices.py、收盤價檢查）；匯率單一幣別失敗時 problems 註明沿用前一次的值
- 台股模型 v1.2 第一項（資料新鮮度）：名單改成每個交易日都產生（原本只在執行當下是週五才產生，週五排程延遲到週六就整週沒更新）；波段名單仍每週換一次，新增 signal_date；「不是週五」改放新欄位 info，不再列 problems；swing／long／core_satellite／regime_tw／paper 新增 stale_days 與 latest_trading_day，落後超過 3 個交易日才在 problems 寫「資料過舊」（tw-models/freshness.py）；after_market.json 不動
- 台股模型 v1.2 第二項：波段名單降級為觀察用（swing.json 新增 status＝observe、status_note；其他欄位與紅燈規則不變；模擬資金不加波段組）
- macro/macro.json 新增 generated_at_utc（與 fetched_at_utc 同值，只新增、原有欄位不變），晨間新鮮度檢查可統一用 generated_at_utc
- 排程準時（12/15）：新增 morning-kick（外部定時服務 cron-job.org 觸發，依序補跑沒更新的收盤價／總經／匯率／燈號，最後檢查資料日，不對就寄信）；各排程改用自己的 concurrency 群組（不再共用 write-main，避免互相取消）；tw-models-backfill 每小時排程改為只在季報期限後 3 天執行（並修正回補完成後季報重抓不會啟動的問題）；美股盤中不收當天的日線（紐約時間 16:15 前，避免延遲的排程把盤中價當收盤價，12/15 曾發生；適用收盤價、收盤價檢查、風險燈號）；收盤價備援「已有新資料就略過」改成以美股收盤（UTC 21:00）後是否已更新為準；fetch_prices.py 連線錯誤／逾時也會重試；update-macro 推送失敗重試 5 次；晨間讀的檔案格式、路徑不變
- 永豐 Shioaji 模擬下單測試：新增 `tools/shioaji_sim_test.py` 與 `shioaji-sim-test` 排程（只能手動執行、平日 08:00～18:00 台灣時間；模擬模式登入後下一筆「買 2890 一張、限價、ROD、整股」，只印委託狀態；金鑰放 GitHub Secrets `SHIOAJI_API_KEY`／`SHIOAJI_SECRET_KEY`，不印出、不寫檔）
- 盤中模擬下單系統建置計畫：新增 `docs/PLAN_intraday_sim.md`（只有文件，不建主機、不改程式）
- 波段出場研究第 1 步：新增 `tw-models/research/touch.py`、`config_touch.json`、`research-touch` 排程（只在 claude/* 分支改 RUN_TOUCH 或手動執行時跑，不是定時排程）；結果 `docs/RESEARCH_touch_exit.md`、`tw-models/research/results_touch.json`；不改正式規則、latest/、paper/，不碰 pending_orders
- 衛星拆解研究：新增 `tw-models/research/satellite.py`、`config_satellite.json`、`research-satellite` 排程（只在 claude/* 分支改 RUN_SAT 或手動執行時跑，不是定時排程）；結果 `docs/RESEARCH_satellite.md`、`tw-models/research/results_satellite.json`；不新增指標，只比較「拿掉現有四個分數之一」；不改正式規則、latest/、paper/，不碰 pending_orders
- 「贏 0050」研究：新增 `tw-models/research/beat0050.py`、`config_beat0050.json`、`research-beat0050` 排程（只在 claude/* 分支改 RUN_BEAT 或手動執行時跑，不是定時排程；沿用 v1.3 營業利益研究快取）；結果 `docs/RESEARCH_beat0050.md`、`tw-models/research/results_beat0050.json`；不改正式規則、latest/、paper/，不碰 pending_orders
- 高股息＋權值股研究：`tw-models/research/divmix.py`、`research-divmix` 排程（只在 claude/* 分支改 RUN_DIVMIX 或手動執行時跑）；高股息 ETF 三檔＋台積電、聯發科等權，配息再買台積電／聯發科，對照 0050；結果只印在執行紀錄，不寫進存放庫
