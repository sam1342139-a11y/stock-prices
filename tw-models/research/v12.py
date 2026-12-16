"""Taiwan model v1.2 research: goal = return close to 0050 with a clearly smaller drawdown.

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule.
Rules are fixed in tw-models/research/config_v12.json before running.

  A. core/satellite: 0050 {50,60,70,80}% + long list v1.0 (rules unchanged), quarterly rebalance        4
  B. A x regime overlay on total exposure (green/yellow/red = 100/80/60 or 100/70/40); the rest goes to
     the defensive ETF 00719B (dividends included) or, before its listing, cash earning the CBC five-bank
     1-year deposit rate; checked at each month end, a new colour must repeat 2 months running          8
  C. comparison: 0050 100%, long 100% (the current 70/30 is A's 70%)                                     2
  D. sensitivity: 70/30 with both overlays but confirm after 1 month                                     2
                                                                                                total 16
  Costs and fills are the v1.0 engine's (tw-models/backtest.py). All start on the same day, fully invested.

Usage: FINMIND_TOKEN=... python3 tw-models/research/v12.py
   -> docs/RESEARCH_v1.2.md, docs/img/RESEARCH_v12.png, tw-models/research/results_v12.json
"""
import datetime, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
TW = os.path.dirname(HERE)
ROOT = os.path.dirname(TW)
sys.path.insert(0, HERE)
sys.path.insert(1, TW)
sys.path.insert(2, os.path.join(ROOT, "lib"))
import twdata as T
import backtest as B
import models as M
import v11 as V  # shared helpers: run (with turnover log), daily_returns, stats, turnover_by_year, chart

RC = json.load(open(os.path.join(HERE, "config_v12.json"), encoding="utf-8"))
CFG = T.config()
BOND = RC["defensive_etf"]
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
EMPTY = set()  # signal days on which the long list came back empty (would leave that sleeve in cash)


# ------------------------------------------------------------------ data
def fetch_bond(problems):
    """00719B prices and dividends from FinMind into the (not saved) research data dir."""
    try:
        import fetch_history as H
        end = T.calendar()[-1]
        hdr, rows = H.get_prices(BOND, end)
        H.write_gz(os.path.join(T.DATA, "prices", BOND + ".csv.gz"), hdr, rows)
        hdr, rows = H.get_dividends(BOND, end)
        H.write_gz(os.path.join(T.DATA, "dividends", BOND + ".csv.gz"), hdr, rows)
    except Exception as e:
        problems.append("%s 歷史資料抓不到（%s），防守部位全期改用現金（定存利率）" % (BOND, e))
    s = T.prices(BOND)
    return s.dates[0] if s.dates else None


def deposit_rates(problems):
    """{YYYY-MM: annual % } CBC five-bank 1-year fixed deposit rate (same source as the macro dashboard)."""
    try:
        sys.path.insert(3, os.path.join(ROOT, "macro"))
        import fetch_dashboard_tw as D
        rows, _ = D.deposit_1y()
        return {d[:7]: v for d, v in rows}
    except Exception as e:
        problems.append("央行定存利率抓不到（%s），2018 年前的現金部位不計利息" % e)
        return {}


def color(total):
    lv = CFG["regime_tw"]["levels"]
    return "green" if total <= lv[0]["max_score"] else ("yellow" if total <= lv[1]["max_score"] else "red")


