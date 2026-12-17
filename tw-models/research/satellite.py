"""Satellite (long list, 30% of the 70/30 combo) breakdown research.

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule,
and does not read or write pending_orders. No new indicators: only the existing four long-list scores
(value, yield, quality, risk) are looked at, and the only variants are "drop one existing score" (4 variants).

Outputs:
  - continuous 2019 -> latest run of satellite (long 100%), 70/30 combo and 0050: metrics + yearly returns
  - every quarter's 8 picks (name, industry, scores, next-quarter return) vs 0050
  - industry distribution of picks
  - "winners" diagnostics: next-quarter top-10 movers inside the candidate pool vs the 8 picks, average score
    percentiles (which score kept the winners out); universe top-20 movers excluded by the pool rules
  - 2330 (largest 0050 weight) rank and scores each quarter
  - drop-one-score variants: in-sample / out-of-sample / full, satellite and combo

Usage: python3 tw-models/research/satellite.py
   -> docs/RESEARCH_satellite.md, tw-models/research/results_satellite.json
"""
import datetime, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
TW = os.path.dirname(HERE)
ROOT = os.path.dirname(TW)
sys.path.insert(0, HERE)
sys.path.insert(1, TW)
sys.path.insert(2, os.path.join(ROOT, "lib"))
import twdata as T
import backtest as B
import models as M

CFG = T.config()
RC = json.load(open(os.path.join(HERE, "config_satellite.json"), encoding="utf-8"))
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
FACTORS = ["價值", "收益", "品質", "風險"]
FNOTE = {"價值": "本益比、股價淨值比在自己 5 年中的位置（越便宜越高分）",
         "收益": "近 3 年平均殖利率＋股利沒有減少",
         "品質": "毛利率穩定＋近 12 個月營收年增為正",
         "風險": "近 1 年最大跌幅（跌越少越高分）"}
PROBLEMS = []


def signal_days():
    cal = T.calendar()
    reb = set(M.rebalance_days(CFG))
    return [a for a, b in zip(cal, cal[1:]) if b in reb]


def pick_top(factors, drop=None):
    score = {c: sum(v for k, v in f.items() if k != drop) for c, f in factors.items()}
    ranked = sorted(factors, key=lambda c: -score[c])
    picks, per_ind = [], {}
    lc = CFG["long"]
    for c in ranked:
        ind = M.info(c).get("industry", "")
        if per_ind.get(ind, 0) >= lc["max_per_industry"]:
            continue
        picks.append(c)
        per_ind[ind] = per_ind.get(ind, 0) + 1
        if len(picks) >= lc["top_n"]:
            break
    return picks


_VAR = {}


def var_picks(d, drop):
    k = (d, drop)
    if k not in _VAR:
        _, _, _, factors, _ = M.long_rank(d, CFG)
        _VAR[k] = pick_top(factors, drop)
    return _VAR[k]


def strat_var(drop, w_etf):
    days = set(M.rebalance_days(CFG))
    cal = T.calendar()
    nxt = {a: b for a, b in zip(cal, cal[1:])}

    def strat(d, br):
        if nxt.get(d) not in days:
            return []
        picks = var_picks(d, drop)
        if not picks:
            return []
        tg = {"0050": w_etf} if w_etf > 0 else {}
        for c in picks:
            tg[c] = tg.get(c, 0) + (1 - w_etf) / len(picks)
        return B.target_orders(br, d, tg, "研究：拿掉%s" % drop)
    return strat


def summary(r):
    m = B.metrics(r)
    keys = ("start", "end", "total_return_pct", "cagr_pct", "max_drawdown_pct", "sharpe", "annual_turnover_x",
            "cost_share_pct", "final_nav", "yearly_return_pct")
    return {k: m.get(k) for k in keys}


def run(name, fn, s, e):
    t0 = time.time()
    r = fn(s, e)
    print("ran %-28s %s～%s %4.0fs" % (name, s, e, time.time() - t0), flush=True)
    return summary(r)


