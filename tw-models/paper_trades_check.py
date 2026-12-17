"""Checks for the paper trade log (run on GitHub, where the raw data cache is). Writes tw-models/reports/paper_trades_check.md.

  1. NAV identity: the engine with fill logging gives exactly the same NAV curve as the engine on main (diff 0)
  2. Reconciliation per portfolio: fee + tax + slippage = costs_ntd; cash rebuilt from the rows = engine cash;
     shares rebuilt from the rows (incl. dividend rows) = engine holdings; buy amount + fee = holding cost
  3. Simulated rebalance: the same paper strategies started on 2026-09-01 so the 2026-10-15 quarterly change is
     inside the run; checks 1-2 again plus "移出" / "新進" rows on that day
  4. Append-only: appending the same rows twice adds nothing
  5. latest.json: every field equal to main's code run on the same data, except generated_at_utc and the new
     recent_trades fields; plus the effect of the 2026-12-07 data repair vs the committed latest.json

Usage: python3 tw-models/paper.py && python3 tw-models/paper_trades_check.py <main backtest.py> <latest.json from
       main's code on the same data> <committed latest.json on main>
"""
import importlib.util, json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(os.path.dirname(HERE), "lib"))
import common as C
import twdata as T
import backtest as B
import paper as P
import paper_trades as PT

TEST_START = "2026-09-01"
L, FAILS = [], []


def ok(cond, msg):
    L.append("- %s %s" % ("✅" if cond else "❌", msg))
    if not cond:
        FAILS.append(msg)


