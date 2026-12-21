"""Swing exit research, step 1: close-based exits vs intraday-touch exits (daily high/low).

RESEARCH ONLY: does not touch tw-models/config.json, tw-models/latest/, tw-models/paper/ or any daily schedule,
and does not read or write pending_orders. Rules are fixed in tw-models/research/config_touch.json before running;
in-sample and out-of-sample are each run once.

  exit A (stop -8% / below 20MA / 20 days) and exit B (trailing 20% half / 30% all), with and without the red-light rule
  x close-based (current: signal at close, sell next open) vs touch (sell intraday when the daily LOW reaches the level)
  = 8 variants, plus 0050.

Touch fill price = min(open, level) less slippage (a gap below the level fills at the open). A one-price day
(open = high = low) at/below the level is treated as locked limit-down: not filled, checked again the next day.
B_touch peak = highest daily HIGH up to the previous day (intraday order of high/low is unknown).

Usage: python3 tw-models/research/touch.py
   -> docs/RESEARCH_touch_exit.md, tw-models/research/results_touch.json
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

CFG = T.config()
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
NAMES = {"A_close": "出場A・收盤判斷（現行）", "A_touch": "出場A・盤中觸價",
         "B_close": "出場B・收盤判斷（現行）", "B_touch": "出場B・盤中觸價",
         "A_close_red": "出場A・收盤＋紅燈", "A_touch_red": "出場A・觸價＋紅燈",
         "B_close_red": "出場B・收盤＋紅燈", "B_touch_red": "出場B・觸價＋紅燈", "0050": "0050"}
REF = {"A_close": "出場A（−8%停損/破20MA/滿20日）", "B_close": "出場B（高點回落20%半/30%全）",
       "A_close_red": "出場A＋紅燈只留前3", "B_close_red": "出場B＋紅燈只留前3"}


def sell_at(br, code, frac, d, base_px, reason):
    """Broker.sell with a given pre-slippage price instead of the open (same costs and bookkeeping)."""
    p = br.pos[code]
    px = base_px * (1 - br.bt["slippage"])
    sh = p["shares"] * frac
    br.slip += sh * (base_px - px)
    gross = sh * px
    comm, tax = br._comm(gross), br._tax(code, gross)
    fee = comm + tax
    br.fills.append({"date": d, "side": "sell", "code": code, "shares_adj": sh, "px_adj": px, "amount": gross,
                     "fee": comm, "tax": tax, "slippage": sh * (base_px - px), "frac": frac, "reason": reason})
    br.cash += gross - fee
    br.fees += fee
    br.sell_notional += gross
    cost = p["cost"] * frac
    br.trades.append({"code": code, "entry_date": p["entry_date"], "exit_date": d, "days": p["days"],
                      "pnl": gross - fee - cost, "ret_pct": (gross - fee) / cost * 100 - 100 if cost else 0,
                      "frac": frac, "reason": reason})
    if frac >= 0.999:
        del br.pos[code]
    else:
        p["shares"] -= sh
        p["cost"] -= cost


def intraday(br, d, rule, cnt):
    sc = CFG["swing"]
    for c in list(br.pos):
        p = br.pos[c]
        s = T.prices(c)
        i = s.idx.get(d)
        if i is None or not br.traded_on(c, d):
            continue
        o, h, l = s.open_adj[i], s.high_adj[i], s.low_adj[i]
        if not (o and h and l):
            continue
        locked = abs(o - l) < 1e-9 and abs(h - l) < 1e-9
        if rule == "A":
            lvl = p["entry_px"] * (1 - sc["exit_a"]["stop_loss_pct"] / 100)
            hits = [(1.0, lvl, "盤中觸及停損 −8%")] if l <= lvl else []
        else:
            pk = p.setdefault("peak_hi", p["entry_px"])
            hits = []
            all_lvl = pk * (1 - sc["exit_b"]["trail_all_pct"] / 100)
            half_lvl = pk * (1 - sc["exit_b"]["trail_half_pct"] / 100)
            if l <= all_lvl:
                hits = [(1.0, all_lvl, "盤中從高點回落 30% 全賣")]
            elif l <= half_lvl and not p["half_sold"]:
                hits = [(0.5, half_lvl, "盤中從高點回落 20% 賣一半")]
        if hits:
            frac, lvl, why = hits[0]
            if locked:
                cnt["locked"] += 1
            else:
                gap = o <= lvl
                cnt["gap" if gap else "touch"] += 1
                if frac < 0.999:
                    p["half_sold"] = True
                sell_at(br, c, frac, d, o if gap else lvl, why + ("（開盤跳空，以開盤價）" if gap else ""))
        if c in br.pos and rule == "B":
            br.pos[c]["peak_hi"] = max(br.pos[c].get("peak_hi", 0), h)


def run(strategy, start, end, rule, touch, delisted):
    """B.run with one extra step: intraday touch exits after the open fills, before the close bookkeeping."""
    bt = CFG["backtest"]
    br = B.Broker(bt)
    cal = T.calendar(start, end)
    pending, curve, exposure = [], [], []
    cnt = {"touch": 0, "gap": 0, "locked": 0}
    for d in cal:
        keep = []
        for o in [o for o in pending if isinstance(o, B.Sell)]:
            if not br.sell(o.code, o.frac, d, o.reason):
                keep.append(o)
        for o in [o for o in pending if isinstance(o, B.Buy)]:
            br.buy(o.code, o.value, d, o.reason)
        pending = keep
        if touch:
            intraday(br, d, rule, cnt)
        for c, p in list(br.pos.items()):
            s = T.prices(c)
            if d in s.idx:
                p["days"] += 1
                p["peak"] = max(p["peak"], s.close_adj[s.idx[d]])
            elif delisted.get(c) and d >= delisted[c]:
                last = s.close_adj[-1] if s.close_adj else 0
                gross = p["shares"] * last
                br.cash += gross
                br.trades.append({"code": c, "entry_date": p["entry_date"], "exit_date": d, "days": p["days"],
                                  "pnl": gross - p["cost"], "ret_pct": gross / p["cost"] * 100 - 100 if p["cost"] else 0,
                                  "frac": 1.0, "reason": "下市，以最後收盤價結算"})
                del br.pos[c]
        nv = br.nav(d)
        curve.append((d, nv))
        exposure.append((nv - br.cash) / nv if nv else 0)
        pending += strategy(d, br) or []
    return {"curve": curve, "trades": br.trades, "sell_notional": br.sell_notional, "fees": br.fees, "slippage": br.slip,
            "initial": float(bt["initial_capital"]), "exposure": exposure, "flows": [], "fills": br.fills}, cnt


def reasons(trades):
    out = {}
    for t in trades:
        k = t["reason"].split("（")[0] if t["reason"].startswith("盤中") else t["reason"]
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda x: -x[1]))


def verdict(r, close, touch):
    def ok(p):
        a, b = r[p][close], r[p][touch]
        dc = b["cagr_pct"] - a["cagr_pct"]
        dm = b["max_drawdown_pct"] - a["max_drawdown_pct"]   # positive = shallower drawdown
        return (dc >= 0 and dm >= -2) or (dm >= 3 and dc >= -1)
    return all(ok(p) for p in r)


def main():
    reg = M.regime_map()
    dl = T.delisted()
    per = B.periods()
    ref = json.load(open(os.path.join(TW, "reports", "swing_backtest.json"), encoding="utf-8"))["periods"]
    res, counts, problems = {}, {}, []
    for p, (s, e) in per.items():
        res[p], counts[p] = {}, {}
        for v in ["A_close", "A_touch", "B_close", "B_touch", "A_close_red", "A_touch_red", "B_close_red", "B_touch_red"]:
            rule, touch, red = v[0], "_touch" in v, v.endswith("_red")
            r, cnt = run(M.swing_strategy(CFG, rule, red, reg), s, e, rule, touch, dl)
            m = B.metrics(r)
            m["exit_reasons"] = reasons(r["trades"])
            m["costs_pct_of_avg_nav_per_year"] = round((r["fees"] + r["slippage"]) / (sum(x for _, x in r["curve"]) / len(r["curve"]))
                                                       / (len(r["curve"]) / 252.0) * 100, 2)
            res[p][v], counts[p][v] = m, cnt
            print("done", p, v, m["cagr_pct"], m["max_drawdown_pct"], cnt, flush=True)
        res[p]["0050"] = B.metrics(B.benchmark_0050(s, e))
    check = {}
    for v, k in REF.items():
        want = ref["in_sample"]["results"].get(k, {})
        got = res["in_sample"][v]
        same = want and abs(want["cagr_pct"] - got["cagr_pct"]) < 0.01 and abs(want["max_drawdown_pct"] - got["max_drawdown_pct"]) < 0.01
        check[v] = {"report_cagr": want.get("cagr_pct"), "report_mdd": want.get("max_drawdown_pct"),
                    "rerun_cagr": got["cagr_pct"], "rerun_mdd": got["max_drawdown_pct"], "same": bool(same)}
        if not same:
            problems.append("交叉驗證：%s 樣本內結果與 swing_backtest.json 不同（報告 %s／%s，重跑 %s／%s）"
                            % (NAMES[v], want.get("cagr_pct"), want.get("max_drawdown_pct"), got["cagr_pct"], got["max_drawdown_pct"]))
    better = {t: verdict(res, c, t) for c, t in [("A_close", "A_touch"), ("B_close", "B_touch"),
                                                  ("A_close_red", "A_touch_red"), ("B_close_red", "B_touch_red")]}
    out = {"generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "problems": problems,
           "sources": [{"name": "FinMind（tw-models 快取的歷史資料：開高低收、還原權息）", "url": "https://api.finmindtrade.com/api/v4/data"}],
           "config": json.load(open(os.path.join(HERE, "config_touch.json"), encoding="utf-8")),
           "periods": {p: list(v) for p, v in per.items()}, "results": res, "touch_counts": counts,
           "cross_check_in_sample": check, "touch_better": better}
    json.dump(out, open(os.path.join(HERE, "results_touch.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    report(out)
    print("done")


def report(o):
    R, C = o["results"], o["touch_counts"]
    L = ["# 波段出場研究（第 1 步）：收盤判斷 vs 盤中觸價", "",
         "> 只做研究，不改正式規則、不改 latest/、不改模擬資金、不碰 pending_orders。產生時間（UTC）：%s" % o["generated_at_utc"], ""]
    b = o["touch_better"]
    main_pairs = [("A_touch", "出場A"), ("B_touch", "出場B")]
    good = [n for k, n in main_pairs if b[k]] + [n + "＋紅燈" for k, n in main_pairs if b[k + "_red"]]
    if good:
        L.append("**結論：%s 改成盤中觸價出場，在樣本內與樣本外都符合事先訂好的「較好」標準。** 值得進到第 2 步（分鐘線）再確認。" % "、".join(good))
    else:
        L.append("**結論：盤中觸價出場在樣本內與樣本外都沒有同時符合事先訂好的「較好」標準。** 依事先約定，不建議只為了這個目的建置盤中系統。")
    L += ["", "事先訂好的「較好」標準（兩段期間都要成立）：年化報酬不輸收盤版、且最大回撤沒有多跌超過 2 個百分點；"
          "或最大回撤少跌 3 個百分點以上、且年化報酬少不到 1 個百分點。", ""]
    for p, lab in [("in_sample", "樣本內（2019–2023）"), ("out_of_sample", "樣本外（2024～%s）" % o["periods"]["out_of_sample"][1])]:
        L += ["## %s" % lab, "", "| 組合 | 年化報酬 | 最大回撤 | 夏普 | 交易次數 | 勝率 | 平均持有天數 | 成本／年 |", "|---|---|---|---|---|---|---|---|"]
        for v in ["A_close", "A_touch", "B_close", "B_touch", "A_close_red", "A_touch_red", "B_close_red", "B_touch_red", "0050"]:
            m = R[p][v]
            L.append("| %s | %.2f%% | %.2f%% | %.2f | %s | %s | %s | %s |" % (
                NAMES[v], m["cagr_pct"], m["max_drawdown_pct"], m["sharpe"], m.get("trades", "—"),
                ("%.1f%%" % m["win_rate_pct"]) if m.get("win_rate_pct") is not None else "—",
                m.get("avg_holding_days") or "—", ("%.2f%%" % m["costs_pct_of_avg_nav_per_year"]) if "costs_pct_of_avg_nav_per_year" in m else "—"))
        L += ["", "盤中觸價成交方式（次數）：", "", "| 組合 | 觸價成交 | 開盤跳空（以開盤價） | 一價跌停鎖住（當天沒賣掉） |", "|---|---|---|---|"]
        for v in ["A_touch", "B_touch", "A_touch_red", "B_touch_red"]:
            c = C[p][v]
            L.append("| %s | %d | %d | %d |" % (NAMES[v], c["touch"], c["gap"], c["locked"]))
        L.append("")
    L += ["## 交叉驗證", "", "收盤版用同一套引擎重跑，樣本內應與 `tw-models/reports/swing_backtest.json` 相同：", "",
          "| 組合 | 報告 年化／回撤 | 重跑 年化／回撤 | 相同 |", "|---|---|---|---|"]
    for v, c in o["cross_check_in_sample"].items():
        L.append("| %s | %s%%／%s%% | %s%%／%s%% | %s |" % (NAMES[v], c["report_cagr"], c["report_mdd"], c["rerun_cagr"], c["rerun_mdd"], "✅" if c["same"] else "❌"))
    L += ["", "## 方法", "",
          "- 選股、進場、紅燈規則、成本全部沿用 v1.0 波段（`tw-models/config.json`），只換出場的執行方式。",
          "- 收盤判斷（現行）：收盤價觸發，隔天開盤賣出。",
          "- 盤中觸價：當天最低價碰到出場價就賣，成交價取「出場價」與「開盤價」較低者（開盤就跳空跌破時以開盤價成交），再扣 0.1% 滑價。",
          "- 出場A 只有 −8% 停損改成盤中；跌破 20 日均線、持有滿 20 天仍是收盤判斷。",
          "- 出場B 的高點用「到前一天為止的最高價」，因為日線看不出當天最高和最低哪個先發生（保守做法）。",
          "- 一價跌停（開＝高＝低）當天視為賣不掉，隔天再判斷。",
          "- 限制：日線看不到盤中走勢，實際觸價成交可能更差（例如瞬間觸價、委託排隊）；這是第 1 步的粗估，第 2 步需用分鐘線確認。",
          ""]
    if o["problems"]:
        L += ["## 問題", ""] + ["- " + x for x in o["problems"]] + [""]
    L += ["---", FOOTER, ""]
    open(os.path.join(ROOT, "docs", "RESEARCH_touch_exit.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    main()
