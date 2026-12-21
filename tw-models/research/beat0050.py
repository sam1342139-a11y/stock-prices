"""Research: how to beat 0050's long-run return when a drawdown similar to 0050 is acceptable.

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule,
and does not read or write pending_orders. Rules fixed in tw-models/research/config_beat0050.json before running.
Reuses v1.3 code unchanged (design 1 quality+momentum picker, 00631L handling, stress()).

Usage: python3 tw-models/research/beat0050.py
   -> docs/RESEARCH_beat0050.md, tw-models/research/results_beat0050.json
"""
import datetime, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v13 as V
import v12 as W

RC = json.load(open(os.path.join(HERE, "config_beat0050.json"), encoding="utf-8"))
ROOT = os.path.dirname(os.path.dirname(HERE))
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"


def const_overlay(E):
    return (lambda d: E), None


def main():
    CAL = V.CAL
    IS = tuple(RC["in_sample"])
    OOS = (RC["out_of_sample_start"], CAL[-1])
    FULL = (RC["full_start"], CAL[-1])
    pool = V.pool_ever(IS[0])
    opinc = V.opinc_load(pool)
    cov = len(opinc) / max(1, len(pool))
    if cov < 0.95:
        V.PROBLEMS.append("營業利益資料只取得 %.0f%% 的公司（其餘該項給 0）" % (cov * 100))
    lev_ok = V.fetch_etf(V.LEV)
    specs = {"0050": {"name": "0050", "bench": True}, "combo": {"name": "現行七三組合", "official": True}}
    for v in RC["variants"]:
        if v["kind"] == "lev":
            if not lev_ok:
                continue
            specs[v["key"]] = {"name": v["key"], "w": 1.0, "start": "day1", "overlay": const_overlay(1 + v["lev"])}
        else:
            specs[v["key"]] = {"name": v["key"], "w": v["w_core"], "start": "quarter",
                               "picker": (lambda d: V.qm_rank(d, 6, opinc))}
    res = {}
    for k, sp in specs.items():
        res[k] = {}
        for pk, per in (("is", IS), ("oos", OOS), ("full", FULL)):
            r = V.run(sp, per, 0.0)
            res[k][pk] = V.summary(r)
            if pk == "full":
                res[k]["stress"] = {n: W.stress(r["curve"], t) for n, t in RC["stress_tests"].items()}
    tol = RC["mdd_tolerance_pp"]
    verdict = {}
    for v in RC["variants"]:
        k = v["key"]
        if k not in res:
            continue
        ok = all(res[k][p]["cagr_pct"] > res["0050"][p]["cagr_pct"] and
                 res[k][p]["max_drawdown_pct"] >= res["0050"][p]["max_drawdown_pct"] - tol for p in ("is", "oos"))
        verdict[k] = ok
    passed = [v for v in RC["variants"] if verdict.get(v["key"])]
    rec = None
    if passed:
        def eff(v):
            f = res[v["key"]]["full"]
            return f["cagr_pct"] / abs(f["max_drawdown_pct"]) if f["max_drawdown_pct"] else 0
        rec = sorted(passed, key=lambda v: (v["rule_count"], -eff(v)))[0]["key"]
    out = {"generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "problems": V.PROBLEMS,
           "sources": [{"name": "FinMind（tw-models 快取；營業利益與 00631L 研究時另抓）", "url": "https://api.finmindtrade.com/api/v4/data"},
                       "tw-models/research/config_beat0050.json"],
           "periods": {"in_sample": IS, "out_of_sample": OOS, "full": FULL}, "opinc_coverage_pct": round(cov * 100, 1),
           "results": res, "verdict": verdict, "recommended": rec, "combinations_tested": len(RC["variants"])}
    with open(os.path.join(HERE, "results_beat0050.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    report(out)


def p(x):
    return "—" if x is None else "%.2f%%" % x


def report(o):
    R = o["results"]
    lab = {"0050": "0050 100%", "combo": "現行七三組合"}
    lab.update({v["key"]: v["label"] for v in RC["variants"]})
    keys = [k for k in ["0050", "combo"] + [v["key"] for v in RC["variants"]] if k in R]
    rec = o["recommended"]
    L = ["# 研究：長期報酬贏 0050（跌幅和 0050 差不多可以接受）", "",
         "> **只做研究，不改正式規則。** config.json、latest/、模擬資金、排程、待成交委託都沒有動。" + FOOTER, "",
         "## 1. 一句話結論", ""]
    if rec:
        f, e = R[rec]["full"], R["0050"]["full"]
        L.append("**合格且規則最少的是「%s」：全期年化 %s、最大回撤 %s；0050 年化 %s、最大回撤 %s。**" % (
            lab[rec], p(f["cagr_pct"]), p(f["max_drawdown_pct"]), p(e["cagr_pct"]), p(e["max_drawdown_pct"])))
    else:
        L.append("**4 種都不合格**：沒有一種在樣本內和樣本外都贏 0050、且跌幅不超過 0050 五個百分點。")
    L += ["", "合格標準（跑之前寫好）：" + RC["pass"] + "。建議規則：" + RC["recommend"], "",
          "## 2. 總表", "", "| 組合 | 樣本內 年化／回撤 | 樣本外 年化／回撤 | 全期 年化／回撤 | 全期夏普 | 年週轉 | 合格 |", "|---|---|---|---|---|---|---|"]
    for k in keys:
        r = R[k]
        c = lambda x: "%s／%s" % (p(x["cagr_pct"]), p(x["max_drawdown_pct"]))
        ok = "" if k in ("0050", "combo") else ("✅" if o["verdict"].get(k) else "—")
        L.append("| %s | %s | %s | %s | %s | %s 倍 | %s |" % (lab[k], c(r["is"]), c(r["oos"]), c(r["full"]), r["full"]["sharpe"], r["full"]["annual_turnover_x"], ok))
    f0 = R["0050"]["full"]
    L += ["", "樣本內 %s～%s；樣本外 %s～%s；全期 %s～%s（一次連續跑）。各自從 100 萬元開始，現金不計息。" % (
        o["periods"]["in_sample"][0], o["periods"]["in_sample"][1], o["periods"]["out_of_sample"][0], o["periods"]["out_of_sample"][1],
        o["periods"]["full"][0], o["periods"]["full"][1]), "", "## 3. 逐年報酬（全期連續）", "",
        "| 年 | " + " | ".join(lab[k] for k in keys) + " |", "|---" * (len(keys) + 1) + "|"]
    for y in sorted(f0["yearly_return_pct"]):
        L.append("| %s | " % y + " | ".join(p(R[k]["full"]["yearly_return_pct"].get(y)) for k in keys) + " |")
    L += ["", "## 4. 壓力測試（全期連續回測中的最大跌幅）", "", "| 組合 | " + " | ".join(RC["stress_tests"]) + " |", "|---" * (len(RC["stress_tests"]) + 1) + "|"]
    for k in keys:
        L.append("| %s | " % lab[k] + " | ".join(p(R[k]["stress"][n].get("drawdown_pct")) for n in RC["stress_tests"]) + " |")
    L += ["", "## 5. 照實說明", "",
          "- 槓桿版：00631L 是 2 倍槓桿 ETF，每天重設倍數，盤整時有耗損；大跌時跌幅會比 0050 大。只在每季調回比例。",
          "- 品質動能版＝v1.3 設計 1 的選股原封不動，沒有重新調參數。",
          "- 2019 年後台股大多頭（尤其 2024 年起），槓桿與動能在多頭容易看起來好；空頭期間要看壓力測試。",
          "- 參數共 %d 種，跑之前寫好，跑完沒有改。營業利益資料取得 %.1f%%。" % (o["combinations_tested"], o["opinc_coverage_pct"]),
          "", "問題：" + ("無" if not o["problems"] else "；".join(o["problems"])), "", "---", FOOTER, ""]
    with open(os.path.join(ROOT, "docs", "RESEARCH_beat0050.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


if __name__ == "__main__":
    main()
