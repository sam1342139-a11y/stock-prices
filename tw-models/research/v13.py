"""Taiwan model v1.3 research: beat 0050 over the long run with a clearly smaller drawdown.

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule.
Rules, parameters, the selection method and the pass mark are fixed in tw-models/research/config_v13.json.

  Design 1  0050 70% + satellite "quality + momentum" (no value / yield)        4 parameter sets
  Design 2  trend protection (0050 vs its 200-day / 10-month average)          4 on the current 70/30 + 1 on design 1
  Design 3  volatility targeting on 0050                                        4
  Appendix  design 3 with a 120% cap through 00631L                             1
                                                                         total 14
  Each design picks one set on the in-sample period (2019-2023); only that set is run once out of sample (2024-).

Usage: FINMIND_TOKEN=... python3 tw-models/research/v13.py
   -> docs/RESEARCH_v1.3.md, docs/img/RESEARCH_v13.png, tw-models/research/results_v13.json
"""
import bisect, csv, datetime, json, math, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
TW = os.path.dirname(HERE)
ROOT = os.path.dirname(TW)
sys.path.insert(0, HERE)
sys.path.insert(1, TW)
sys.path.insert(2, os.path.join(ROOT, "lib"))
import twdata as T
import backtest as B
import models as M
import v11 as V   # daily_returns, chart
import v12 as W   # stress()

RC = json.load(open(os.path.join(HERE, "config_v13.json"), encoding="utf-8"))
CFG = T.config()
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
OPINC_DIR = os.path.join(HERE, "data_v13", "opinc")
OPINC_BUDGET_MIN = float(os.environ.get("OPINC_BUDGET_MIN", "200"))
OPINC_PACE_S = 12.0   # half the free FinMind quota (~300 requests/hour), leaving room for the daily schedules
LEV = RC["design3"]["leverage_appendix"]["etf"]
PROBLEMS = []

CAL = T.calendar()
NXT = {a: b for a, b in zip(CAL, CAL[1:])}
RDAYS = set(M.rebalance_days(CFG))
MONTH_END = {d for d in CAL if NXT.get(d, "9999")[:7] != d[:7]}


# ------------------------------------------------------------------ data
def fetch_etf(code):
    try:
        import fetch_history as H
        end = CAL[-1]
        hdr, rows = H.get_prices(code, end)
        H.write_gz(os.path.join(T.DATA, "prices", code + ".csv.gz"), hdr, rows)
        hdr, rows = H.get_dividends(code, end)
        H.write_gz(os.path.join(T.DATA, "dividends", code + ".csv.gz"), hdr, rows)
        T.prices.cache_clear()
        T.dividend_factors.cache_clear()
    except Exception as e:
        PROBLEMS.append("%s 歷史資料抓不到（%s），槓桿附錄不做" % (code, e))
        return False
    return bool(T.prices(code).dates)


def opinc_load(codes):
    """{code: [(available, operating_income)]} from the research cache; fetch the missing ones from FinMind
    (TaiwanStockFinancialStatements type OperatingIncome) within the time budget."""
    os.makedirs(OPINC_DIR, exist_ok=True)
    out, t0, fetched, failed = {}, time.time(), 0, 0
    try:
        import fetch_history as H
        H.PACE = max(getattr(H, "PACE", 0), OPINC_PACE_S)
    except Exception as e:
        H = None
        PROBLEMS.append("營業利益資料無法抓取（%s）" % e)
    for c in codes:
        p = os.path.join(OPINC_DIR, c + ".csv")
        if not os.path.exists(p):
            if H is None or (time.time() - t0) / 60 > OPINC_BUDGET_MIN:
                continue
            try:
                rows = H.fm("TaiwanStockFinancialStatements", data_id=c, start_date="2013-01-01", end_date=CAL[-1])
                q = []
                for r in rows:
                    if r.get("type") == "OperatingIncome":
                        add, md = H.QDEADLINE.get(r["date"][5:], (0, None))
                        if md:
                            q.append([r["date"], "%04d-%s" % (int(r["date"][:4]) + add, md), r["value"]])
                with open(p, "w", encoding="utf-8", newline="") as f:
                    w = csv.writer(f, lineterminator="\n")
                    w.writerow(["quarter_end", "available", "operating_income"])
                    w.writerows(sorted(q))
                fetched += 1
            except Exception as e:
                failed += 1
                if failed <= 3:
                    PROBLEMS.append("%s 營業利益抓取失敗：%s" % (c, e))
                continue
        with open(p, encoding="utf-8") as f:
            out[c] = [(r["quarter_end"], r["available"], float(r["operating_income"])) for r in csv.DictReader(f)
                      if r["operating_income"] not in ("", None)]
    print("operating income: %d cached/fetched (%d fetched now), %d missing" % (len(out), fetched, len(codes) - len(out)), flush=True)
    return out


