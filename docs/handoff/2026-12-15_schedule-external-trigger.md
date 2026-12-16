# 交接：排程準時（外部觸發晨間補跑）2026-12-15

## 背景
- 12/12～12/15 GitHub 內建排程延遲 12～15 小時（建立時間就已延遲，不是排隊），很多次整批沒觸發；12/14 10:51 UTC 後到 12/15 00:35 UTC 完全沒有執行。
- 12/12 一次 update-prices 被取消：共用 `write-main` 群組，update-fcn-feeds 執行中時 update-macro 排進來，把等待中的 update-prices 擠掉（GitHub 同群組只留一個等待中）。
- tw-models-backfill 每小時排程已無工作（每次約 10 秒），但和 update-tw-models 共用 `tw-models-data` 群組，可能擠掉它的等待中執行。

## 這次的修改
- 新增 `morning-kick` 工作流程＋`lib/morning_kick.py`：由 cron-job.org（台灣時間週二～六 05:40、06:50）呼叫；檢查四個檔案今天 05:00 後是否更新，沒更新的依序觸發 update-prices → update-macro → update-fx → update-regime；最後檢查 latest.json 是否 complete 且資料日＝前一個美股交易日，不是就寄信。
- 五個原 write-main 排程改成各自的群組（`${{ github.workflow }}`）；update-macro 推送改為重試 5 次。
- tw-models-backfill：每小時排程改為季報期限後 3 天各一次；修正「回補完成後季報重抓不會啟動」（檢查進度那步原本只看 remaining）。
- fetch_prices.py：連線錯誤／逾時也會重試（從 fix/fetch-prices-retry 分支移植；HTTP 429 部分 #35 已處理）。
- 12/16 追加：延遲的排程在美股盤中執行（12/15 15:45 UTC）把盤中價當 12/15 收盤價寫入、標 complete，之後的備援又因「6 小時內已更新」被略過。修正：`lib/common.py` 新增 `us_bar_final()`，紐約時間 16:15 前不收當天日線（fetch_prices.py、fcn/check_prices.py、regime/fetch_regime.py）；收盤價備援改成以 UTC 21:00 後是否已更新判斷。12/16 已手動重跑收盤價與燈號。
- GitHub 內建排程全部保留當備援。晨間讀的檔案格式、路徑不變。

## 待辦
- 使用者在 cron-job.org 建兩個工作（步驟見 docs/SETUP.md「晨間補跑」），權杖只放 cron-job.org。
- 合併後第一個早上確認 Actions → morning-kick 有執行紀錄、latest.json asof 正確。
- `lib/morning_kick.py` 的 NYSE 休市日只列到 2027，2027 年底要補 2028。
- fine-grained 權杖到期前要換新。
- fix/fetch-prices-retry 分支：使用者同意刪除，但這邊沒有刪除分支的權限，請使用者在 GitHub → Branches 自行刪除（原 commit 4a2fe2b，內容已涵蓋）。
- 下次季報期限（2027-04-01）後確認 tw-models-backfill 有重抓季報。