# ------------------------------------------------------------------ strategy
def strategy(w_core, scheme, confirm, reg, rates, bond_start, cal):
    """0050 w_core + long list (1 - w_core) of the invested part; invested part set by the regime overlay."""
    rdays = set(M.rebalance_days(CFG))
    nxt = {a: b for a, b in zip(cal, cal[1:])}
    month_end = {d for d in cal if nxt.get(d, "9999")[:7] != d[:7]}
    st = {"picks": None, "E": None, "colors": [], "bond_on": False, "started": False}
    last_rate = [0.0]

    def strat(d, br):
        # cash interest before the defensive ETF exists (CBC rate of the month, or the latest known)
        r = rates.get(d[:7])
        if r is not None:
            last_rate[0] = r
        if br.cash > 0 and (not bond_start or d < bond_start or not st["bond_on"]):
            br.cash *= 1 + last_rate[0] / 100 / 252
        need = False
        if not st["started"]:
            st["started"] = need = True
        if w_core < 1 and (st["picks"] is None or nxt.get(d) in rdays):
            st["picks"] = M.long_rank(d, CFG)[0]
            if not st["picks"]:
                EMPTY.add(d)
            need = True
        if scheme:
            if st["E"] is None:
                st["E"] = scheme[color(reg[d]["total"])] if d in reg else 1.0
            if d in month_end and d in reg:
                st["colors"].append(color(reg[d]["total"]))
                last = st["colors"][-confirm:]
                if len(last) == confirm and len(set(last)) == 1 and scheme[last[0]] != st["E"]:
                    st["E"] = scheme[last[0]]
                    need = True
        else:
            st["E"] = 1.0
        bond_ok = bool(bond_start) and nxt.get(d, "") >= bond_start
        if bond_ok and not st["bond_on"]:
            st["bond_on"] = True
            need = need or st["E"] < 1
        if not need:
            return []
        E = st["E"]
        tg = {}
        if w_core > 0:
            tg["0050"] = w_core * E
        picks = st["picks"] or []
        for c in picks:
            tg[c] = tg.get(c, 0) + (1 - w_core) * E / len(picks)
        if E < 1 and st["bond_on"]:
            tg[BOND] = 1 - E
        return B.target_orders(br, d, tg, "v1.2 研究再平衡")
    return strat


def name(w, scheme_key, confirm):
    base = {1.0: "0050 100%", 0.0: "長期 100%"}.get(w, "0050 %d%%＋長期 %d%%" % (round(w * 100), round(100 - w * 100)))
    if not scheme_key:
        return base
    return "%s・燈號 %s%s" % (base, scheme_key, "（連 1 次就調）" if confirm == 1 else "")