# ------------------------------------------------------------------ design 1 picker
_QM = {}


def in_pool(c, d, lb=252):
    """Design 1 pool on day d: listed common stock, >= 3 years of prices, 60-day average volume > 500 lots."""
    p1 = RC["design1"]
    if T.is_etf(c):
        return None
    f = M.F.of(c)
    s = f.s
    i = s.idx.get(d)
    listed_before = "%04d%s" % (int(d[:4]) - p1["min_listed_years"], d[4:])
    if i is None or not s.dates or s.dates[0] > listed_before or i < lb:
        return None
    if (f.avg_lots(i, 60) or 0) <= p1["min_avg_volume_lots_60d"]:
        return None
    return f, i


def pool_ever(start):
    """Every code that is in the design 1 pool on at least one signal day since start (to limit FinMind requests)."""
    days = [d for d in CAL if d >= start and NXT.get(d) in RDAYS]
    return sorted({c for d in days for c in M.universe_codes() if in_pool(c, d, 126)})


def qm_rank(d, mom_months, opinc):
    key = (d, mom_months)
    if key in _QM:
        return _QM[key]
    p1 = RC["design1"]
    lb = 252 if mom_months == 12 else 126
    cand, mom, gmvol, revpos, oppos = [], {}, {}, {}, {}
    for c in M.universe_codes():
        x = in_pool(c, d, lb)
        if not x:
            continue
        f, i = x
        s = f.s
        a, b = s.close_adj[i - lb], s.close_adj[i - 21]
        if not a:
            continue
        cand.append(c)
        mom[c] = b / a - 1
        q = [r for r in M.fin_rows(c) if r["available"] <= d and r["revenue"] and r["gross_profit"]]
        if len(q) >= 4:
            gms = [float(r["gross_profit"]) / float(r["revenue"]) for r in q[-4:] if float(r["revenue"])]
            m = sum(gms) / len(gms) if gms else 0
            gmvol[c] = math.sqrt(sum((g - m) ** 2 for g in gms) / len(gms)) if gms else None
        else:
            gmvol[c] = None
        rf = M.rev_features(c, d)
        revpos[c] = 1.0 if rf is not None and rf[1] > 0 else 0.0
        oq = [v for qe, av, v in opinc.get(c, []) if av <= d]
        oppos[c] = 1.0 if len(oq) >= 4 and all(v > 0 for v in oq[-4:]) else 0.0
    p_mom = M.pct_rank(mom)
    p_gm = M.pct_rank({c: (-v if v is not None else None) for c, v in gmvol.items()})
    score = {c: p_mom[c] + (p_gm[c] + revpos[c] + oppos[c]) / 3 for c in cand}
    picks, per_ind = [], {}
    for c in sorted(cand, key=lambda c: -score[c]):
        ind = M.info(c).get("industry", "")
        if per_ind.get(ind, 0) >= p1["max_per_industry"]:
            continue
        picks.append(c)
        per_ind[ind] = per_ind.get(ind, 0) + 1
        if len(picks) >= p1["top_n"]:
            break
    _QM[key] = picks
    return picks


