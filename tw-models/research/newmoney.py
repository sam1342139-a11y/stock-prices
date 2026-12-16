"""New-money staging research (optimisation item 4): does the regime light tell us when to stage new money?

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule.
Rules are fixed in tw-models/research/config_newmoney.json before running.

  portfolios: 70/30 core-satellite, 0050 100%                                                   x2
  policies:   always lump sum / always 3 months / always 6 months / by regime (green 1, yellow 3, red 6)  x4
  scenario 1: 1,000,000 invested on day one + 100,000 new money each month (engine contributions)
  scenario 2: a separate 1,000,000 arriving on the first trading day of each month, value after 12 months
  Waiting cash earns the CBC five-bank 1-year deposit rate. Costs and fills are the v1.0 engine's.

Usage: FINMIND_TOKEN=... python3 tw-models/research/newmoney.py
   -> docs/RESEARCH_newmoney.md, tw-models/research/results_newmoney.json
"""
import bisect, datetime, json, os, statistics, sys
HERE = os.path.dirname(os.path.abspath(__file__))
TW = os.path.dirname(HERE)
ROOT = os.path.dirname(TW)
sys.path.insert(0, HERE)
sys.path.insert(1, TW)
sys.path.insert(2, os.path.join(ROOT, "lib"))
import twdata as T
import backtest as B
import models as M
import v12 as W   # deposit_rates(), color()

RC = json.load(open(os.path.join(HERE, "config_newmoney.json"), encoding="utf-8"))
CFG = T.config()
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
COLOR_ZH = {"green": "綠", "yellow": "黃", "red": "紅"}


class Ctx:
    def __init__(self, problems):
        self.cal = T.calendar(RC["start"], T.calendar()[-1])
        self.nxt = {a: b for a, b in zip(self.cal, self.cal[1:])}
        self.firsts = [d for i, d in enumerate(self.cal) if i == 0 or self.cal[i - 1][:7] != d[:7]]
        self.rdays = set(M.rebalance_days(CFG))
        self.rates = W.deposit_rates(problems)
        reg = M.regime_map()
        self.reg_days = sorted(reg)
        self.reg = reg
        self.dl = T.delisted()
        self.missing_color = set()

    def color(self, d):
        i = bisect.bisect_right(self.reg_days, d) - 1
        if i < 0:
            self.missing_color.add(d)
            return "green"
        return W.color(self.reg[self.reg_days[i]]["total"])

    def releases(self, d, n):
        after = [x for x in self.firsts if x > d]
        return [d] + after[:n - 1]


def strategy(ctx, w_core, months, arrivals, log):
    """arrivals {date: amount}: new money known at that day's close (already in cash). Staged money waits in cash
    (reserve) and is bought in equal parts on the release days; the invested part follows w_core / long list."""
    st = {"picks": None, "reserve": 0.0, "rel": {}, "started": False, "rate": 0.0}

    def weights():
        tg = {"0050": w_core} if w_core > 0 else {}
        picks = st["picks"] or []
        for c in picks:
            tg[c] = tg.get(c, 0) + (1 - w_core) / len(picks)
        return tg

    def strat(d, br):
        r = ctx.rates.get(d[:7])
        if r is not None:
            st["rate"] = r
        if br.cash > 0 and st["rate"]:
            f = 1 + st["rate"] / 100 / 252
            br.cash *= f
            st["reserve"] *= f
        deploy = 0.0
        if d in arrivals:
            amt = arrivals[d]
            c = ctx.color(d)
            n = months[c]
            log.append((d, c, n))
            st["reserve"] += amt
            for x in ctx.releases(d, n):
                st["rel"][x] = st["rel"].get(x, 0.0) + amt / n
        if d in st["rel"]:
            rel = st["rel"].pop(d)
            st["reserve"] -= rel
            deploy += rel
        st["reserve"] = max(0.0, min(st["reserve"], br.cash))
        log_reserve.append(st["reserve"])
        if w_core < 1 and (st["picks"] is None or ctx.nxt.get(d) in ctx.rdays):
            st["picks"] = M.long_rank(d, CFG)[0]
        orders = []
        if not st["started"]:
            st["started"] = True
            deploy = br.cash - st["reserve"]
        elif ctx.nxt.get(d) in ctx.rdays:
            nav = br.nav(d)
            frac = max(0.0, (nav - st["reserve"] - deploy) / nav) if nav else 0.0
            orders = B.target_orders(br, d, {c: w * frac for c, w in weights().items()}, "季度再平衡")
        if deploy > 1:
            orders += [B.Buy(c, deploy * w, "新資金投入") for c, w in weights().items()]
        return orders
    log_reserve = []
    strat.reserve_log = log_reserve
    return strat


