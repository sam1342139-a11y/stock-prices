# fcn-monitor/（FCN 每日燈號監控）

每天美股收盤價抓好後，自動計算每檔 FCN 商品離敲出、敲入還差多少，並寄 Email 給你。

| 檔案 | 用途 |
|---|---|
| `monitor.py` | 計算燈號並寄信的程式 |

## 什麼時候執行
**2026-12-24 起停止自動寄信**：燈號改由晨間簡報每天提供一次。程式與密鑰都保留，需要時可手動執行（Actions → fcn-monitor → Run workflow）；要恢復自動寄信，把 `.github/workflows/fcn-monitor.yml` 裡註解掉的 `workflow_run` 三行加回去。
（原本是每日股價 `update-prices` 跑完後自動接著執行。）
排程設定在 `.github/workflows/fcn-monitor.yml`。
想立刻手動執行：GitHub 上方點 **Actions** → **fcn-monitor** → **Run workflow**。

## 燈號規則（與「FCN 持股燈號追蹤」網頁一致）

| 燈號 | 意思 |
|---|---|
| 🔵 | 所有標的現價都**達到 KO**，將提前出場 |
| 🟠 | 有標的**低於 KI**，但 KI 是歐式（到期日才比價），目前只是預覽 |
| 🔴 | **到期日比價**時仍有標的跌破 KI，恐需換股 |
| 🟡 | 持有中；最弱標的離 KI 不到 10% 會加註「接近 KI」 |
| ⚪ | 抓不到價格 |

另外：
- 14 天內到期的商品會列在信件最上方。
- **已到期的商品自動停止監控**；有換股的，改追蹤換股標的現價 vs 換股價。

※ 以每日收盤價估算，未計入 KO 記憶（曾觸價），實際以商品條件書與網頁為準。

## 商品資料放在哪裡？（重要）
**商品條件不放在任何檔案裡**，而是存在 GitHub 密鑰，外人看不到：
GitHub → **Settings** → **Secrets and variables** → **Actions**

| 密鑰名稱 | 內容 |
|---|---|
| `FCN_PRODUCTS` | 商品條件（格式見下方），**不要放客戶姓名** |
| `GMAIL_USER` | 寄信用的 Gmail 地址 |
| `GMAIL_APP_PASSWORD` | 該 Gmail 的「應用程式密碼」（16 碼，不是登入密碼） |
| `MAIL_TO` | 收信地址，多個用逗號分隔；不填就寄給 `GMAIL_USER` |

`FCN_PRODUCTS` 格式（由 Claude 從「FCN 持股燈號追蹤」網頁整理產生，不含客戶姓名；以下數字僅為範例）：

```json
[
  {"code": "範例A", "type": "FCN", "maturity": "2027-01-31",
   "legs": [{"t": "AAPL", "ko": 100.0, "ki": 60.0, "k": 75.0}]},
  {"code": "範例B", "type": "FCN", "maturity": "2026-12-31", "swap": "MSFT",
   "legs": [{"t": "MSFT", "ko": 200.0, "ki": 120.0, "k": 150.0}]}
]
```

- `maturity`：到期日（最後一期配息期間結束日），過了就停止監控
- `legs`：每檔標的的 KO、KI、換股價 `k`
- `swap`：已換股的標的代號；有填的話，到期後改追蹤這檔的現價 vs 換股價

要新增、刪除商品或修改條件，請找 Claude 幫你產生新的內容，再貼到 `FCN_PRODUCTS` 密鑰（按 Update）。

⚠️ 連結標的必須在每日股價追蹤的 26 檔清單裡，不在清單裡的請找 Claude 加入。
⚠️ 標的如果**股票分割**（例如 1 拆 3），敲出價、敲入價也要跟著調整，否則燈號會錯。
