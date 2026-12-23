# stock-prices（股票價格）

這是我的工作用專案：**每個交易日自動抓取美股收盤價**，提供給 FCN 程式讀取使用。

---

## 📂 目錄：每個檔案在做什麼

| 檔案 / 資料夾 | 用途 | 可以手動改嗎 |
|---|---|---|
| `README.md` | 就是這份說明文件（中文目錄） | 可以 |
| `CLAUDE.md` | Claude 的工作規則（一律用繁體中文回覆、不放客戶資料等） | 可以 |
| `latest.json` | **每日股價資料**，FCN 程式讀的就是這個檔案 | ❌ 不要改，系統會自動更新；**位置也不要移動**，否則 FCN 程式會讀不到 |
| `fetch_prices.py` | 抓股價的程式，從 Twelve Data 下載收盤價後寫進 `latest.json` | 要改請找 Claude |
| `.github/workflows/update-prices.yml` | 自動排程設定：決定**什麼時候**執行抓股價程式 | 要改請找 Claude |
| `macro/` | **總經數據**：利率、公債殖利率、VIX、CPI、失業率、美元兌台幣，每日自動更新；另有 `dashboard.json`（FCN「總經」分頁用，美國 26＋台灣 15 個指標近 5 年走勢），詳見資料夾內的 README | 要改請找 Claude |
| `.github/workflows/update-macro.yml` | 總經數據的自動排程（FRED 用官方 API，需 GitHub 密鑰 `FRED_API_KEY`） | 要改請找 Claude |
| `.github/workflows/update-fund-nav.yml` | **基金每日淨值**的自動排程（投信官網），說明見 `docs/SETUP.md` | 要改請找 Claude |
| `.github/workflows/update-fcn-feeds-test.yml` | update-fcn-feeds 存檔衝突修法的**測試版**（不推送、不改 main） | 要改請找 Claude |
| `earnings/` | **法說會行事曆**（calendar.json）與**台股財報數字**（tw_financials.json）；追蹤清單 watchlist.json 可自行加代號，說明見 `docs/FCN_FEEDS.md` | 只改 watchlist.json |
| `news/` | **新聞初篩**（raw.json）：每天早上的新聞標題清單，只存標題與連結 | ❌ 系統自動更新 |
| `financials/` | **財報資料檔**（格式同 CoreWeave 圖表頁）：台股 `financials/tw/<代號>.json`，追蹤清單 watchlist.json；說明見 `docs/FINANCIALS.md` | 只改 watchlist.json |
| `funds/` | **基金淨值**：`nav.json`（最新淨值、漲跌與推算年化配息率）、`history/`（每日淨值）；追蹤清單 `funds.json`（不放客戶資料） | 只改 funds.json |
| `bonds/` | **債券參考報價**：`quotes.json`（國泰世華贖回／申購參考報價與近一年走勢）；追蹤清單 `bonds.json`（不放客戶資料） | 只改 bonds.json |
| `fcn/` | **FCN 晨間用資料**：`prices_checked.json`（收盤價檢查結果，晨間更新直接讀）、`splits.json`（拆合股永久紀錄）、`split_adjust.json`（拆股舊價→還原價換算表），說明見 `docs/FCN_FEEDS.md` | ❌ 系統自動更新 |
| `fcn-monitor/` | **FCN 每日燈號監控**：算出每檔商品離敲出、敲入的距離，寄 Email 通知；商品條件存在 GitHub 密鑰，詳見資料夾內的 README | 要改請找 Claude |
| `.github/workflows/fcn-monitor.yml` | FCN 燈號監控的自動排程（每日股價抓完後接著執行） | 要改請找 Claude |
| `tw/` | **台股每日資料**（證交所上市全市場）：收盤、成交量、本益比、殖利率、三大法人、月營收 | ❌ 系統自動更新 |
| `calendar/` | **財報日曆**：26 檔美股的財報日期。**自動排程已停用**（改用財經M平方的財經日曆），只能手動執行 | 要改請找 Claude |
| `fx/` | **匯率位置**：美元、澳幣、日圓兌台幣與澳幣兌美元，在近 1／3／5 年的高低位置 | ❌ 系統自動更新 |
| `regime/` | **市場風險燈號**：7 項指標的綠／黃／紅燈號與總分，規則見 `docs/REGIME.md` | ❌ 系統自動更新 |
| `tw/closes/` | **上市全部證券每日收盤價**（每月一個檔），給台股儀表板逐日算帳戶價值 | ❌ 系統自動更新 |
| `tw-models/` | **台股模型**：歷史資料、回測引擎、台股水位燈號、波段名單（觀察用，每週一份，平日每天更新）、長期名單（每季），規則見 `docs/TW_MODELS.md`；最新名單在 `tw-models/latest/`（swing.json、long.json、core_satellite.json）；大盤總覽 market_overview.json；模擬資金在 `tw-models/paper/`（latest.json、nav.csv、每筆買賣紀錄 trades.csv） | ❌ 系統自動更新 |
| `lib/` | 各程式共用的小工具 | 要改請找 Claude |
| `tools/shioaji_sim_test.py`、`.github/workflows/shioaji-sim-test.yml` | **永豐 Shioaji API 模擬下單測試**（申請 API 交易前的「python 測試」：模擬模式登入、下一筆 2890 一張的模擬委託；只能手動執行，平日 08:00～18:00；金鑰放 GitHub Secrets，不印出） | 要改請找 Claude |
| `.github/workflows/morning-kick.yml` | **晨間補跑**：由外部定時服務（cron-job.org）每天早上呼叫，沒更新的收盤價／總經／匯率／燈號依序補跑，資料仍舊就寄信；設定步驟見 `docs/SETUP.md` | 要改請找 Claude |
| `docs/SETUP.md` | **完整系統設定說明**（排程、資料來源、密鑰名稱、待辦），每次修改都會更新 | 要改請找 Claude |
| `docs/REGIME.md` | 市場風險燈號的計分規則 | 要改請找 Claude |
| `docs/RESEARCH_v1.1.md` | **台股模型 v1.1 研究報告**（滾動式驗證＋波段改版候選；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_v1.2.md` | **台股模型 v1.2 研究報告**（核心／衛星比例＋燈號調整總持股，目標是回撤較小；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_rebalance.md` | **門檻再平衡研究**（七三組合每季固定拉回 vs 偏離 ±5／±10 個百分點才拉回；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_newmoney.md` | **新資金分批投入研究**（一次投入 vs 分 3／6 個月 vs 看燈號；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_v1.3.md` | **台股模型 v1.3 研究報告**（品質＋動能衛星、趨勢保護、波動度控制；目標長線勝 0050 且比 0050 抗跌；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_touch_exit.md` | **波段出場研究（第 1 步）**：收盤判斷 vs 盤中觸價出場（用日線最高／最低價估算；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_satellite.md` | **衛星（長期名單 30%）拆解研究**：逐年 vs 0050、每季選股、漲最多的股票為何沒選到、拿掉其中一個分數的比較（只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/RESEARCH_beat0050.md` | **研究：長期報酬贏 0050**（跌幅和 0050 差不多可接受；0050＋00631L、品質動能選股；只做研究，不影響正式規則） | ❌ 程式產生 |
| `docs/PLAN_intraday_sim.md` | **盤中模擬下單系統建置計畫**（雲端主機選項與月費、永豐 Shioaji 金鑰存放、架構、排程、通知、維護、風險；只是計畫，尚未建置） | 要改請找 Claude |
| `docs/DASHBOARD_DATA.md` | 股票交易助手頁面用的資料檔欄位說明（個股分析、美股燈號、收盤價等） | 要改請找 Claude |
| `docs/FCN_FEEDS.md` | FCN 晨間用資料檔與 email 通知的欄位說明 | 要改請找 Claude |
| `docs/DATA_CHECKS.md` | 資料合理性檢查的規則（數字異常時不發布、開 issue 通知） | 要改請找 Claude |
| `docs/TW_MODELS.md` | 台股模型的完整規則 | 要改請找 Claude |
| `docs/PAPER.md` | **模擬資金追蹤**（七三組合、長期、0050 各 100 萬元，每個交易日更新） | ❌ 程式產生 |
| `docs/BACKTEST_quantstats.md` | **進階績效指標**：七三組合、長期、0050 的月報酬熱力圖、索提諾值、最長回撤天數等 | ❌ 程式產生 |
| `docs/handoff/` | **交接文件**：每個任務做完的決定、進度、待辦，下一個對話先讀 | Claude 寫 |
| `docs/BACKTEST_*.md` | 各模型回測報告（手機好讀，含淨值曲線圖） | ❌ 程式產生 |

> 未來新增功能時，每個功能會各放一個資料夾，並在這張表裡補上說明。晨間簡報、新聞、財經日曆由「理專助手」專案負責。

---

## ⏰ 自動更新時間

- **台灣時間每週二到週六早上**：05:45 美股股價 → 05:50 總經數據 → 05:55 匯率位置 → 06:05 市場風險燈號（各有一次備援，晚一小時）；05:20 新聞、法說會、台股財報（06:20 備援）
- **台股**：平日 17:30（沒抓到當天資料，18:00 再試一次）
- 完整時間表見 `docs/SETUP.md`。
- 想立刻手動更新：GitHub 上方點 **Actions** → 左邊點 **update-prices** → 右邊點 **Run workflow**。
- 美國假日休市時沒有新資料，`latest.json` 會維持前一個交易日的價格。

---

## 📈 追蹤的股票（共 26 檔）

AAPL、AMAT、AMD、ARM、ASML、ASX、AVGO、AMZN、CRWD、GOOG、INTC、KLAC、LITE、MSFT、MU、NVDA、SNDK、SOXX、SPCX、SPY、TSLA、TSM、ENTG、NBIS、BE、SOXL

要新增或刪除股票，請找 Claude 修改 `fetch_prices.py`。

---

## 📄 `latest.json` 裡面有什麼

| 欄位 | 意思 |
|---|---|
| `complete` | `true` 表示 26 檔都抓成功；`false` 表示有缺漏，這時 `prices` 會是空的 |
| `asof` | 價格日期（美東時間的交易日） |
| `fetched_at_utc` | 抓取時間（UTC，台灣時間要再加 8 小時） |
| `problems` | 如果有抓失敗的股票，會列在這裡 |
| `prices` | 最新一天每檔股票的收盤價 |
| `history` | 最近幾個交易日的收盤價（只保留 26 檔都有資料的日期） |

---

## 🔑 需要的設定

- **`TWELVEDATA_KEY`**：Twelve Data 的 API 金鑰，存放位置在 GitHub → Settings → Secrets and variables → Actions。
- 這個金鑰**絕對不要**直接寫在任何檔案裡，因為這個專案是公開的。

---

## ⚠️ 重要提醒

這個專案是**公開的**，任何人都看得到。**請勿放入客戶姓名、帳號、持倉等個人資料。**

---

## 📝 修改紀錄

每一次修改都有一張「修改申請單」（Pull Request），裡面用中文寫了改了什麼、為什麼改。
查看方式：GitHub 上方點 **Pull requests** → 點 **Closed**，就能看到所有歷史修改。
