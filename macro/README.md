# macro/（總經數據）

每個交易日自動抓取美國主要總經指標與台幣匯率。

| 檔案 | 用途 |
|---|---|
| `fetch_macro.py` | 抓資料的程式 |
| `macro.json` | 抓下來的結果（系統自動更新，不要手動改） |

## 更新時間
台灣時間**週二到週六早上 06:40**（美股收盤後），由 `.github/workflows/update-macro.yml` 自動執行。
想立刻手動更新：GitHub 上方點 **Actions** → **update-macro** → **Run workflow**。

## 追蹤的指標

| 代號 | 指標 | 怎麼看 |
|---|---|---|
| DFF | 聯邦基金有效利率 | 美國聯準會政策利率的實際水準 |
| DGS2 | 美國 2 年期公債殖利率 | 反映市場對未來升降息的預期（來源：美國財政部） |
| DGS10 | 美國 10 年期公債殖利率 | 長期利率指標，影響股市估值（來源：美國財政部） |
| T10Y2Y | 10 年減 2 年利差 | 負值代表殖利率倒掛，常被視為衰退警訊 |
| VIXCLS | VIX 恐慌指數 | 20 以下偏平靜，30 以上代表市場恐慌（來源：CBOE） |
| CPIAUCSL | 美國 CPI | 每月公布；`yoy_pct` 欄位是年增率 |
| UNRATE | 美國失業率 | 每月公布 |
| DEXTAUS | 美元兌台幣（FRED） | 每週更新，比即時匯率晚幾天 |
| USDTWD | 美元兌台幣（Twelve Data） | 每日收盤匯率 |

## `macro.json` 欄位
最上層：`generated_at_utc`（產生時間，UTC；12/11 新增，和 `fetched_at_utc` 同一個值）、`fetched_at_utc`、`problems`、`indicators`。
每個指標都有：`name` 名稱、`date` 資料日期、`value` 最新值、`prev` 前一筆、`change` 變動、`history` 最近 30 筆，以及 `source` 實際資料來源。
`problems` 列出抓取失敗的指標，正常時是空的。

## 資料來源
- **DGS2、DGS10**：美國財政部 Daily Treasury Par Yield Curve（官方，前一交易日）
- **VIXCLS**：CBOE 官方 VIX 每日收盤歷史檔
- 以上三項官方來源抓不到時，**自動退回 FRED**，`source` 會顯示 `FRED`，原因記在 `problems`
- 其餘指標：FRED（美國聯準會聖路易分行，免金鑰）；USDTWD：Twelve Data

## 總經儀表板 `dashboard.json`（FCN 網頁「總經」分頁用）
- 由 `fetch_dashboard.py` 產生，和 `macro.json` 同一個排程（台灣週二～六 05:50，06:50 備援）接著跑；**不改動 `macro.json`**。
- 美國 26 個指標，分 6 組（利率、通膨、就業、成長、市場、匯率），每個指標有最新值、前一期、變動與近 5 年走勢（日資料取每週最後一筆）。
- 欄位：`generated_at_utc`、`fetched_at_utc`、`problems`、`sources`、`groups`（分組、`region`＝`US`／`TW`、代碼）、`indicators`（`name`、`unit`、`freq` D/W/M/Q、`transform` level/yoy/mom_diff、`source`、`date`、`value`、`prev`、`change`、`history`，有些指標另有 `note`）。
- `transform`：`yoy` 是和去年同月／同季比的年增率 %；`mom_diff` 是和上一期的差（非農就業月增，千人）。`value`／`history` 都是轉換後的數字，小數兩位。
- 注意：
  - PCE 住房分項在 FRED 只有季資料（`DHUTRG3Q086SBEA`），另加月資料的 CPI 住房分項（`CUSR0000SAH1`）。
  - 高收益債利差（`BAMLH0A0HYM2`）FRED 只提供約近 3 年，`note` 會註明。
  - 去年同月在來源沒有資料（例如 2025-10 的 CPI）時，那一期算不出年增率，不估算，寫進 `problems`。
  - 某一個指標失敗不影響其他指標；失敗的 `value` 是 `null`，原因在 `problems`。

### 台灣指標（`region: "TW"`，`fetch_dashboard_tw.py`）
- 15 個指標，代碼都是 `TW_` 開頭，排在美國六組之後（美國的代碼、欄位、順序不變）。另有台灣匯率組 `tw_fx`，直接引用 `DEXTAUS`、`USDTWD`，不重抓。

| 組 | 代碼 | 指標 | 頻率 | 來源 |
|---|---|---|---|---|
| 利率 | `TW_DISCOUNT` | 央行重貼現率（每月沿用最近一次調整，`note` 寫最近一次調整日） | 月 | 中央銀行 |
| 利率 | `TW_GOV10Y` | 10 年期公債殖利率（次級市場月資料） | 月 | 中央銀行 |
| 利率 | `TW_DEPOSIT1Y` | 一年期定存利率（五大銀行平均，固定） | 月 | 中央銀行 |
| 通膨 | `TW_CPI`、`TW_CORE_CPI` | CPI、核心 CPI（不含蔬果及能源）年增率 | 月 | 主計總處 |
| 就業 | `TW_UNEMP` | 失業率 | 月 | 主計總處 |
| 成長 | `TW_GDP` | 經濟成長率（實質 GDP 年增率） | 季 | 主計總處 |
| 成長 | `TW_EXPORT` | 出口金額年增率（美元） | 月 | 財政部 |
| 成長 | `TW_ORDERS` | 外銷訂單年增率（美元） | 月 | 經濟部 |
| 景氣 | `TW_SIGNAL` | 景氣對策信號分數（`note` 寫燈號，例如「10 月紅燈（40 分）」） | 月 | 國發會 |
| 景氣 | `TW_PMI` | 製造業 PMI | 月 | 國發會 |
| 資金 | `TW_M1B`、`TW_M2` | M1B、M2 年增率（日平均數） | 月 | 中央銀行 |
| 市場 | `TW_TAIEX` | 加權指數 | 日（走勢取每週最後一筆） | FinMind |
| 市場 | `TW_FOREIGN` | 外資買賣超（億元） | 日（同上） | FinMind |

- 已知限制：央行「五大銀行存放款利率」從 2025-12 起只更新土地銀行，`TW_DEPOSIT1Y` 停在五家都有資料的最後一個月，原因寫在 `note` 與 `problems`。
- 經濟部外銷訂單網站很慢（常要 60 秒以上），程式等待較久並重試；失敗只影響這一項。