def close_on_or_before(code, d):
    try:
        s = T.prices(code)
    except Exception:
        return None
    if not s.dates:
        return None
    import bisect
    k = bisect.bisect_right(s.dates, d) - 1
    return s.close_adj[k] if k >= 0 else None


def fwd(code, d0, d1):
    a, b = close_on_or_before(code, d0), close_on_or_before(code, d1)
    return (b / a - 1) if a and b else None


def liquid(code, d):
    try:
        f = M.F.of(code)
        i = f.s.idx.get(d)
        if i is None:
            return False
        return (f.avg_lots(i, 60) or 0) > CFG["long"]["min_avg_volume_lots_60d"]
    except Exception:
        return False


def quarters(last):
    sd = signal_days()
    sd = [d for d in sd if "2019-01-01" <= d <= last]
    out = []
    for k, d in enumerate(sd):
        d1 = sd[k + 1] if k + 1 < len(sd) else last
        if d1 <= d:
            continue
        picks, ranked, score, factors, extra = M.long_rank(d, CFG)
        pr = {c: fwd(c, d, d1) for c in ranked}
        pick_rets = [pr[c] for c in picks if pr[c] is not None]
        etf = fwd("0050", d, d1)
        n = RC["winners_top_n"]
        ok = [c for c in ranked if pr[c] is not None]
        winners = sorted(ok, key=lambda c: -pr[c])[:n]
        # universe movers (same liquidity floor) excluded from the pool
        pool = set(ranked)
        uni = []
        for c in M.universe_codes():
            if not liquid(c, d):
                continue
            r = fwd(c, d, d1)
            if r is not None:
                uni.append((r, c))
        uni.sort(reverse=True)
        top_u = [c for _, c in uni[:20]]
        excluded = [c for c in top_u if c not in pool]
        rk = {c: i + 1 for i, c in enumerate(ranked)}
        tsmc = None
        if "2330" in factors:
            tsmc = {"rank": rk["2330"], "pool": len(ranked), "factors": {k: round(v, 2) for k, v in factors["2330"].items()},
                    "ret_pct": round(pr["2330"] * 100, 1) if pr.get("2330") is not None else None}
        out.append({
            "signal_date": d, "to": d1, "pool_size": len(ranked),
            "picks": [{"code": c, "name": M.info(c).get("name"), "industry": M.info(c).get("industry"),
                       "rank": rk[c], "factors": {k: round(v, 2) for k, v in factors[c].items()},
                       "ret_pct": round(pr[c] * 100, 1) if pr[c] is not None else None} for c in picks],
            "picks_avg_ret_pct": round(sum(pick_rets) / len(pick_rets) * 100, 1) if pick_rets else None,
            "etf_ret_pct": round(etf * 100, 1) if etf is not None else None,
            "winners": [{"code": c, "name": M.info(c).get("name"), "industry": M.info(c).get("industry"), "rank": rk[c],
                         "factors": {k: round(v, 2) for k, v in factors[c].items()}, "ret_pct": round(pr[c] * 100, 1)}
                        for c in winners],
            "winners_factor_avg": {f: round(sum(factors[c][f] for c in winners) / len(winners), 2) for f in FACTORS} if winners else {},
            "picks_factor_avg": {f: round(sum(factors[c][f] for c in picks) / len(picks), 2) for f in FACTORS} if picks else {},
            "universe_top20_excluded": len(excluded),
            "universe_top20_excluded_list": [{"code": c, "name": M.info(c).get("name"), "industry": M.info(c).get("industry")}
                                             for c in excluded],
            "tsmc_2330": tsmc,
        })
        print("quarter %s pool %d picks avg %s 0050 %s" % (d, len(ranked), out[-1]["picks_avg_ret_pct"], out[-1]["etf_ret_pct"]), flush=True)
    return out


