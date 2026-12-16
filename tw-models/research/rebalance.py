"""Threshold rebalancing research (optimisation item 3): when should 0050 / long list be pulled back to target?

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule.
Rules are fixed in tw-models/research/config_rebalance.json before running.

  core weights 0050 {60,70,80}% + long list v1.0 (rules unchanged)                          x3
  modes: quarterly (current) / band +-5pp only / band +-10pp only / quarterly + band 5 / + band 10   x5
  reference: 0050 100%                                                                       +1
                                                                                       total 16
  Band = daily close check of the 0050 weight vs target; on a breach rebalance at the next open.
  In band-only modes the long list is still re-picked each quarter, but only inside the satellite sleeve.
  Costs and fills are the v1.0 engine's (tw-models/backtest.py). All start on the same day, fully invested.

Usage: FINMIND_TOKEN=... python3 tw-models/research/rebalance.py
   -> docs/RESEARCH_rebalance.md, docs/img/RESEARCH_rebalance.png, tw-models/research/results_rebalance.json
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
import v11 as V   # run (turnover log), daily_returns, stats, turnover_by_year
import v12 as W   # stress(), chart()

RC = json.load(open(os.path.join(HERE, "config_rebalance.json"), encoding="utf-8"))
CFG = T.config()
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
EMPTY = set()


def strategy(w_core, mode, cal, counter):
    rdays = set(M.rebalance_days(CFG))
    nxt = {a: b for a, b in zip(cal, cal[1:])}
    band = (mode["band_pp"] / 100.0) if mode["band_pp"] else None
    st = {"picks": None, "started": False}

    def targets(w0):
        tg = {"0050": w0} if w0 > 0 else {}
        picks = st["picks"] or []
        for c in picks:
            tg[c] = tg.get(c, 0) + (1 - w0) / len(picks)
        return tg

    def strat(d, br):
        full = sleeve = False
        if not st["started"]:
            st["started"] = full = True
        repick = w_core < 1 and (st["picks"] is None or nxt.get(d) in rdays)
        if repick:
            st["picks"] = M.long_rank(d, CFG)[0]
            if not st["picks"]:
                EMPTY.add(d)
        if not full and nxt.get(d) in rdays:
            if mode["quarterly"]:
                full = True
                counter["quarterly"] += 1
            elif repick:
                sleeve = True
        if not full and band is not None and w_core < 1:
            w = br.weights(d).get("0050", 0.0)
            if abs(w - w_core) >= band - 1e-9:
                full = True
                counter["band"] += 1
        if full:
            orders = B.target_orders(br, d, targets(w_core), "門檻研究再平衡")
        elif sleeve:
            # band-only: swap the long list inside its own sleeve, keep the current 0050 weight
            orders = B.target_orders(br, d, targets(br.weights(d).get("0050", 0.0)), "長期名單換股")
        else:
            return []
        counter["orders"] += len(orders)
        counter["buys"] += sum(isinstance(o, B.Buy) for o in orders)
        counter["sells"] += sum(isinstance(o, B.Sell) for o in orders)
        return orders
    return strat


def name(w, key):
    base = {1.0: "0050 100%"}.get(w, "0050 %d%%＋長期 %d%%" % (round(w * 100), round(100 - w * 100)))
    return base if key is None else "%s・%s" % (base, RC["modes"][key]["label"])


def main():
    problems = []
    start, end = RC["start"], T.calendar()[-1]
    cal = T.calendar(start, end)
    dl = T.delisted()
    runs = [(w, k) for w in RC["core_weights"] for k in RC["modes"]] + [(1.0, None)]
    res, meta = {}, {}
    for w, k in runs:
        n = name(w, k)
        cnt = {"quarterly": 0, "band": 0, "orders": 0, "buys": 0, "sells": 0}
        mode = RC["modes"][k] if k else {"quarterly": True, "band_pp": None}
        res[n] = V.run(n, strategy(w, mode, cal, cnt), start, end, dl)
        meta[n] = {"core_weight": w, "mode": k, "counts": cnt}
    if EMPTY:
        problems.append("長期名單在 %d 個換股訊號日是空的（%s 等），那段期間衛星部位等於放現金" % (len(EMPTY), "、".join(sorted(EMPTY)[:3])))
    years = len(cal) / 252.0
    out = {"generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "problems": problems,
           "sources": [{"name": "FinMind（tw-models 快取的歷史資料）", "url": "https://api.finmindtrade.com/api/v4/data"}],
           "period": [start, end], "years": round(years, 2), "combinations_tested": len(runs), "results": {}}
    for n, r in res.items():
        rets = V.daily_returns(r["curve"])
        tv = V.turnover_by_year(r)
        vals = [v for v in tv.values() if v is not None]
        avg_nav = sum(v for _, v in r["curve"]) / len(r["curve"])
        c = meta[n]["counts"]
        out["results"][n] = dict(meta[n], **{
            "stats": V.stats(rets),
            "avg_turnover": round(sum(vals) / len(vals), 2) if vals else None,
            "turnover_by_year": tv,
            "rebalances": c["quarterly"] + c["band"],
            "rebalances_per_year": round((c["quarterly"] + c["band"]) / years, 1),
            "orders_per_year": round(c["orders"] / years, 1),
            "cost_pct_per_year": round((r["fees"] + r["slippage"]) / avg_nav / years * 100, 3),
            "stress": {k: W.stress(r["curve"], v) for k, v in RC["stress_tests"].items()}})
    json.dump(out, open(os.path.join(HERE, "results_rebalance.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    show = [name(0.7, k) for k in RC["modes"]] + ["0050 100%"]
    W.chart({n: V.daily_returns(res[n]["curve"]) for n in show}, os.path.join(ROOT, "docs", "img", "RESEARCH_rebalance.png"),
            "七三組合不同再平衡方式淨值（%s 起，對數刻度）" % start[:4])
    report(out)
    print("done")


# ------------------------------------------------------------------ report (phone friendly)
def report(o):
    R = o["results"]
    b = R["0050 100%"]["stats"]
    L = ["# 門檻再平衡研究（七三組合什麼時候拉回比例）", "",
         "> **只做研究，不改正式規則。** config.json、每日名單、模擬資金、排程都沒有動。" + FOOTER, "",
         "## 先講清楚",
         "- **比較 5 種拉回方式**：每季固定（現行）、偏離 ±5 個百分點才調、偏離 ±10 才調、每季＋偏離 ±5、每季＋偏離 ±10。",
         "- 主角是現行七三組合（0050 70%%＋長期 30%%）；60/40、80/20 做敏感度比較；另附 0050 100%% 對照。**總共 %d 組**，規則在跑之前寫進 `tw-models/research/config_rebalance.json`，跑完沒改。" % o["combinations_tested"],
         "- 「偏離」是指 0050 占總資產的比例和目標差多少。例如目標 70%，偏離 ±5 就是 0050 漲到 75% 以上或跌到 65% 以下才拉回。每天收盤檢查，隔天開盤成交。",
         "- 只看偏離的方式，長期名單仍每季換股，但只在長期那 30% 裡面換，不動 0050 比例。",
         "- 期間：%s ～ %s（約 %.1f 年）。成本同 v1.0 回測（手續費、證交稅、滑價、隔天開盤成交，股利再投入）。" % (o["period"][0], o["period"][1], o["years"]),
         "- 交易筆數＝每一檔、每一次買或賣各算一筆（含長期名單每季換股）。", ""]
    base = R[name(0.7, "quarterly")]
    s0 = base["stats"]
    L += ["## 結論（七三組合）", ""]
    for k in RC["modes"]:
        if k == "quarterly":
            continue
        x = R[name(0.7, k)]
        s = x["stats"]
        L.append("- **%s** 對比每季固定：年化 %+.2f 個百分點、最大回撤 %+.2f 個百分點、每年交易 %.1f 對 %.1f 筆、每年成本 %.2f%% 對 %.2f%%" % (
            RC["modes"][k]["label"], s["cagr_pct"] - s0["cagr_pct"], s["mdd_pct"] - s0["mdd_pct"],
            x["orders_per_year"], base["orders_per_year"], x["cost_pct_per_year"], base["cost_pct_per_year"]))
    best = max((name(0.7, k) for k in RC["modes"]), key=lambda n: R[n]["stats"]["sharpe"])
    L += ["", "（最大回撤是負數，「+」表示回撤變小。七三組合裡夏普最高的是：**%s**。）" % best]
    L += ["", "![淨值](img/RESEARCH_rebalance.png)", "", "## 全部組合（%s 起）" % o["period"][0], "",
          "| 組合 | 年化 | 最大回撤 | 夏普 | 年週轉 | 每年再平衡 | 每年交易 | 每年成本 |", "|---|---|---|---|---|---|---|---|"]
    for n, x in R.items():
        s = x["stats"]
        L.append("| %s | %.2f%% | %.2f%% | %.2f | %s 倍 | %.1f 次 | %.1f 筆 | %.2f%% |" % (
            n, s["cagr_pct"], s["mdd_pct"], s["sharpe"], x["avg_turnover"], x["rebalances_per_year"], x["orders_per_year"], x["cost_pct_per_year"]))
    L += ["", "（0050 100%% 是對照：年化 %.2f%%、最大回撤 %.2f%%。每年成本＝手續費＋稅＋滑價合計，除以平均資產。）" % (b["cagr_pct"], b["mdd_pct"])]
    pick = [name(0.7, k) for k in RC["modes"]]
    years = sorted(s0["yearly"])
    L += ["", "## 逐年報酬（七三組合）", "", "| 年 | " + " | ".join(RC["modes"][k]["label"] for k in RC["modes"]) + " |",
          "|---" * (len(pick) + 1) + "|"]
    for y in years:
        L.append("| %s | %s |" % (y, " | ".join("%.1f%%" % R[n]["stats"]["yearly"].get(y, 0) for n in pick)))
    for k in RC["stress_tests"]:
        L += ["", "## 壓力測試：%s" % k, "",
              "最大跌幅＝期間內最低點相對之前最高點；回到前高＝從最低點算幾個交易日（— 表示還沒回到）。", "",
              "| 組合 | 期間報酬 | 最大跌幅 | 回到前高 |", "|---|---|---|---|"]
        for n in pick + ["0050 100%"]:
            t = R[n]["stress"][k]
            if t:
                L.append("| %s | %.2f%% | %.2f%% | %s |" % (n, t["period_return_pct"], t["drawdown_pct"],
                         "%d 天" % t["recovery_trading_days"] if t["recovery_trading_days"] is not None else "—"))
    L += ["", "## 參數敏感度（核心比例）", ""]
    for w in RC["core_weights"]:
        L.append("- 0050 %d%%：" % round(w * 100) + "；".join("%s 年化 %.2f%%／回撤 %.2f%%／每年 %.1f 筆" % (
            RC["modes"][k]["label"], R[name(w, k)]["stats"]["cagr_pct"], R[name(w, k)]["stats"]["mdd_pct"], R[name(w, k)]["orders_per_year"])
            for k in RC["modes"]))
    n_long = CFG["long"]["top_n"]
    L += ["- **注意 80/20「偏離 ±10 才調」**：長期名單 %d 檔，長期部位 20%% 時每檔約 %.1f%%。只看偏離時，0050 漲多會讓長期部位縮到 10%% 多，每檔目標不到 2%%，"
          "碰到「與目標差不到 2 個百分點不交易」的規定，每季新入選的股票買不進去、賣出的錢留在現金，所以這組交易少、表現差。這是規則組合造成的，跑完沒有改規則。" % (n_long, 20.0 / n_long)]
    bt = CFG["backtest"]
    L += ["", "## 成本設定（所有組合都已扣除）", "",
          "- 手續費 %.4f%% × %.0f 折，買賣都收；證交稅股票 %.1f%%、ETF %.1f%%（賣出時收）" % (
              bt["commission_rate"] * 100, bt["commission_discount"] * 10, bt["tax_stock"] * 100, bt["tax_etf"] * 100),
          "- 滑價 %.1f%%；訊號日收盤後下單，隔天開盤成交；股利再投入（用還原價）；個股與目標差不到 2 個百分點不交易" % (bt["slippage"] * 100)]
    if o["problems"]:
        L += ["", "## 資料問題", ""] + ["- " + p for p in o["problems"]]
    L += ["", "---", FOOTER, ""]
    open(os.path.join(ROOT, "docs", "RESEARCH_rebalance.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    main()