# ------------------------------------------------------------------ overlays (month-end exposure decisions)
def trend_overlay(ma, cut):
    f = M.F.of("0050")
    s = f.s

    def ev(d):
        i = s.at(d)
        if i is None:
            return 1.0
        px = s.close_adj[i]
        if ma == "200d":
            m = f.ma(i, 200)
        else:
            ends = [x for x in s.dates[:i + 1] if NXT.get(x, "9999")[:7] != x[:7]][-10:]
            m = sum(s.close_adj[s.idx[x]] for x in ends) / len(ends) if len(ends) == 10 else None
        return 1.0 if m is None or px >= m else cut
    return ev, None


def vol_overlay(window, thr_pp, target, cap=1.0, floor=0.3):
    s = T.prices("0050")

    def ev(d):
        i = s.at(d)
        if i is None or i < window + 1:
            return 1.0
        r = [s.close_adj[j] / s.close_adj[j - 1] - 1 for j in range(i - window + 1, i + 1)]
        m = sum(r) / len(r)
        vol = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252)
        return max(floor, min(cap, target / vol)) if vol else cap
    return ev, thr_pp / 100.0


# ------------------------------------------------------------------ strategy
def strategy(w_core, picker, overlay, start_rule, log):
    """w_core of the invested part in 0050 (rest in the satellite picks); invested part E from the overlay."""
    ev, thr = overlay if overlay else (None, None)
    st = {"picks": [], "E": 1.0, "started": False}

    def targets():
        E = st["E"]
        tg = {}
        e50 = w_core * E
        if E > 1:     # leverage appendix: 0050 + 00631L (2x) with total weight 1 and exposure E
            tg[LEV] = E - 1
            e50 = 1 - (E - 1)
        if e50 > 0:
            tg["0050"] = e50
        for c in st["picks"]:
            tg[c] = tg.get(c, 0) + (1 - w_core) * min(E, 1.0) / len(st["picks"])
        return tg

    def strat(d, br):
        need = False
        quarter = NXT.get(d) in RDAYS
        if not st["started"] and (start_rule == "day1" or quarter):
            st["started"] = need = True
            if ev:
                st["E"] = ev(d)
                log.append((d, st["E"]))
        if not st["started"]:
            return []
        if quarter:
            if w_core < 1:
                st["picks"] = picker(d) or []
            need = True
        if ev and d in MONTH_END:
            e = ev(d)
            if (thr is None and e != st["E"]) or (thr is not None and abs(e - st["E"]) >= thr - 1e-9):
                st["E"] = e
                log.append((d, e))
                need = True
        return B.target_orders(br, d, targets(), "v1.3 研究") if need else []
    return strat


def run(spec, period, cash):
    s, e = period
    log = []
    picker = None
    if spec.get("picker") == "long":
        picker = lambda d: M.long_rank(d, CFG)[0]
    elif spec.get("picker"):
        picker = spec["picker"]
    bt = dict(CFG["backtest"], cash_interest=cash)
    t0 = time.time()
    if spec.get("official"):
        r = B.run(M.combo_strategy(CFG, 0.7), s, e, bt=bt, delisted=T.delisted())
    elif spec.get("bench"):
        r = B.benchmark_0050(s, e, bt=bt)
    else:
        r = B.run(strategy(spec["w"], picker, spec.get("overlay"), spec["start"], log), s, e, bt=bt, delisted=T.delisted())
    r["log"] = log
    print("ran %-34s %s～%s cash %.1f%% %4.0fs" % (spec["name"], s, e, cash * 100, time.time() - t0), flush=True)
    return r


def summary(r):
    m = B.metrics(r)
    keys = ("total_return_pct", "cagr_pct", "max_drawdown_pct", "sharpe", "annual_turnover_x", "cost_share_pct", "costs_ntd", "final_nav", "yearly_return_pct")
    return {k: m.get(k) for k in keys}