def xirr(flows):
    """flows [(date, amount)], negative = money in. Annual rate by bisection."""
    t0 = datetime.date.fromisoformat(flows[0][0])
    pts = [((datetime.date.fromisoformat(d) - t0).days / 365.0, a) for d, a in flows]
    f = lambda r: sum(a / (1 + r) ** t for t, a in pts)
    lo, hi = -0.9, 5.0
    if f(lo) * f(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return round(mid * 100, 2)


def scenario_monthly(ctx, problems):
    sc = RC["scenario_monthly"]
    start, end = ctx.cal[0], ctx.cal[-1]
    contrib = {d: float(sc["monthly"]) for d in ctx.firsts if d != start}
    bt = dict(CFG["backtest"], initial_capital=sc["initial"])
    out = {}
    for pn, w in RC["portfolios"].items():
        for pk, p in RC["policies"].items():
            log = []
            s = strategy(ctx, w, p["months"], contrib, log)
            r = B.run(s, start, end, bt=bt, delisted=ctx.dl, contributions=contrib)
            final = r["curve"][-1][1]
            navs = [v for _, v in r["curve"]]
            res = s.reserve_log
            flows = [(start, -float(sc["initial"]))] + [(d, -a) for d, a in r["flows"]] + [(end, final)]
            out["%s・%s" % (pn, p["label"])] = {
                "portfolio": pn, "policy": pk, "final_value": round(final), "contributed": round(sc["initial"] + sum(a for _, a in r["flows"])),
                "xirr_pct": xirr(flows), "avg_waiting_cash_pct": round(sum(a / b for a, b in zip(res, navs) if b) / len(res) * 100, 2) if res else None,
                "costs": round(r["fees"] + r["slippage"]),
                "arrivals_by_color": {c: sum(1 for _, x, _ in log if x == c) for c in COLOR_ZH}}
            print("monthly", pn, pk, round(final), flush=True)
    return out


def add_months(d, m):
    y, mo = int(d[:4]), int(d[5:7]) + m
    y += (mo - 1) // 12
    mo = (mo - 1) % 12 + 1
    return "%04d-%02d-%s" % (y, mo, d[8:10])


def scenario_lump(ctx, problems):
    sc = RC["scenario_lump"]
    amt = float(sc["amount"])
    bt = dict(CFG["backtest"], initial_capital=amt)
    rows = []
    for d in ctx.firsts:
        target = add_months(d, sc["horizon_months"])
        i = bisect.bisect_left(ctx.cal, target)
        if i >= len(ctx.cal):
            break
        e = ctx.cal[i]
        row = {"start": d, "end": e, "color": ctx.color(d), "ret": {}}
        for pn, w in RC["portfolios"].items():
            for pk, p in RC["policies"].items():
                s = strategy(ctx, w, p["months"], {d: amt}, [])
                r = B.run(s, d, e, bt=bt, delisted=ctx.dl)
                row["ret"]["%s|%s" % (pn, pk)] = round((r["curve"][-1][1] / amt - 1) * 100, 2)
        rows.append(row)
        print("lump", d, flush=True)
    summary = {}
    for pn in RC["portfolios"]:
        for pk in RC["policies"]:
            k = "%s|%s" % (pn, pk)
            xs = [r["ret"][k] for r in rows]
            diff = [r["ret"][k] - r["ret"]["%s|lump" % pn] for r in rows]
            by = {}
            for c in COLOR_ZH:
                sub = [r["ret"][k] for r in rows if r["color"] == c]
                by[c] = {"n": len(sub), "avg_pct": round(sum(sub) / len(sub), 2) if sub else None}
            summary[k] = {"portfolio": pn, "policy": pk, "n": len(xs), "avg_pct": round(sum(xs) / len(xs), 2),
                          "median_pct": round(statistics.median(xs), 2), "worst_pct": min(xs), "best_pct": max(xs),
                          "loss_count": sum(1 for x in xs if x < 0),
                          "beats_lump_pct": round(sum(1 for x in diff if x > 0) / len(diff) * 100, 1) if pk != "lump" else None,
                          "avg_vs_lump_pp": round(sum(diff) / len(diff), 2), "by_color": by}
    return {"rows": rows, "summary": summary}


def main():
    problems = []
    ctx = Ctx(problems)
    m = scenario_monthly(ctx, problems)
    l = scenario_lump(ctx, problems)
    if ctx.missing_color:
        problems.append("有 %d 天找不到水位燈號（%s 等），當作綠燈（一次投入）" % (len(ctx.missing_color), "、".join(sorted(ctx.missing_color)[:3])))
    out = {"generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "problems": problems,
           "sources": [{"name": "FinMind（tw-models 快取的歷史資料）", "url": "https://api.finmindtrade.com/api/v4/data"},
                       {"name": "中央銀行 五大銀行一年期定存固定利率", "url": "https://www.cbc.gov.tw/public/data/OpenData/A13Rate.csv"}],
           "period": [ctx.cal[0], ctx.cal[-1]], "combinations_tested": len(RC["portfolios"]) * len(RC["policies"]),
           "scenario_monthly": m, "scenario_lump": l}
    json.dump(out, open(os.path.join(HERE, "results_newmoney.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    report(out)
    print("done")


# ------------------------------------------------------------------ report (phone friendly)
def report(o):
    P = RC["policies"]
    M1, S = o["scenario_monthly"], o["scenario_lump"]["summary"]
    rows = o["scenario_lump"]["rows"]
    sm, sl = RC["scenario_monthly"], RC["scenario_lump"]
    L = ["# 新資金分批投入研究（看燈號決定一次投入還是分批）", "",
         "> **只做研究，不改正式規則。** config.json、每日名單、模擬資金、排程都沒有動。" + FOOTER, "",
         "## 先講清楚",
         "- **比較 4 種投入方式**：一律一次投入、一律分 3 個月、一律分 6 個月、看燈號（綠燈一次、黃燈分 3 個月、紅燈分 6 個月）。",
         "- 投資組合：七三組合（0050 70%%＋長期 30%%）和 0050 100%%，共 %d 組；規則在跑之前寫進 `tw-models/research/config_newmoney.json`，跑完沒改。" % o["combinations_tested"],
         "- 燈號用新資金進來那天收盤時的台股水位燈號，隔天開盤才買，不偷看未來。分批＝平均切幾份，之後每月第一個交易日投一份；還沒投入的錢放現金，按央行一年期定存利率計息。",
         "- 期間：%s ～ %s。成本同 v1.0 回測（手續費、證交稅、滑價、隔天開盤成交，股利再投入）。" % tuple(o["period"]), ""]
    # conclusion
    L += ["## 結論", ""]
    for pn in RC["portfolios"]:
        lump = S["%s|lump" % pn]
        rg = S["%s|regime" % pn]
        L.append("- **%s**：一筆新資金 12 個月後平均報酬，一次投入 %.2f%%、看燈號 %.2f%%（差 %+.2f 個百分點；看燈號贏一次投入的比例 %.0f%%）。" % (
            pn, lump["avg_pct"], rg["avg_pct"], rg["avg_vs_lump_pp"], rg["beats_lump_pct"]))
        for c in ("red", "yellow"):
            a, b = lump["by_color"][c], rg["by_color"][c]
            if a["n"]:
                L.append("  - 進場時是%s燈的 %d 次：一次投入平均 %.2f%%、看燈號 %.2f%%" % (COLOR_ZH[c], a["n"], a["avg_pct"], b["avg_pct"]))
    L += ["", "## 情境一：每月定期投入", "",
          "第一天 %s 萬一次投入（各方式相同），之後每月第一個交易日再投入 %s 萬。XIRR＝考慮每筆錢投入時間的年化報酬。" % (sm["initial"] // 10000, sm["monthly"] // 10000), "",
          "| 組合 | 最後金額 | 投入本金 | XIRR | 平均等待現金 | 交易成本 |", "|---|---|---|---|---|---|"]
    for n, x in M1.items():
        L.append("| %s | %s 萬 | %s 萬 | %s | %.1f%% | %s 萬 |" % (
            n, "{:,.1f}".format(x["final_value"] / 1e4), "{:,.0f}".format(x["contributed"] / 1e4),
            "%.2f%%" % x["xirr_pct"] if x["xirr_pct"] is not None else "—", x["avg_waiting_cash_pct"] or 0, "{:,.1f}".format(x["costs"] / 1e4)))
    ac = next(iter(M1.values()))["arrivals_by_color"]
    L += ["", "（每月新資金進來時的燈號：綠 %d 次、黃 %d 次、紅 %d 次）" % (ac["green"], ac["yellow"], ac["red"])]
    L += ["", "## 情境二：一筆新資金（每個月各試一次，看 12 個月後）", "",
          "2019 年起每個月第一個交易日各假設有 %s 萬進來，各自獨立計算 %d 個月後的報酬，共 %d 次。" % (sl["amount"] // 10000, sl["horizon_months"], len(rows)), "",
          "| 組合 | 平均 | 中位數 | 最差 | 最好 | 虧損次數 | 贏一次投入 |", "|---|---|---|---|---|---|---|"]
    for k, x in S.items():
        L.append("| %s・%s | %.2f%% | %.2f%% | %.2f%% | %.2f%% | %d | %s |" % (
            x["portfolio"], P[x["policy"]]["label"], x["avg_pct"], x["median_pct"], x["worst_pct"], x["best_pct"], x["loss_count"],
            "%.0f%%" % x["beats_lump_pct"] if x["beats_lump_pct"] is not None else "—"))
    L += ["", "### 依進場時的燈號分組（12 個月後平均報酬）", "",
          "| 組合 | 綠燈 | 黃燈 | 紅燈 |", "|---|---|---|---|"]
    for k, x in S.items():
        L.append("| %s・%s | %s |" % (x["portfolio"], P[x["policy"]]["label"], " | ".join(
            ("%.2f%%（%d 次）" % (x["by_color"][c]["avg_pct"], x["by_color"][c]["n"])) if x["by_color"][c]["n"] else "—" for c in COLOR_ZH)))
    L += ["", "## 限制", "",
          "- 期間只有約 8 年，紅燈月份不多，分組結果的次數少，參考價值有限。",
          "- 情境二各次的 12 個月期間互相重疊，不是獨立樣本。",
          "- 新資金買進照目標比例直接買（不受「差不到 2 個百分點不交易」限制）；季度再平衡仍用原本規則。"]
    if o["problems"]:
        L += ["", "## 資料問題", ""] + ["- " + p for p in o["problems"]]
    L += ["", "---", FOOTER, ""]
    open(os.path.join(ROOT, "docs", "RESEARCH_newmoney.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    main()
