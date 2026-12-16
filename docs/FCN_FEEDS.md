# FCN 晨間用資料檔（docs/FCN_FEEDS.md）

> 目的：把 FCN 晨間更新裡 Claude 每天自己做的檢查、查詢，改成 GitHub Actions 程式先做好，晨間只讀結果，降低 AI 用量。
> 原則：只新增檔案，`latest.json` 等現有檔案的格式、路徑、更新時間都不變；不放任何客戶或持倉資料。

## 一、收盤價檢查檔 `fcn/prices_checked.json`
- **更新時間**：和 `latest.json` 同一個排程（`update-prices`，平日 21:45 UTC＝台灣 05:45 起，22:45 UTC 備援），`latest.json` 抓完後立刻產生。
- **程式**：`fcn/check_prices.py`

| 欄位 | 說明 |
|---|---|
| `status` | `ok`／`fail`。只有**基本檢查**沒過才是 `fail`，這時整批不要寫入；個別代號對不上不會讓整檔失敗，見 `mismatch` |
| `fail_reasons` | 失敗原因（中文），`ok` 時是空陣列 |
| `asof` | 這次價格的日期（美股交易日） |
| `fetched_at_utc` | `latest.json` 的抓價時間 |
| `compared_with` | 拿來比對終值的前一次：`asof`、`commit` |
| `prices` | 26 檔當日價格（暫定價，隔天以終值修正） |
| `corrections` | 終值修正清單（差 0.01～0.5%）：`ticker`、`date`、`old`（前一次暫定價）、`new`（終值） |
| `mismatch_tickers` | 對不上的代號清單，**只有這些代號不要寫入**，其他照常 |
| `mismatch` | 差超過 0.5% 或呈整數倍的個別代號：`ticker`、`date`、`old`、`new`、`diff_pct`（差距 %）、`integer_multiple`（整數倍，例如「8 倍」「1/8」，不是就 null）、`split`（近 30 天偵測到的拆合股：`ratio`、`effective_date`）、`second_source`（Nasdaq 交叉比對：`value`、`matches` = 新值／舊值／都不吻合） |
| `splits` | **2026-06-22 以後生效的所有拆合股**（來自永久紀錄 `fcn/splits.json`）：`ticker`、`ratio`（例如「1 拆 8」）、`factor`、`effective_date`（生效日）、`last_date_before`（拆股前最後一天）、`detected_on`、`adjusted_history`（**從 2026-06-22 起**的還原後歷史價）、`raw_history`（從 2026-06-22 起的原始價） |
| `fill_days` | 前一次到這次之間，`history` 有、但沒被當作 asof 發布過的交易日：`date`、`prices` |
| `watch` | 單日漲跌超過 ±25% 的「請留意」：`ticker`、`date`、`prev_close`、`close`、`change_pct` |
| `history` | `latest.json` 的 history 原樣（約 6 個交易日） |
| `fx` | 國泰世華牌告即期買入：`date`、`time`、`source`、`USD`、`AUD`、`JPY`；抓不到為 `null`，原因在 `problems` |
| `generated_at_utc`、`problems`、`sources` | 共同欄位 |

**檢查規則**
1. 基本：`complete` 為 true、`problems` 空、剛好 26 檔且都是正數、`fetched_at_utc` 晚於 asof 當天 21:00 UTC。
2. 終值修正：這次 `history` 裡前一次 asof 那天的價格，和前一次的暫定價逐檔比。
   - 差 ≤0.01：一致，不列。
   - 差 >0.01 且 ≤0.5%：列入 `corrections`。
   - 差 >0.5%，或呈固定倍數（2、3、4、5、8、10…倍或其倒數，誤差 3% 內）：列入 `mismatch`，**只擋這一檔**，整檔仍是 `ok`。
   - 不是整數倍的，自動用 Nasdaq 歷史行情交叉比對，寫出哪個值吻合（相差 0.1% 內算吻合）。
3. 拆合股偵測：每天抓 26 檔近約 90 天（65 個交易日）的 Twelve Data **原始價**（adjust=none）；單日跳動超過 −40%／+67% 的代號，再抓還原價，比對兩者的比例找出拆合股比例和生效日。新發現的寫進**永久紀錄 `fcn/splits.json`**（舊的不刪），並寄 email 通知。
4. 單日漲跌超過 ±25%：列入 `watch`，不算失敗。