def select(cands, bench_mdd):
    ok = [c for c in cands if c["is"]["max_drawdown_pct"] >= bench_mdd + RC["goal"]["mdd_better_pp"]]
    if ok:
        return max(ok, key=lambda c: c["is"]["cagr_pct"]), "回撤比 0050 小 5 個百分點以上的組合中，年化最高"
    return max(cands, key=lambda c: c["is"]["cagr_pct"] / abs(c["is"]["max_drawdown_pct"] or 1)), "沒有組合回撤比 0050 小 5 個百分點以上，改選年化 ÷ |回撤| 最高"


def trend_stats(log, years):
    s = T.prices("0050")
    downs = [(d, e) for k, (d, e) in enumerate(log) if k > 0 and e < log[k - 1][1]]
    ups = [(d, e) for k, (d, e) in enumerate(log) if k > 0 and e > log[k - 1][1]]
    false = 0
    for d, _ in downs:
        i = s.idx[d]
        px = s.close_adj[i]
        if any(s.close_adj[j] > px for j in range(i + 1, min(i + 22, len(s.dates)))):
            false += 1
    by_year = {}
    for d, _ in downs:
        by_year[d[:4]] = by_year.get(d[:4], 0) + 1
    return {"reductions": len(downs), "restores": len(ups), "round_trips": min(len(downs), len(ups)),
            "false_exits": false, "reductions_by_year": by_year}