def load_orig(path):
    spec = importlib.util.spec_from_file_location("backtest_main", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.Sell, m.Buy = B.Sell, B.Buy      # strategies build orders with the current classes
    return m


def run_pair(orig, cfg, kind, start, end):
    cal = T.calendar(start, end)
    old = orig.run(P.strategy(cfg, kind, cal[0]), start, end, delisted=T.delisted())
    cap2 = {}

    def strat2(d, br):
        cap2["br"] = br
        return inner2(d, br)
    inner2 = P.strategy(cfg, kind, cal[0])
    new2 = B.run(strat2, start, end, delisted=T.delisted())
    return cal, new2, cap2["br"], old


def reconcile(kind, cal, res, br, label):
    rows = PT.rows_from_fills(res["fills"], kind, cal)
    trade = [r for r in rows if not r["reason"].startswith(("股利", "權值"))]
    div = [r for r in rows if r["reason"].startswith(("股利", "權值"))]
    costs = sum(r["fee"] + r["tax"] + r["slippage"] for r in trade)
    m = B.metrics(res)
    ok(abs(round(costs) - m["costs_ntd"]) <= 1, "%s %s：手續費＋證交稅＋滑價 %.0f，costs_ntd %s（手續費＋證交稅 %.0f、滑價 %.0f）" % (
        label, kind, costs, m["costs_ntd"], sum(r["fee"] + r["tax"] for r in trade), sum(r["slippage"] for r in trade)))
    cash = res["initial"]
    for r in trade:
        cash += (-(r["amount"] + r["fee"])) if r["side"] == "buy" else (r["amount"] - r["fee"] - r["tax"])
    ok(abs(cash - br.cash) < 1, "%s %s：由紀錄推算現金 %.0f，引擎現金 %.0f" % (label, kind, cash, br.cash))
    sh = {}
    for r in rows:
        sh[r["code"]] = sh.get(r["code"], 0) + (r["shares"] if r["side"] == "buy" else -r["shares"])
    end = cal[-1]
    worst = 0.0
    for c in set(sh) | set(br.pos):
        s = T.prices(c)
        i = s.at(end)
        eng = br.pos[c]["shares"] * PT._cum(s, i) if c in br.pos else 0.0
        worst = max(worst, abs(sh.get(c, 0) - eng))
    ok(worst < 0.01, "%s %s：由紀錄推算持股股數與引擎持股一致（最大差 %.4f 股；含 %d 筆股利再投入列）" % (label, kind, worst, len(div)))
    cost_diff = 0.0
    for c, p in br.pos.items():
        buys = [r for r in trade if r["code"] == c]
        if all(r["side"] == "buy" for r in buys):
            cost_diff = max(cost_diff, abs(sum(r["amount"] + r["fee"] for r in buys) - p["cost"]))
    ok(cost_diff < 1, "%s %s：買進金額＋手續費＝持股成本（最大差 %.2f 元）" % (label, kind, cost_diff))
    return rows


def main():
    global L
    orig = load_orig(sys.argv[1])
    main_latest = json.load(open(sys.argv[2], encoding="utf-8"))
    committed = json.load(open(sys.argv[3], encoding="utf-8")) if len(sys.argv) > 3 else None
    cfg = T.config()
    start = cfg.get("paper", {}).get("start", "2026-11-23")
    end = T.calendar()[-1]
    gaps = T.market_gaps()
    L.extend(["# 模擬帳戶買賣紀錄檢查", "", "資料到 %s。模擬資金，非真實帳戶；非投資建議。" % end, "",
              "## 1. 模擬期間（%s 起）" % start, ""])
    counts = {}
    for kind in P.NAMES:
        cal, res, br, old = run_pair(orig, cfg, kind, start, end)
        diff = max(abs(a[1] - b[1]) for a, b in zip(res["curve"], old["curve"]))
        ok(len(res["curve"]) == len(old["curve"]) and diff == 0, "%s：淨值與原本算法差異 %s（%d 天）" % (kind, diff, len(res["curve"])))
        rows = reconcile(kind, cal, res, br, "模擬期間")
        counts[kind] = rows
    L += ["", "| 組合 | 筆數 | 買 | 賣 | 股利再投入 | 首次建倉日 |", "|---|---|---|---|---|---|"]
    for k, rows in counts.items():
        L.append("| %s | %d | %d | %d | %d | %s |" % (k, len(rows), sum(r["side"] == "buy" and not r["reason"].startswith("股利") for r in rows),
                 sum(r["side"] == "sell" for r in rows), sum(r["reason"].startswith("股利") for r in rows),
                 min((r["date"] for r in rows if r["reason"] == "首次建倉"), default="—")))
    L += ["", "## 2. 模擬換股測試（%s 起跑，包含 10 月每季換股）" % TEST_START, ""]
    for kind in ("core_satellite", "long"):
        cal, res, br, old = run_pair(orig, cfg, kind, TEST_START, end)
        diff = max(abs(a[1] - b[1]) for a, b in zip(res["curve"], old["curve"]))
        ok(diff == 0, "%s：淨值與原本算法差異 %s" % (kind, diff))
        rows = reconcile(kind, cal, res, br, "換股測試")
        outs = [r for r in rows if r["reason"] == "每季換股：移出"]
        ins = [r for r in rows if r["reason"] == "每季換股：新進"]
        reb = [r for r in rows if "再平衡" in r["reason"]]
        ok(bool(outs) and bool(ins), "%s：換股有記到賣出（移出 %d 筆）與買進（新進 %d 筆），再平衡 %d 筆，日期 %s" % (
            kind, len(outs), len(ins), len(reb), "、".join(sorted({r["date"] for r in outs + ins})) or "—"))
        if kind == "core_satellite":
            L += ["", "七三組合換股測試的紀錄（換股那天）：", "", "| 日期 | 買賣 | 代號 | 名稱 | 股數 | 價格 | 金額 | 手續費 | 證交稅 | 原因 |", "|---|---|---|---|---|---|---|---|---|---|"]
            day = sorted({r["date"] for r in outs + ins})
            for r in rows:
                if day and r["date"] == day[0]:
                    L.append("| %s | %s | %s | %s | %.2f | %.2f | %s | %.0f | %.0f | %s |" % (
                        r["date"], "買" if r["side"] == "buy" else "賣", r["code"], r["name"], r["shares"], r["price"],
                        format(round(r["amount"]), ","), r["fee"], r["tax"], r["reason"]))
            L.append("")
    L += ["## 3. 不重複追加", ""]
    rows = [r for k in counts for r in counts[k]]
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "t.csv")
        _, a1 = PT.append(p, rows)
        _, a2 = PT.append(p, rows)
        nxt = dict(rows[-1], date="9999-12-31")
        _, a3 = PT.append(p, rows + [nxt])
    ok(a1 == len(rows) and a2 == 0 and a3 == 1, "第一次寫入 %d 筆、同樣資料再跑一次新增 %d 筆、多一天新增 %d 筆" % (a1, a2, a3))
    ok(not gaps, "個股行情沒有整天缺漏的交易日%s" % ("（仍缺：%s）" % "、".join(gaps) if gaps else ""))
    L += ["", "## 4. latest.json 修改前後比對（同一份資料，main 的程式 vs 這次的程式）", ""]
    new_latest = json.load(open(C.out_path("tw-models/paper/latest.json"), encoding="utf-8"))
    skip = {"generated_at_utc", "recent_trades", "recent_trades_note"}
    keys = [k for k in main_latest if k not in skip]
    diffs = [k for k in keys if main_latest.get(k) != new_latest.get(k)]
    for k in keys:
        L.append("- %s %s" % ("相同" if k not in diffs else "**不同**", k))
    ok(not diffs, "原有 %d 個欄位逐一相同（不含 generated_at_utc）" % len(keys))
    ok("recent_trades" in new_latest and len(new_latest["recent_trades"]) <= 30,
       "新增 recent_trades（%d 筆）" % len(new_latest.get("recent_trades", [])))
    if committed:
        L += ["", "## 5. 補回 12/07 資料後，模擬資金數字的變化（main 目前的 latest.json → 修正後）", "",
              "| 組合 | 淨值（前） | 淨值（後） | 報酬（前） | 報酬（後） | 最大回撤（前） | 最大回撤（後） |", "|---|---|---|---|---|---|---|"]
        for k, p in new_latest["portfolios"].items():
            q = committed["portfolios"].get(k, {})
            L.append("| %s | %s | %s | %s%% | %s%% | %s%% | %s%% |" % (p["name"], format(q.get("nav", 0), ","), format(p["nav"], ","),
                     q.get("return_pct"), p["return_pct"], q.get("max_drawdown_pct"), p["max_drawdown_pct"]))
        L += ["", "每月報酬：%s → %s" % (json.dumps(committed.get("monthly_return_pct"), ensure_ascii=False),
                                     json.dumps(new_latest.get("monthly_return_pct"), ensure_ascii=False))]
    L.insert(2, "**結果：%s**" % ("全部通過" if not FAILS else "有 %d 項沒通過" % len(FAILS)))
    L.insert(3, "")
    os.makedirs(C.out_path("tw-models/reports"), exist_ok=True)
    open(C.out_path("tw-models/reports/paper_trades_check.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
