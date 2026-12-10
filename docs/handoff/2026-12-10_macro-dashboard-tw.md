# 交接：總經儀表板第二階段（台灣指標）— 開工前調查

狀態：**只做了來源調查，程式還沒寫**　｜　2026-12-10
申請內容：理專助手的「給工程師：總經儀表板加入台灣數據（第二階段）」（使用者會再貼一次）。重點：台灣指標加進同一個 `macro/dashboard.json`，代碼 `TW_` 開頭；每個 group 加 `region`（既有六組補 `"US"`）；不改美國指標代碼、欄位、groups 順序。

## 已確認
- **FinMind（現有方案可用）**：加權指數 `TaiwanStockPrice` data_id=TAIEX；外資買賣超 `TaiwanStockTotalInstitutionalInvestors`（name=Foreign_Investor，buy−sell，換成億元）。
- **FinMind 要付費等級**（現有方案回「Your level is register」）：`TaiwanBusinessIndicator`（景氣指標）、`InterestRate`、`GovernmentBondsYield`。不用。
- 匯率沿用 DEXTAUS／USDTWD，groups 引用即可。

## 開發環境網路（12/10 已加，使用者核准）
`www.cbc.gov.tw`、`nstatdb.dgbas.gov.tw`、`www.stat.gov.tw`、`index.ndc.gov.tw`、`portal.sw.nat.gov.tw`、`www.moea.gov.tw`、`www.tpex.org.tw`、`data.gov.tw`。
- 連得上：央行（302 轉址）、主計總處 nstatdb／stat、櫃買（302）、data.gov.tw。
- 國發會、經濟部回 403（可能擋程式，試換 User-Agent 或改用 data.gov.tw 的檔案連結）；關務署逾時。
- 正式排程在 GitHub Actions，不受這個清單限制；不通的網站可用分支上的 probe workflow 在 Actions 試。
- data.gov.tw 的 `api/v2/rest/dataset?q=` 回 405（要換查法，例如直接用資料集頁面的下載連結）。

## 下一步建議
1. 先做確定可行的：加權指數、外資買賣超（FinMind）＋ region 欄位。
2. 逐一找官方下載網址：主計總處（CPI、核心 CPI、失業率、GDP）、央行（重貼現率、五大銀行一年定存、M1B／M2）、櫃買（10 年公債）、國發會（景氣燈號、PMI）、經濟部（外銷訂單）、關務署（出口）。
3. 找不到的寫進 problems，回覆時列清楚。