# ------------------------------------------------------------------ main
def main():
    IS = tuple(RC["in_sample"])
    OOS = (RC["out_of_sample_start"], CAL[-1])
    pool = pool_ever(IS[0])
    print("design 1 pool since %s: %d codes" % (IS[0], len(pool)), flush=True)
    opinc = opinc_load(pool)
    cov = len(opinc) / max(1, len(pool))
    if cov < 0.95:
        PROBLEMS.append("營業利益資料只取得設計 1 股票池 %.0f%% 的公司（其餘該項給 0）" % (cov * 100))
    lev_ok = fetch_etf(LEV)
    out = {"generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "problems": PROBLEMS,
           "sources": [{"name": "FinMind（tw-models 快取的歷史資料；營業利益、00631L 研究時另抓）", "url": "https://api.finmindtrade.com/api/v4/data"},
                       {"name": "證交所 OpenAPI／每日收盤行情（每日累加）", "url": "https://openapi.twse.com.tw/"}],
           "in_sample": IS, "out_of_sample": OOS, "opinc_coverage_pct": round(cov * 100, 1), "designs": {}, "benchmarks": {}}

    # benchmarks
    bench_specs = [{"name": "0050 100%", "bench": True}, {"name": "現行七三組合", "official": True}]
    runs = {}
    for b in bench_specs:
        for cash in RC["cash_interest_variants"]:
            runs[(b["name"], "is", cash)] = run(b, IS, cash)
            runs[(b["name"], "oos", cash)] = run(b, OOS, cash)
        out["benchmarks"][b["name"]] = {"is": summary(runs[(b["name"], "is", 0.0)]), "oos": summary(runs[(b["name"], "oos", 0.0)]),
                                        "is_cash15": summary(runs[(b["name"], "is", 0.015)]), "oos_cash15": summary(runs[(b["name"], "oos", 0.015)])}
    b_is = out["benchmarks"]["0050 100%"]["is"]
    # cross-check vs docs/BACKTEST_combo.md (reports/combo_backtest.json)
    try:
        cb = json.load(open(os.path.join(TW, "reports", "combo_backtest.json"), encoding="utf-8"))["periods"]
        chk = {}
        for p, period in (("in_sample", IS), ("out_of_sample", None)):
            ref = cb[p]["results"]["0050 70%＋長期 30%"]
            per = period or (cb[p]["from"], ref["end"])
            mine = B.metrics(B.run(M.combo_strategy(CFG, 0.7), per[0], per[1], delisted=T.delisted()))
            chk[p] = {k: [ref.get(k), mine.get(k)] for k in ("total_return_pct", "cagr_pct", "max_drawdown_pct", "sharpe", "annual_turnover_x")}
            chk[p]["period"] = [per[0], ref["end"]]
        out["cross_check"] = chk
    except Exception as e:
        PROBLEMS.append("與 BACKTEST_combo 交叉核對失敗：%s" % e)

    # design 1
    d1 = []
    for p in RC["design1"]["params"]:
        pk = (lambda mm: (lambda d: qm_rank(d, mm, opinc)))(p["momentum_months"])
        spec = {"name": p["key"], "w": 1 - p["satellite"], "picker": pk, "start": "quarter"}
        d1.append({"key": p["key"], "param": p, "spec": spec, "is": summary(run(spec, IS, 0.0))})
    sel1, why1 = select(d1, b_is["max_drawdown_pct"])
    # design 2 (on the current 70/30), then the chosen rule on design 1's choice
    d2 = []
    for p in RC["design2"]["params"]:
        spec = {"name": p["key"], "w": 0.7, "picker": "long", "start": "quarter", "overlay": trend_overlay(p["ma"], p["cut"])}
        r = run(spec, IS, 0.0)
        d2.append({"key": p["key"], "param": p, "spec": spec, "is": summary(r), "is_trend": trend_stats(r["log"], 5)})
    sel2, why2 = select(d2, b_is["max_drawdown_pct"])
    p2 = sel2["param"]
    spec21 = {"name": "d2_on_d1_" + p2["key"], "w": sel1["spec"]["w"], "picker": sel1["spec"]["picker"], "start": "quarter",
              "overlay": trend_overlay(p2["ma"], p2["cut"])}
    r21 = run(spec21, IS, 0.0)
    d21 = {"key": spec21["name"], "param": dict(p2, base=sel1["key"]), "spec": spec21, "is": summary(r21), "is_trend": trend_stats(r21["log"], 5)}
    # design 3
    s50 = T.prices("0050")
    xs = [s50.close_adj[i] / s50.close_adj[i - 1] - 1 for i in range(1, len(s50.dates)) if IS[0] <= s50.dates[i] <= IS[1]]
    mu = sum(xs) / len(xs)
    target = math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) * math.sqrt(252)
    out["design3_target_vol_pct"] = round(target * 100, 2)
    d3 = []
    for p in RC["design3"]["params"]:
        spec = {"name": p["key"], "w": 1.0, "start": "day1", "overlay": vol_overlay(p["window"], p["threshold_pp"], target)}
        d3.append({"key": p["key"], "param": p, "spec": spec, "is": summary(run(spec, IS, 0.0))})
    sel3, why3 = select(d3, b_is["max_drawdown_pct"])

    # out of sample: each chosen set run once (both cash variants for designs holding cash)
    chosen = [("design1", sel1, why1, [0.0]), ("design2", sel2, why2, RC["cash_interest_variants"]),
              ("design2_on_design1", d21, why2 + "（參數同設計 2 選中的那組，套在設計 1 選中的版本）", RC["cash_interest_variants"]),
              ("design3", sel3, why3, RC["cash_interest_variants"])]
    curves = {}
    for key, sel, why, cashes in chosen:
        res = {}
        for cash in cashes:
            ri = run(sel["spec"], IS, cash) if cash else None
            ro = run(sel["spec"], OOS, cash)
            res[cash] = (ri, ro)
        ro0 = res[0.0][1]
        o = {"chosen": sel["key"], "why": why, "param": sel["param"], "is": sel["is"], "oos": summary(ro0),
             "candidates": {c["key"]: c["is"] for c in {"design1": d1, "design2": d2, "design3": d3}.get(key, [sel])}}
        if 0.015 in res:
            o["is_cash15"] = summary(res[0.015][0])
            o["oos_cash15"] = summary(res[0.015][1])
        if key.startswith("design2"):
            o["is_trend"] = sel["is_trend"]
            o["oos_trend"] = trend_stats(ro0["log"], len(ro0["curve"]) / 252)
        ri0 = run(sel["spec"], IS, 0.0)
        o["stress"] = {k: W.stress((ri0 if v["run"] == "in_sample" else ro0)["curve"], v) for k, v in RC["stress_tests"].items()}
        out["designs"][key] = o
        curves[RC.get(key.split("_on_")[0], {}).get("label", key) if "_on_" not in key else "設計 2 套在設計 1"] = ro0["curve"]
    for bname in ("0050 100%", "現行七三組合"):
        out["benchmarks"][bname]["stress"] = {k: W.stress(runs[(bname, "is" if v["run"] == "in_sample" else "oos", 0.0)]["curve"], v)
                                             for k, v in RC["stress_tests"].items()}
        curves[bname] = runs[(bname, "oos", 0.0)]["curve"]
    # leverage appendix
    if lev_ok:
        p3 = sel3["param"]
        spec = {"name": "lev120_" + p3["key"], "w": 1.0, "start": "day1",
                "overlay": vol_overlay(p3["window"], p3["threshold_pp"], target, cap=RC["design3"]["leverage_appendix"]["cap"])}
        out["leverage_appendix"] = {"param": p3, "is": summary(run(spec, IS, 0.0)), "oos": summary(run(spec, OOS, 0.0)),
                                    "lev_listed": T.prices(LEV).dates[0]}
    out["combinations_tested"] = len(d1) + len(d2) + 1 + len(d3) + (1 if lev_ok else 0)
    # verdict
    b_oos = out["benchmarks"]["0050 100%"]["oos"]
    g = RC["goal"]
    for key, o in out["designs"].items():
        s = o["oos"]
        better = s["max_drawdown_pct"] >= b_oos["max_drawdown_pct"] + g["mdd_better_pp"]
        o["verdict"] = "合格" if better and s["cagr_pct"] >= b_oos["cagr_pct"] else (
            "次佳" if better and s["cagr_pct"] >= g["second_cagr_ratio"] * b_oos["cagr_pct"] else "不合格")
    json.dump(out, open(os.path.join(HERE, "results_v13.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        W.chart({n: V.daily_returns(c) for n, c in curves.items()}, os.path.join(ROOT, "docs", "img", "RESEARCH_v13.png"),
                "樣本外淨值（%s 起，對數刻度）" % OOS[0][:4])
    except Exception as e:
        PROBLEMS.append("圖表沒有產生：%s" % e)
    report(out)
    print("done")


# ------------------------------------------------------------------ report (phone friendly)
LABEL = {"design1": "設計 1：品質＋動能衛星", "design2": "設計 2：七三＋趨勢保護", "design2_on_design1": "設計 2 套在設計 1",
         "design3": "設計 3：0050 波動度控制"}


def pct(x):
    return "—" if x is None else "%.2f%%" % x


def report(o):
    D, Bm = o["designs"], o["benchmarks"]
    b_oos = Bm["0050 100%"]["oos"]
    L = ["# 台股模型 v1.3 研究（長線勝 0050，且比 0050 抗跌）", "",
         "> **只做研究，不改正式規則。** config.json、latest/、模擬資金、排程都沒有動。" + FOOTER, ""]
    verdicts = {k: v["verdict"] for k, v in D.items()}
    best = [k for k, v in verdicts.items() if v == "合格"] or [k for k, v in verdicts.items() if v == "次佳"]
    L += ["## 1. 一句話結論", ""]
    if any(v == "合格" for v in verdicts.values()):
        L.append("**合格：%s。**" % "、".join(LABEL[k] for k in best))
    elif best:
        L.append("**沒有設計合格；次佳：%s。**" % "、".join(LABEL[k] for k in best))
    else:
        L.append("**三個設計都不合格**（樣本外沒有一個能在回撤比 0050 小 5 個百分點以上的同時，年化報酬達到 0050 的 85%）。")
    L += ["", "| 設計 | 樣本外判定 |", "|---|---|"] + ["| %s | %s |" % (LABEL[k], v) for k, v in verdicts.items()]
    L += ["", "合格＝樣本外年化 ≥ 0050（%s），且最大回撤 ≥ %s（比 0050 的 %s 小 5 個百分點）；次佳＝回撤條件相同、年化 ≥ 0050 的 85%%（%s）。標準在跑之前寫進 `tw-models/research/config_v13.json`。" % (
        pct(b_oos["cagr_pct"]), pct(b_oos["max_drawdown_pct"] + 5), pct(b_oos["max_drawdown_pct"]), pct(0.85 * b_oos["cagr_pct"])), ""]
    L += ["## 2. 總表", "", "樣本內 %s～%s（用來選參數）；樣本外 %s～%s（每個設計只跑選中的那一組，一次）。現金不計息。" % (
        o["in_sample"][0], o["in_sample"][1], o["out_of_sample"][0], o["out_of_sample"][1]), ""]
    rows = [("0050 100%", Bm["0050 100%"]), ("現行七三組合", Bm["現行七三組合"])] + [(LABEL[k], D[k]) for k in D]
    for per, nm in (("is", "樣本內"), ("oos", "樣本外")):
        L += ["**%s**" % nm, "", "| 組合 | 總報酬 | 年化 | 最大回撤 | 夏普 | 年週轉 | 成本占報酬 |", "|---|---|---|---|---|---|---|"]
        for n, x in rows:
            s = x[per]
            L.append("| %s | %s | %s | %s | %.2f | %s 倍 | %s |" % (n, pct(s["total_return_pct"]), pct(s["cagr_pct"]), pct(s["max_drawdown_pct"]),
                     s["sharpe"], s["annual_turnover_x"], pct(s["cost_share_pct"])))
        L.append("")
    L += ["**現金年息 1.5% 的版本**（有現金部位的設計）", "", "| 組合 | 樣本內年化 | 樣本內回撤 | 樣本外年化 | 樣本外回撤 |", "|---|---|---|---|---|"]
    for n, x in rows:
        if "oos_cash15" in x:
            L.append("| %s | %s | %s | %s | %s |" % (n, pct(x["is_cash15"]["cagr_pct"]), pct(x["is_cash15"]["max_drawdown_pct"]),
                                                    pct(x["oos_cash15"]["cagr_pct"]), pct(x["oos_cash15"]["max_drawdown_pct"])))
    L += ["", "![樣本外淨值](img/RESEARCH_v13.png)", ""]
    L += ["## 3. 測了哪些參數、怎麼選", "", "選法（事先訂好）：" + RC["selection"], "",
          "**參數組合共 %d 種**（設計 1：4、設計 2：4＋1、設計 3：4%s）。" % (o["combinations_tested"], "、槓桿附錄：1" if "leverage_appendix" in o else ""), ""]
    for key in ("design1", "design2", "design3"):
        x = D[key]
        L += ["**%s**（樣本內，現金不計息）" % LABEL[key], "", "| 參數 | 年化 | 最大回撤 | 夏普 | 選中 |", "|---|---|---|---|---|"]
        for k, s in x["candidates"].items():
            L.append("| %s | %s | %s | %.2f | %s |" % (k, pct(s["cagr_pct"]), pct(s["max_drawdown_pct"]), s["sharpe"], "✅" if k == x["chosen"] else ""))
        L += ["", "選中 %s：%s。" % (x["chosen"], x["why"]), ""]
    L += ["設計 2 選中的規則，再套到設計 1 選中的版本：%s。" % D["design2_on_design1"]["chosen"], "",
          "設計 3 目標波動（0050 樣本內年化波動）：%.2f%%。" % o["design3_target_vol_pct"], ""]
    for key in ("design2", "design2_on_design1"):
        x = D[key]
        for per, nm in (("is_trend", "樣本內"), ("oos_trend", "樣本外")):
            t = x[per]
            L.append("- %s %s：降低持股 %d 次、恢復 %d 次、來回 %d 次、錯殺（降低後 1 個月內 0050 漲回）%d 次；每年降低次數 %s" % (
                LABEL[key], nm, t["reductions"], t["restores"], t["round_trips"], t["false_exits"],
                "、".join("%s 年 %d 次" % (y, n) for y, n in sorted(t["reductions_by_year"].items())) or "無"))
    L += ["", "## 4. 壓力測試", "", "最大跌幅＝期間內最低點相對之前最高點；回到前高＝從最低點算幾個交易日（— 表示還沒回到）。", ""]
    for k in RC["stress_tests"]:
        L += ["**%s**" % k, "", "| 組合 | 期間報酬 | 最大跌幅 | 回到前高 |", "|---|---|---|---|"]
        for n, x in rows:
            t = x["stress"].get(k) or {}
            if t:
                L.append("| %s | %s | %s | %s |" % (n, pct(t["period_return_pct"]), pct(t["drawdown_pct"]),
                         "%d 天" % t["recovery_trading_days"] if t["recovery_trading_days"] is not None else "—"))
        L.append("")
    if "leverage_appendix" in o:
        a = o["leverage_appendix"]
        L += ["## 附錄：設計 3 槓桿版（上限 120%%，用 %s 補足；選做，不當結論）" % LEV, "",
              "| 期間 | 年化 | 最大回撤 | 夏普 |", "|---|---|---|---|",
              "| 樣本內 | %s | %s | %.2f |" % (pct(a["is"]["cagr_pct"]), pct(a["is"]["max_drawdown_pct"]), a["is"]["sharpe"]),
              "| 樣本外 | %s | %s | %.2f |" % (pct(a["oos"]["cagr_pct"]), pct(a["oos"]["max_drawdown_pct"]), a["oos"]["sharpe"]), "",
              "槓桿 ETF 每天重設倍數，盤整時會有耗損，長期報酬不等於 2 倍；%s 自 %s 起有資料。" % (LEV, a["lev_listed"]), ""]
    L += ["## 5. 照實說明", "",
          "- **過度擬合風險**：設計 1 有 4 組、設計 2 有 4 組、設計 3 有 4 組在樣本內比較後才選；樣本內數字因此偏樂觀，應以樣本外為準。樣本外每個設計只跑選中的那一組一次，跑完沒有改參數。",
          "- **樣本外只有約 3 年**（%s 起），而且是台股大多頭（0050 樣本外年化 %s），結果容易受單一行情影響。" % (o["out_of_sample"][0], pct(b_oos["cagr_pct"])),
          "- **下市股**：股票池含 2019 年後下市的上市股票，降低倖存者偏差；下市時以最後收盤價結算。",
          "- **防守部位**：" + RC["defensive"],
          "- **營業利益資料**：季報快取原本沒有營業利益，研究時另向 FinMind 抓，取得 %.1f%% 的公司；抓不到的公司「營業利益為正」那項給 0。" % o["opinc_coverage_pct"],
          "- **開始投入日**：" + RC["start_rule"]]
    cc = o.get("cross_check")
    if cc:
        L += ["", "**交叉核對（現行七三組合 vs docs/BACKTEST_combo.md）**", "", "| 期間 | 指標 | BACKTEST_combo | 本研究 |", "|---|---|---|---|"]
        for p, x in cc.items():
            for k, (a, b) in x.items():
                if k != "period":
                    L.append("| %s～%s | %s | %s | %s |" % (x["period"][0], x["period"][1], k, a, b))
    if o["problems"]:
        L += ["", "## 資料問題", ""] + ["- " + p for p in o["problems"]]
    L += ["", "---", FOOTER, ""]
    open(os.path.join(ROOT, "docs", "RESEARCH_v1.3.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    main()
