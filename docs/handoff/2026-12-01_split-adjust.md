# 交接：拆股換算表（fcn/split_adjust.json）

狀態：**程式與文件完成，等使用者開申請單合併後觀察**　｜　2026-12-01

## 做了什麼
- 新增 `fcn/build_split_adjust.py`，產生 `fcn/split_adjust.json`：每筆拆股一張「舊價→還原價」對照表（SOXX 1 拆 3、SNDK 1 拆 8），晨間照表換，不用自己判斷。
- `update-prices` 排程在收盤價檢查後多一步（失敗不影響其他步驟）。
- **沒有改任何既有檔案的格式或路徑**（latest.json、prices_checked.json、splits.json、晨間讀的 after_market.json 都沒動）。
- 欄位說明在 `docs/FCN_FEEDS.md`。

## 待辦
1. 合併後把 `split_adjust.json` 的欄位說明告訴理專助手；晨間（測試版）改成讀它，取代「標註拆股、歷史價未還原」。
2. 觀察幾天：`status` 是否維持 `ok`、`problems` 是否空。
3. 之後才考慮 `latest.json` 改原始價（會改變意義，要先做測試版）。

## 分支說明
- 本分支原本帶著暫停中的美股財報程式；已還原（程式仍在 git 紀錄 commit d979b91、ded6c9a，交接見 `2026-11-27_financials-us.md`）。