# ------------------------------------------------------------------ main
def main():
    problems = []
    start, end = RC["start"], T.calendar()[-1]
    cal = T.calendar(start, end)
    bond_start = fetch_bond(problems)
    rates = deposit_rates(problems)
    reg = M.regime_map()
    dl = T.delisted()
    runs = []
    for w in RC["core_weights"]:
        runs.append((w, None, RC["regime_confirm"], "A"))
    for w in RC["core_weights"]:
        for k in RC["regime_schemes"]:
            runs.append((w, k, RC["regime_confirm"], "B"))
    runs += [(1.0, None, 2, "C"), (0.0, None, 2, "C")]
    for k in RC["regime_schemes"]:
        runs.append((RC["sensitivity"]["core_weight"], k, RC["sensitivity"]["confirm"], "D"))
    res, groups = {}, {}
    for w, k, cf, g in runs:
        n = name(w, k, cf)
        res[n] = V.run(n, strategy(w, RC["regime_schemes"].get(k), cf, reg, rates, bond_start, cal), start, end, dl)
        groups[n] = g
    if EMPTY:
        problems.append("長期名單在 %d 個換股訊號日是空的（%s 等），那段期間衛星部位等於放現金" % (len(EMPTY), "、".join(sorted(EMPTY)[:3])))
    periods = {"full": start}
    if bond_start and bond_start > start:
        periods["bond"] = bond_start
    out = {"generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "problems": problems,
           "sources": [{"name": "FinMind（tw-models 快取的歷史資料；00719B 研究時另抓）", "url": "https://api.finmindtrade.com/api/v4/data"},
                       {"name": "中央銀行 五大銀行一年期定存固定利率", "url": "https://www.cbc.gov.tw/public/data/OpenData/A13Rate.csv"}],
           "period": [start, end], "bond_start": bond_start, "combinations_tested": len(runs), "goal": RC["goal"],
           "results": {}}
    for n, r in res.items():
        rets = V.daily_returns(r["curve"])
        tv = V.turnover_by_year(r)
        vals = [v for v in tv.values() if v is not None]
        out["results"][n] = {"group": groups[n],
                             "stats": {p: V.stats([x for x in rets if x[0] >= s]) for p, s in periods.items()},
                             "avg_turnover": round(sum(vals) / len(vals), 2) if vals else None,
                             "turnover_by_year": tv}
    for p in periods:
        b = out["results"]["0050 100%"]["stats"][p]
        for n, x in out["results"].items():
            s = x["stats"][p]
            x.setdefault("meets_goal", {})[p] = bool(s and b and s["cagr_pct"] >= RC["goal_cagr_ratio"] * b["cagr_pct"]
                                                    and s["mdd_pct"] >= b["mdd_pct"] + RC["goal_mdd_better_pp"])
    for n, r in res.items():
        out["results"][n]["stress"] = {k: stress(r["curve"], v) for k, v in RC["stress_tests"].items()}
    json.dump(out, open(os.path.join(HERE, "results_v12.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    show = ["0050 100%", "0050 70%＋長期 30%", "長期 100%"]
    best = sorted([n for n, x in out["results"].items() if x["meets_goal"]["full"] and n not in show],
                  key=lambda n: -out["results"][n]["stats"]["full"]["sharpe"])[:2]
    if not best:
        best = sorted([n for n, x in out["results"].items() if x["group"] == "B"],
                      key=lambda n: -out["results"][n]["stats"]["full"]["sharpe"])[:2]
    chart({n: V.daily_returns(res[n]["curve"]) for n in show + best}, os.path.join(ROOT, "docs", "img", "RESEARCH_v12.png"),
          "淨值（%s 起，對數刻度）" % start[:4])
    report(out, periods, best)
    print("done")


def stress(curve, w):
    """Drawdown episode: lowest NAV in [from, to] vs the highest NAV since peak_from before it; return over
    [from, to]; trading days from the low until NAV is back at that high (None = not yet)."""
    pts = [(d, v) for d, v in curve if w["peak_from"] <= d]
    win = [(d, v) for d, v in pts if w["from"] <= d <= w["to"]]
    if not win:
        return {}
    td, tv = min(win, key=lambda x: x[1])
    pd, pv = max([(d, v) for d, v in pts if d <= td], key=lambda x: x[1])
    after = [d for d, v in pts if d > td and v >= pv]
    k = [d for d, _ in pts]
    before = [v for d, v in curve if d < w["from"]]
    base = before[-1] if before else win[0][1]
    return {"peak_date": pd, "low_date": td, "drawdown_pct": round((tv / pv - 1) * 100, 2),
            "period_return_pct": round((win[-1][1] / base - 1) * 100, 2),
            "recovered_on": after[0] if after else None,
            "recovery_trading_days": (k.index(after[0]) - k.index(td)) if after else None}


def chart(curves, path, title):
    """Same drawing as v11.chart, with a title that fits this study (no in/out-of-sample split here)."""
    try:
        import matplotlib.pyplot as plt
    except Exception:
        return
    orig = plt.Axes.set_title
    plt.Axes.set_title = lambda self, *a, **k: orig(self, title, **k)
    try:
        V.chart(curves, path)
    finally:
        plt.Axes.set_title = orig


# ------------------------------------------------------------------ report (phone friendly)
def report(o, periods, featured):
    R = o["results"]
    b = R["0050 100%"]["stats"]["full"]
    L = ["# 台股模型 v1.2 研究（目標：報酬接近 0050、回撤明顯較小）", "",
         "> **只做研究，不改正式規則。** config.json、每日名單、模擬資金、排程都沒有動。" + FOOTER, "",
         "## 先講清楚",
         "- **總共測 %d 組**（核心／衛星 4 組、加燈號調整 8 組、對照 2 組、敏感度 2 組；現行七三組合就是「0050 70%%＋長期 30%%」那組）。規則在跑之前寫進 `tw-models/research/config_v12.json`；跑完只改過一次起算日（原因見下），其他沒改。" % o["combinations_tested"],
         "- **評分標準**：年化報酬 ≥ 0050 的 85%%（≥ %.2f%%），**而且**最大回撤比 0050 小 5 個百分點以上（≥ %.2f%%）。" % (0.85 * b["cagr_pct"], b["mdd_pct"] + 5),
         "- 期間：%s ～ %s。成本同 v1.0 回測（手續費、證交稅、滑價、隔天開盤成交）。" % (o["period"][0], o["period"][1]),
         "- 燈號調整：每月底看水位燈號，同色連續 2 個月才改總持股；沒投入的部分放 %s（含息）%s。" % (
             BOND, "；%s 上市前（%s 以前）放現金，按央行五大銀行一年期定存利率計息" % (BOND, o["bond_start"]) if o["bond_start"] and o["bond_start"] > o["period"][0] else ""),
         "- 00719B 是美元計價的美國短天期公債 ETF，台幣報酬含匯率漲跌。",
         "- **為什麼從 2019 年起算**：長期名單 v1.0 的資料 2019 年才完整。第一次試跑從 2016 年起，發現 2016～2018 長期名單是空的（等於放現金，報酬每年約 1%），會讓組合看起來比較穩，所以改從 2019 年起算，並加上「名單空白」檢查。", ""]
    ok = [n for n, x in R.items() if x["meets_goal"]["full"]]
    L += ["## 結論", ""]
    if ok:
        L.append("**同時達標的組合（%d 組）**：%s" % (len(ok), "、".join(ok)))
    else:
        L.append("**沒有任何組合同時達標。**")
    if "bond" in periods:
        ok2 = [n for n, x in R.items() if x["meets_goal"]["bond"]]
        L.append("")
        L.append("（只看 %s 起：%s）" % (o["bond_start"], "、".join(ok2) if ok2 else "也沒有組合達標"))
    ov = [x for x in R.values() if x["group"] == "B"]
    pl = [x for x in R.values() if x["group"] == "A"]
    if ov and pl:
        avg = lambda xs, k: sum(x["stats"]["full"][k] for x in xs) / len(xs)
        L += ["", "**白話**：",
              "- 只調核心／衛星比例（不看燈號）：平均年化 %.2f%%、最大回撤 %.2f%%。" % (avg(pl, "cagr_pct"), avg(pl, "mdd_pct")),
              "- 加上燈號調整總持股：平均年化 %.2f%%、最大回撤 %.2f%%。回撤再小約 %.1f 個百分點，但年化少約 %.1f 個百分點，%s。" % (
                  avg(ov, "cagr_pct"), avg(ov, "mdd_pct"), avg(ov, "mdd_pct") - avg(pl, "mdd_pct"), avg(pl, "cagr_pct") - avg(ov, "cagr_pct"),
                  "有組合達標" if any(x["meets_goal"]["full"] for x in ov) else "所以沒有一組同時達標")]
    L += ["", "![淨值](img/RESEARCH_v12.png)", "", "## 全部組合（%s 起）" % o["period"][0], "",
          "| 組合 | 年化 | 最大回撤 | 夏普 | 年週轉 | 達標 |", "|---|---|---|---|---|---|"]
    for n, x in R.items():
        s = x["stats"]["full"]
        L.append("| %s | %.2f%% | %.2f%% | %.2f | %s 倍 | %s |" % (n, s["cagr_pct"], s["mdd_pct"], s["sharpe"], x["avg_turnover"], "✅" if x["meets_goal"]["full"] else "—"))
    if "bond" in periods:
        L += ["", "## 只看 %s 起（00719B 上市後，不用定存替代）" % o["bond_start"], "",
              "| 組合 | 年化 | 最大回撤 | 夏普 | 達標 |", "|---|---|---|---|---|"]
        for n, x in R.items():
            s = x["stats"]["bond"]
            L.append("| %s | %.2f%% | %.2f%% | %.2f | %s |" % (n, s["cagr_pct"], s["mdd_pct"], s["sharpe"], "✅" if x["meets_goal"]["bond"] else "—"))
    years = sorted(R["0050 100%"]["stats"]["full"]["yearly"])
    pick = ["0050 100%", "0050 70%＋長期 30%", "長期 100%"] + [n for n in featured if n not in ("0050 100%", "0050 70%＋長期 30%", "長期 100%")]
    L += ["", "## 逐年報酬", "", "| 年 | " + " | ".join(pick) + " |", "|---" * (len(pick) + 1) + "|"]
    for y in years:
        L.append("| %s | %s |" % (y, " | ".join("%.1f%%" % R[n]["stats"]["full"]["yearly"].get(y, 0) for n in pick)))
    for k in RC["stress_tests"]:
        L += ["", "## 壓力測試：%s" % k, "",
              "最大跌幅＝期間內最低點相對之前最高點；回到前高＝從最低點算幾個交易日（— 表示還沒回到）。", "",
              "| 組合 | 期間報酬 | 最大跌幅 | 回到前高 |", "|---|---|---|---|"]
        for n, x in R.items():
            t = x["stress"][k]
            if t:
                L.append("| %s | %.2f%% | %.2f%% | %s |" % (n, t["period_return_pct"], t["drawdown_pct"],
                         "%d 天" % t["recovery_trading_days"] if t["recovery_trading_days"] is not None else "—"))
    bt = CFG["backtest"]
    L += ["", "## 成本設定（所有組合都已扣除）", "",
          "- 手續費 %.4f%% × %.0f 折，買賣都收" % (bt["commission_rate"] * 100, bt["commission_discount"] * 10),
          "- 證交稅：股票 %.1f%%、ETF %.1f%%（賣出時收）" % (bt["tax_stock"] * 100, bt["tax_etf"] * 100),
          "- 滑價 %.1f%%（買價加、賣價減）；訊號日收盤後下單，隔天開盤成交" % (bt["slippage"] * 100),
          "- 股利再投入（用還原價）；與目標比例差不到 2 個百分點不交易",
          "- 報告裡的年化、回撤、壓力測試數字都是扣完上述成本後的結果（引擎：tw-models/backtest.py，設定：tw-models/config.json backtest）"]
    L += ["", "## 參數敏感度", ""]
    for k in RC["regime_schemes"]:
        a = R.get(name(0.7, k, 2)); c = R.get(name(0.7, k, 1))
        if a and c:
            sa, sc = a["stats"]["full"], c["stats"]["full"]
            L.append("- 七三＋燈號 %s：連 2 次才調 年化 %.2f%%／回撤 %.2f%%；連 1 次就調 年化 %.2f%%／回撤 %.2f%%（週轉 %s 對 %s 倍）" % (
                k, sa["cagr_pct"], sa["mdd_pct"], sc["cagr_pct"], sc["mdd_pct"], a["avg_turnover"], c["avg_turnover"]))
    L.append("- 核心比例（不調燈號）：" + "；".join("0050 %d%% 年化 %.2f%%／回撤 %.2f%%" % (
        round(w * 100), R[name(w, None, 2)]["stats"]["full"]["cagr_pct"], R[name(w, None, 2)]["stats"]["full"]["mdd_pct"]) for w in RC["core_weights"]))
    if o["problems"]:
        L += ["", "## 資料問題", ""] + ["- " + p for p in o["problems"]]
    L += ["", "---", FOOTER, ""]
    open(os.path.join(ROOT, "docs", "RESEARCH_v1.2.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    main()