def main():
    cal = T.calendar()
    last = cal[-1]
    per = {}
    for k, (s, e) in RC["periods"].items():
        per[k] = (s, e or last)
    dl = T.delisted()
    res = {}
    for k, (s, e) in per.items():
        res[k] = {
            "0050": run("0050 " + k, lambda a, b: B.benchmark_0050(a, b), s, e),
            "satellite": run("satellite " + k, lambda a, b: B.run(M.long_strategy(CFG), a, b, delisted=dl), s, e),
            "combo": run("combo " + k, lambda a, b: B.run(M.combo_strategy(CFG, 0.7), a, b, delisted=dl), s, e),
        }
        for vk, fac in RC["drop_one_variants"].items():
            res[k]["sat_" + vk] = run("sat " + vk + " " + k, lambda a, b, fac=fac: B.run(strat_var(fac, 0.0), a, b, delisted=dl), s, e)
            res[k]["combo_" + vk] = run("combo " + vk + " " + k, lambda a, b, fac=fac: B.run(strat_var(fac, 0.7), a, b, delisted=dl), s, e)
    # cross-check vs existing reports (same rules, same periods)
    cross = []
    try:
        cb = json.load(open(os.path.join(TW, "reports", "combo_backtest.json"), encoding="utf-8"))
        lb = json.load(open(os.path.join(TW, "reports", "long_backtest.json"), encoding="utf-8"))
        ref_c = cb["periods"]["in_sample"]["results"]
        ref_l = lb["periods"]["in_sample"]["results"]["long"]
        key_c = [k for k in ref_c if "70" in k][0]
        for lab, ref, mine in (("七三組合", ref_c[key_c], res["in_sample"]["combo"]), ("衛星（長期 100%）", ref_l, res["in_sample"]["satellite"])):
            for m in ("total_return_pct", "cagr_pct", "max_drawdown_pct"):
                cross.append({"what": lab, "metric": m, "report": ref.get(m), "this": mine.get(m), "ok": ref.get(m) == mine.get(m)})
    except Exception as ex:
        PROBLEMS.append("交叉核對讀不到既有回測報告（%s）" % type(ex).__name__)
    if cross and not all(x["ok"] for x in cross):
        PROBLEMS.append("交叉核對：樣本內數字和既有回測報告不同，請檢查")
    q = quarters(last)
    # directions
    directions = []
    for vk, fac in RC["drop_one_variants"].items():
        ok = True
        for k in ("in_sample", "out_of_sample"):
            base, v = res[k]["combo"], res[k]["combo_" + vk]
            if not (v["cagr_pct"] > base["cagr_pct"] and v["max_drawdown_pct"] >= base["max_drawdown_pct"] - 2):
                ok = False
        directions.append({"variant": vk, "factor": fac, "worth_more_research": ok})
    out = {
        "generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "problems": PROBLEMS,
        "sources": ["tw-models/data（FinMind 公開資料：股價、本益比、股利、月營收、季報）", "tw-models/research/config_satellite.json"],
        "periods": per, "results": res, "cross_check": cross, "quarters": q, "directions": directions,
        "combinations_tested": len(RC["drop_one_variants"]) + 1,
    }
    with open(os.path.join(HERE, "results_satellite.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    report(out)


def p(x):
    return "—" if x is None else "%.2f%%" % x


def report(o):
    R = o["results"]
    full = R["full"]
    L = ["# 衛星（長期名單 30%）拆解研究", "",
         "> **只做研究，不改正式規則。** config.json、latest/、模擬資金、排程、待成交委託都沒有動；沒有新增指標，只看現有四個分數，變化版只有「拿掉其中一個分數」4 種。" + FOOTER, ""]
    sat, etf, cb = full["satellite"], full["0050"], full["combo"]
    lag = [y for y in etf["yearly_return_pct"] if sat["yearly_return_pct"].get(y, 0) < etf["yearly_return_pct"][y]]
    L += ["## 1. 一句話結論", "",
          "**衛星（長期名單）%s～%s 年化 %s、0050 %s；%d 年中有 %d 年落後 0050（%s）。**" % (
              sat["start"], sat["end"], p(sat["cagr_pct"]), p(etf["cagr_pct"]), len(etf["yearly_return_pct"]), len(lag), "、".join(lag)), ""]
    # yearly
    L += ["## 2. 連續回測（%s～%s，一次跑完、中間不重設）" % (sat["start"], sat["end"]), "",
          "| 組合 | 總報酬 | 年化 | 最大回撤 | 夏普 | 年週轉 |", "|---|---|---|---|---|---|"]
    for lab, r in (("0050", etf), ("七三組合（現行）", cb), ("衛星：長期名單 100%", sat)):
        L.append("| %s | %s | %s | %s | %s | %s 倍 |" % (lab, p(r["total_return_pct"]), p(r["cagr_pct"]), p(r["max_drawdown_pct"]), r["sharpe"], r["annual_turnover_x"]))
    L += ["", "**逐年報酬**", "", "| 年 | 0050 | 七三組合 | 衛星 | 衛星−0050 |", "|---|---|---|---|---|"]
    for y in sorted(etf["yearly_return_pct"]):
        a, b, c = etf["yearly_return_pct"][y], cb["yearly_return_pct"].get(y), sat["yearly_return_pct"].get(y)
        L.append("| %s | %s | %s | %s | %+.1f |" % (y, p(a), p(b), p(c), (c - a) if c is not None else 0))
    L += ["", "七三組合與衛星從第一個換股日（約 1 月中）開始投入；0050 第一天買進。", ""]
    # factors
    L += ["## 3. 現有四個分數", ""] + ["- **%s**：%s" % (k, v) for k, v in FNOTE.items()] + [
        "- 進入候選池的門檻：上市滿 5 年、近 5 年每年都配現金股利、60 日均量 > 500 張。", ""]
    # winners diagnostic
    qs = o["quarters"]
    lagset = set(lag)
    def avg(rows, key, f):
        xs = [r[key][f] for r in rows if r[key]]
        return sum(xs) / len(xs) if xs else None
    L += ["## 4. 漲最多的股票為什麼沒被選到", "",
          "每一季在候選池裡找出「下一季實際漲最多的 %d 檔」（贏家），和選中的 8 檔比較四個分數的平均百分位（0＝最差、1＝最好）。差距越大，代表那個分數越會把贏家排掉。" % RC["winners_top_n"], "",
          "| 期間 | 分數 | 選中 8 檔 | 贏家 | 差距 |", "|---|---|---|---|---|"]
    for lab, rows in (("落後 0050 的年份", [r for r in qs if r["signal_date"][:4] in lagset]),
                      ("其他年份", [r for r in qs if r["signal_date"][:4] not in lagset]), ("全部", qs)):
        for f in FACTORS:
            a, b = avg(rows, "picks_factor_avg", f), avg(rows, "winners_factor_avg", f)
            if a is not None and b is not None:
                L.append("| %s | %s | %.2f | %.2f | %+.2f |" % (lab, f, a, b, b - a))
    ex = sum(r["universe_top20_excluded"] for r in qs)
    L += ["", "**被候選池門檻擋掉的強勢股**：每季全部上市股票（同樣的成交量門檻）漲幅前 20 名，平均有 %.1f 檔不在候選池（被「上市滿 5 年」或「連續 5 年配現金股利」擋掉），共 %d 檔次。" % (ex / len(qs) if qs else 0, ex), ""]
    cnt = {}
    for r in qs:
        for x in r["universe_top20_excluded_list"]:
            k = "%s %s" % (x["code"], x["name"] or "")
            cnt[k] = cnt.get(k, 0) + 1
    if cnt:
        L.append("最常被擋掉的：" + "、".join("%s（%d 次）" % (k, v) for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:10]))
        L.append("")
    # 2330
    L += ["## 5. 台積電（2330，0050 最大持股）每季排名", "", "| 訊號日 | 名次／候選數 | 價值 | 收益 | 品質 | 風險 | 下一季漲跌 |", "|---|---|---|---|---|---|---|"]
    for r in qs:
        t = r["tsmc_2330"]
        if t:
            f = t["factors"]
            L.append("| %s | %d／%d | %.2f | %.2f | %.2f | %.2f | %s |" % (r["signal_date"], t["rank"], t["pool"], f["價值"], f["收益"], f["品質"], f["風險"], p(t["ret_pct"])))
        else:
            L.append("| %s | 不在候選池 | | | | | |" % r["signal_date"])
    L.append("")
    # industry
    ind = {}
    for r in qs:
        for x in r["picks"]:
            ind[x["industry"] or "未知"] = ind.get(x["industry"] or "未知", 0) + 1
    tot = sum(ind.values()) or 1
    L += ["## 6. 選中股票的產業分布（全部季度合計）", "", "| 產業 | 檔次 | 占比 |", "|---|---|---|"]
    for k, v in sorted(ind.items(), key=lambda kv: -kv[1]):
        L.append("| %s | %d | %.0f%% |" % (k, v, v / tot * 100))
    L.append("")
    # drop-one
    L += ["## 7. 拿掉其中一個分數會怎樣（不加新指標）", "",
          "判定（跑之前寫好）：七三組合在樣本內與樣本外的年化都比現行高，且兩期最大回撤都沒有比現行差超過 2 個百分點，才列為「值得再研究的方向」。這次只是找方向，不採用、不改正式規則。", "",
          "| 版本 | 樣本內 衛星 年化／回撤 | 樣本外 衛星 年化／回撤 | 樣本內 七三 年化／回撤 | 樣本外 七三 年化／回撤 | 值得再研究 |", "|---|---|---|---|---|---|"]
    IS, OS = R["in_sample"], R["out_of_sample"]
    def cell(r):
        return "%s／%s" % (p(r["cagr_pct"]), p(r["max_drawdown_pct"]))
    L.append("| 0050 | %s | %s | %s | %s | |" % (cell(IS["0050"]), cell(OS["0050"]), cell(IS["0050"]), cell(OS["0050"])))
    L.append("| 現行（四個分數） | %s | %s | %s | %s | |" % (cell(IS["satellite"]), cell(OS["satellite"]), cell(IS["combo"]), cell(OS["combo"])))
    dirs = {d["variant"]: d for d in o["directions"]}
    for vk, fac in RC["drop_one_variants"].items():
        L.append("| 拿掉「%s」 | %s | %s | %s | %s | %s |" % (fac, cell(IS["sat_" + vk]), cell(OS["sat_" + vk]), cell(IS["combo_" + vk]), cell(OS["combo_" + vk]),
                                                         "✅" if dirs[vk]["worth_more_research"] else "—"))
    L += ["", "樣本內 %s～%s；樣本外 %s～%s；各自從 100 萬元開始。" % (IS["satellite"]["start"], IS["satellite"]["end"], OS["satellite"]["start"], OS["satellite"]["end"]), ""]
    # quarters
    L += ["## 8. 每季選了哪些股票", "", "| 訊號日 | 選中 8 檔（下一季漲跌） | 8 檔平均 | 0050 |", "|---|---|---|---|"]
    for r in qs:
        L.append("| %s | %s | %s | %s |" % (r["signal_date"], "、".join("%s%s(%s)" % (x["code"], x["name"] or "", "—" if x["ret_pct"] is None else "%+.0f%%" % x["ret_pct"]) for x in r["picks"]),
                                          p(r["picks_avg_ret_pct"]), p(r["etf_ret_pct"])))
    L += ["", "季報酬用還原收盤價、訊號日收盤到下一個訊號日收盤估算（不含成本），只用來比較，和回測淨值會有小差異。", ""]
    # cross check / problems
    L += ["## 9. 交叉核對與問題", ""]
    if o["cross_check"]:
        L += ["| 項目 | 指標 | 既有報告 | 本研究 | 一致 |", "|---|---|---|---|---|"]
        for x in o["cross_check"]:
            L.append("| %s | %s | %s | %s | %s |" % (x["what"], x["metric"], x["report"], x["this"], "✅" if x["ok"] else "❌"))
    L += ["", "問題：" + ("無" if not o["problems"] else "；".join(o["problems"])), "", "---", FOOTER, ""]
    with open(os.path.join(ROOT, "docs", "RESEARCH_satellite.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


if __name__ == "__main__":
    main()
