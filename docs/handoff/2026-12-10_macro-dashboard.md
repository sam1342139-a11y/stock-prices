# 交接：總經儀表板資料檔（macro/dashboard.json）

狀態：**程式完成、本地實跑成功，已開申請單，等使用者合併**　｜　2026-12-10

## 做了什麼
- 新增 `macro/fetch_dashboard.py` → `macro/dashboard.json`：26 個指標、6 組、近 5 年走勢，約 89 KB。
- 接在 `update-macro` 排程（台灣週二～六 05:50，06:50 備援）`fetch_macro.py` 後面；失敗不影響 macro.json。
- **`macro/macro.json` 沒有改**。

## 和申請單不同的地方（已告知使用者）
- 排程時間：沿用現有 05:50／06:50，不另排 07:20（GitHub 排程常延遲 1～1.5 小時，07:20 會趕不上晨間）。
- PCE 住房分項 FRED 只有季資料（DHUTRG3Q086SBEA）；另加 CPI 住房分項月資料（CUSR0000SAH1）。PCE 能源用 DNRGRG3M086SBEA。
- 加了 `generated_at_utc`、`sources`（專案規則要求），`fetched_at_utc` 保留。
- 高收益債利差 FRED 只有約近 3 年，`note` 註明。
- 2025-10 的 CPI 在 FRED 沒有資料，所以 2026-10 的 CPI／核心 CPI／CPI 住房年增率算不出，寫在 problems（不估算）。

## 待辦
- 合併後看第一次排程的 problems。
- 專案端（理專助手）：晨間讀 dashboard.json、做「總經」分頁測試版。