**晨間用法（建議）**：讀這個檔 → `status` 是 `ok` 才寫入 → 跳過 `mismatch_tickers` 的代號 → 用 `corrections` 改前一天、`fill_days` 補缺的日子、`prices` 寫當天。`splits` 有資料時，用 `adjusted_history` 換掉該檔拆股前的舊價。

**關於價格來源**：`latest.json` 的價格是 Twelve Data 的**拆股還原價**（預設），拆股後歷史價會被改寫成除以比例後的價格。這是 Twelve Data 的設計，`latest.json` 維持不變；拆股資訊改由 `splits` 提供。

### 拆合股永久紀錄 `fcn/splits.json`
- 和收盤價檢查同一次更新；每筆：`ticker`、`ratio`、`factor`、`effective_date`、`last_date_before`、`detected_on`。
- 只會新增、不會刪除，超過 90 天的拆合股也會一直保留。
- 目前紀錄：SOXX 1 拆 3（2026-11-05 生效）、SNDK 1 拆 8（2026-11-20 生效）。

### 拆股換算表 `fcn/split_adjust.json`（晨間不用自己判斷拆股）
- 和收盤價檢查同一次更新（`update-prices`），由 `fcn/build_split_adjust.py` 產生；**新檔案，不改動 latest.json、prices_checked.json、splits.json 的格式與路徑**。
- 欄位：`generated_at_utc`、`problems`、`sources`、`status`（`ok`／`partial`）、`usage`，以及 `splits`：每筆有 `ticker`、`ratio`、`factor`、`multiplier`（＝1÷factor）、`effective_date`、`last_date_before`、`rule`、`table_from`、`old_to_new`（`{日期: {old: 拆股前原始價, new: 還原後價}}`，只含拆股前的日子）。
- 晨間用法：本地歷史裡該代號、日期 ≤ `last_date_before` 的價格，若等於 `old` 就換成 `new`；比 `table_from` 更早的日期用 `multiplier` 乘；已經是 `new` 或日期 ≥ `effective_date` 的不用動。`status` 不是 `ok`（`problems` 會說明）時，該代號仍標註「拆股、歷史價未還原」。
- 保護：每天檢查「舊價÷新價」是否等於拆股比例（誤差 2% 內），不符就寫進 `problems`；當天沒抓到還原歷史（例如 Twelve Data 失敗）就沿用上次的表。
- 目前：SOXX 1 拆 3（96 天）、SNDK 1 拆 8（107 天）。

## 二、法說會行事曆 `earnings/calendar.json`
- **更新時間**：每天台灣 05:20（06:20 備援）（排程 `update-fcn-feeds`）；**程式**：`earnings/fetch_calendar.py`；**追蹤清單**：`earnings/watchlist.json`（要加代號就改這個檔）
- **範圍**：`latest.json` 的 26 檔＋台股 2330、2454、2317、2382、2303、3711。TSM＋2330、ASX＋3711 各合併成一筆；SPY、SOXX、SOXL 是 ETF，略過。
- **來源**：美股用 Nasdaq 財報行事曆（每天掃 3 天前到 10 週後）；台股用公開資訊觀測站「法人說明會一覽表」（上個月到下個月）。

| 欄位 | 說明 |
|---|---|
| `recent` | **最近 3 天內（含今天，台灣時間）已召開或已公布**的公司；晨間只在這裡有公司時才做研究 |
| `upcoming` | 今天之後的場次 |
| `all` | 全部場次 |
| 每筆 `ticker`、`name`、`market` | 代號（合併的寫成 `2330／TSM`）、名稱、美股／台股 |
| `period` | 美股：財報季末（如「財報季末 Oct/2026」）；台股：推估的季別（法說會月份的前一季） |
| `event` | `財報`（美股）、`法說會`、`受邀參加券商論壇`（台股；後者不是季度法說會，不列入 recent。判斷方式：季度法說會會上傳當天日期的新簡報，沒有新簡報或寫明受邀／參加的都算論壇） |
| `date`、`time` | **台灣日期**與時間；美股盤後公布的，台灣日期是隔天早上 |
| `confirmed` | `公司已公告`（台股，公開資訊觀測站）／`預估`（美股，Nasdaq 未標示是否公司確認） |
| `source` | 來源連結 |

