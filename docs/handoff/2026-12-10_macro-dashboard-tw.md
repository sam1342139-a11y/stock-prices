# 交接：總經儀表板第二階段（台灣指標）

狀態：**完成、本地實跑成功，已開申請單，等使用者合併**　｜　2026-12-10

## 做了什麼
- 新增 `macro/fetch_dashboard_tw.py`（15 個 `TW_` 指標＋`tw_fx` 引用 DEXTAUS／USDTWD），由 `fetch_dashboard.py` 呼叫，輸出同一個 `macro/dashboard.json`（約 120 KB）。
- 每個 group 加 `region`；美國六組補 `"US"`，代碼、欄位、順序不變。台灣部分整體失敗也不影響美國。
- `update-macro` 儀表板步驟加 `FINMIND_TOKEN`。
- 來源與欄位見 `macro/README.md`。

## 已知限制
- 央行五大銀行存放款利率（A13Rate.csv）自 2025-12 起只更新土地銀行 → `TW_DEPOSIT1Y` 停在 2025-11，寫在 note／problems。可另找來源（例如央行「金融機構牌告存放款利率」每日檔），但它沒有歷史。
- 10 年公債用央行月資料（次級市場），不是每日。
- 經濟部外銷訂單網站很慢。

## 開發環境網路（12/10 使用者核准加入）
www.cbc.gov.tw、nstatdb.dgbas.gov.tw、www.stat.gov.tw、index.ndc.gov.tw、portal.sw.nat.gov.tw、www.moea.gov.tw、www.tpex.org.tw、data.gov.tw、ws.dgbas.gov.tw、ws.ndc.gov.tw、service.moea.gov.tw、web02.mof.gov.tw（正式排程在 GitHub，不受影響）。

## 待辦
- 合併後看第一次排程的 problems（尤其經濟部是否逾時）。
- 專案端：總經分頁加「美國／台灣」切換，先做測試版。
