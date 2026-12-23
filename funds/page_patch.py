"""（晨間更新用，尚未啟用）把 GitHub 的基金淨值與債券報價寫進頁面工作檔。

用法：python3 -I funds/page_patch.py <頁面工作檔路徑>
只替換工作檔中以 `const FUND_NAV = ` 與 `const BOND_PX = ` 開頭的兩行，其他行一字不動。
資料：funds/nav.json、bonds/quotes.json（raw.githubusercontent.com）。檢查不通過的那一行不改。
輸出：每行一個結果，「OK <名稱> <資料時間>」或「SKIP <名稱> <原因>」。只放公開資料，不碰客戶資料。
"""
import datetime, json, subprocess, sys, time

RAW = "https://raw.githubusercontent.com/sam1342139-a11y/stock-prices/main/"


def fetch(rel):
    url = RAW + rel + "?nocache=" + str(int(time.time()))
    r = subprocess.run(["curl", "-sS", "--max-time", "60", url], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("下載失敗")
    return json.loads(r.stdout)


def thin(hist, days=92, step=5):
    """近 days 天每天一點，更早每 step 點留一點，讓頁面不要太大。"""
    if not hist:
        return hist
    cut = (datetime.date.fromisoformat(hist[-1][0]) - datetime.timedelta(days=days)).isoformat()
    return [p for k, p in enumerate(hist) if p[0] >= cut or k % step == 0]


def replace_line(lines, prefix, new_line):
    idx = [i for i, l in enumerate(lines) if l.startswith(prefix)]
    if len(idx) != 1:
        raise RuntimeError("頁面裡 %s 的行數是 %d，不是 1" % (prefix.strip(), len(idx)))
    lines[idx[0]] = new_line


def main(path):
    lines = open(path, encoding="utf-8").read().split("\n")
    try:
        nav = fetch("funds/nav.json")
        funds = nav.get("funds") or []
        if not funds or not nav.get("generated_at_utc") or not any(f.get("latest_nav") for f in funds):
            raise RuntimeError("nav.json 沒有淨值資料")
        for f in funds:
            f["history_1y"] = thin(f.get("history_1y") or [])
        data = {"generated_at_utc": nav["generated_at_utc"], "problems": nav.get("problems") or [], "funds": funds}
        replace_line(lines, "const FUND_NAV = ",
                     "const FUND_NAV = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) +
                     "; // 基金淨值與配息（GitHub funds/nav.json；推算年化配息率是推算值）")
        print("OK FUND_NAV", nav["generated_at_utc"])
    except Exception as e:  # noqa: BLE001
        print("SKIP FUND_NAV", e)
    try:
        q = fetch("bonds/quotes.json")
        bonds = q.get("bonds") or []
        if not bonds or not all(b.get("id") and b.get("cur") and b.get("mat") for b in bonds):
            raise RuntimeError("quotes.json 沒有報價資料")
        replace_line(lines, "const BOND_PX = ",
                     "const BOND_PX = " + json.dumps(bonds, ensure_ascii=False, separators=(",", ":")) +
                     "; // 國外債券參考報價（GitHub bonds/quotes.json；國泰世華贖回參考報價，不含應計利息）")
        print("OK BOND_PX", q.get("generated_at_utc"))
    except Exception as e:  # noqa: BLE001
        print("SKIP BOND_PX", e)
    open(path, "w", encoding="utf-8").write("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1])