查不到日期的代號寫在 `problems`，不估算。

## 三、新聞初篩 `news/raw.json`
- **更新時間**：每天台灣 05:20（06:20 備援）；**程式**：`news/fetch_news.py`；**名稱對照**：`news/aliases.json`
- **來源**：鉅亨網（美股、台股、外匯）、中央社財經 RSS、CNBC（Top News、Markets）RSS、MarketWatch RSS
- **時間範圍**：前一個美股交易日（台灣 06:00 起）到產出時間；週一從上週五 06:00 起。

| 欄位 | 說明 |
|---|---|
| `items` | 每則：`title`、`url`、`source`、`published_tw`（台灣時間）；標題提到 26 檔的另有 `tickers`。**不存內文** |
| `movers` | 26 檔單日漲跌超過 5%：`ticker`、`date`、`prev_close`、`close`、`change_pct`（`latest.json` 最後兩天） |
| `window_tw`、`count`、`count_with_tickers` | 時間範圍與則數 |

## 四、台股財報數字 `earnings/tw_financials.json`
- **更新時間**：每天台灣 05:20（06:20 備援）；**程式**：`earnings/tw_financials.py`；**範圍**：`earnings/watchlist.json` 的 `tw`
- **來源**：FinMind（公開資訊觀測站申報的財報）
- 每家公司 `quarters`（最近 8 季）：`period`、`revenue`（營收）、`gross_margin_pct`（毛利率）、`operating_margin_pct`（營業利益率）、`eps`、`inventory`（存貨）、`cogs`（營業成本）、`operating_cash_flow`（單季營業現金流，由年初累計數相減）、`inventory_qoq_pct`／`inventory_yoy_pct`（存貨季增／年增）、`inventory_days`（存貨週轉天數＝存貨÷當季營業成本×當季天數，**計算值**）、`inventory_days_qoq_pct`（天數季增）
- `monthly_revenue`（最近 12 個月）：`month`、`revenue`、`yoy_pct`
- 金額單位：新台幣元。

## 五、週一台股模型週報 `tw-models/latest/weekly_report.md`
- **更新時間**：每週一台灣 06:10（排程 `weekly-report`）；**程式**：`tw-models/weekly_report.py`
- 內容照抄現有檔案：水位燈號、總分、參考水位、紅黃燈指標；長期名單 8 檔與下次換股日；波段名單（預估停損價）；七三組合下次再平衡日；模擬資金三組的淨值、累計報酬、上週報酬、相對 0050。
- 「上週報酬」「相對 0050」由程式依 `tw-models/paper/nav.csv` 計算（檔案本身沒有這兩項）。
- 任一來源檔的 `problems` 以「資料檢查未通過」開頭 → 開頭寫「⚠️ 資料檢查未通過」與原因；其他 `problems`（例如「資料過舊」；「不是週五」這類一般說明 2026-12-16 起改放 `info`，不再列 problems）寫成「⚠️ 資料提醒」，避免把一般提醒誤標成檢查失敗。

## 六、email 通知（不用 AI）
- **程式**：`lib/notify.py`；**排程**：`.github/workflows/notify.yml`，在其他排程跑完後自動執行。
- **寄信條件**（一般日子沒事不寄）：
  - 任何排程失敗（同一個排程連續失敗只寄第一次）
  - 台股水位燈號（`overall_light`）轉色
  - 長期名單換股（列出換入、換出）
  - 美股市場風險燈號變差（綠→黃、黃→紅、綠→紅）
  - 任何輸出檔新出現「資料檢查未通過」
  - 美股收盤價檢查（`fcn/prices_checked.json`）轉為 `fail`
- **帳密**：沿用 GitHub 密鑰 `GMAIL_USER`、`GMAIL_APP_PASSWORD`。收件人預設寄給 `GMAIL_USER` 自己；要改可新增密鑰 `MAIL_TO`（多個用逗號隔開）。
