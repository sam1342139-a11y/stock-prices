"""Taiwan market overview for the FCN page "台股" tab: tw-models/latest/market_overview.json (new file, every
trading day). Uses only data the tw-models workflow already has (Actions cache): TAIEX, market-wide
institutional net buys, margin balance and every listed stock's daily close. Writes nothing else.

  index    TAIEX vs its 60-day (季線) and 240-day (年線) moving average
  chips    foreign / investment-trust net buys (today, 5-day, 20-day sums, 億元); margin balance and 20-day change
  breadth  share of listed stocks (stock pool of tw-models, delisted excluded) closing above their own 20-day
           and 60-day moving average, plus the last 20 days of the 20-day figure
  health   one light over the tw-models output files' stale_days (written by tw-models/freshness.py) and the
           after_market.json date: green all <= 1 trading day behind, yellow some 2-3, red any > 3

Usage: python3 tw-models/market_overview.py      (run after freshness.py so stale_days are current)
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(ROOT, "lib"))
import common as C
import twdata as T

OUT = "tw-models/latest/market_overview.json"
FOOTER = "模型依公開資料與固定規則產生，回測不代表未來，非投資建議。"
SOURCES = [{"name": "FinMind（加權指數、三大法人買賣超總額、融資餘額；tw-models 快取）", "url": "https://api.finmindtrade.com/api/v4/data"},
           {"name": "臺灣證券交易所 每日收盤行情（個股收盤價）", "url": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"}]
HEALTH_FILES = ["tw-models/latest/swing.json", "tw-models/latest/long.json", "tw-models/latest/core_satellite.json",
                "tw-models/latest/regime_tw.json", "tw-models/paper/latest.json", "tw-models/latest/after_market.json"]


def series(name, field):
    m = T.market(name)
    return [(d, float(r[field])) for d, r in m.items() if r.get(field) not in (None, "")]


def ma(vals, n):
    return sum(vals[-n:]) / n if len(vals) >= n else None


def index_block(d, problems):
    s = [x for x in series("taiex", "close") if x[0] <= d]
    if len(s) < 240:
        problems.append("加權指數歷史不足 240 天，年線算不出來")
        return None
    v = [x[1] for x in s]
    out = {"date": s[-1][0], "close": round(v[-1], 2)}
    for key, n, label in (("ma60", 60, "季線"), ("ma240", 240, "年線")):
        m = ma(v, n)
        out[key] = {"label": label, "value": round(m, 2), "gap_pct": round((v[-1] / m - 1) * 100, 2), "above": v[-1] > m}
    return out


def chips_block(d, problems):
    out = {"unit": "億元"}
    inst = {x: [p for p in series("inst_total", x) if p[0] <= d] for x in ("foreign", "trust")}
    for k, label in (("foreign", "外資"), ("trust", "投信")):
        s = inst[k]
        if not s:
            problems.append("讀不到%s買賣超總額" % label)
            continue
        v = [x[1] / 1e8 for x in s]
        out[k] = {"label": label, "date": s[-1][0], "today": round(v[-1], 1),
                  "sum_5d": round(sum(v[-5:]), 1), "sum_20d": round(sum(v[-20:]), 1)}
    m = [x for x in series("margin_total", "margin_balance") if x[0] <= d]
    if len(m) >= 21:
        out["margin"] = {"label": "融資餘額", "date": m[-1][0], "balance": round(m[-1][1] / 1e8, 1),
                         "change_20d": round((m[-1][1] - m[-21][1]) / 1e8, 1),
                         "change_20d_pct": round((m[-1][1] / m[-21][1] - 1) * 100, 2)}
    else:
        problems.append("讀不到融資餘額（或不足 21 天）")
    for k in ("foreign", "trust", "margin"):
        if k in out and out[k]["date"] != d:
            problems.append("%s資料日 %s，不是最新交易日 %s" % (out[k]["label"], out[k]["date"], d))
    return out


def breadth_block(cal, problems):
    days = cal[-20:]
    listed = [r["code"] for r in T.universe() if not r.get("delisted_date") and r["code"] != "0050"]
    above20 = {x: [0, 0] for x in days}
    above60 = [0, 0]
    for c in listed:
        s = T.prices(c)
        for x in days:
            i = s.idx.get(x)
            if i is None or i < 19:
                continue
            m20 = sum(s.close_adj[i - 19:i + 1]) / 20
            above20[x][1] += 1
            above20[x][0] += s.close_adj[i] > m20
        i = s.idx.get(days[-1])
        if i is not None and i >= 59:
            above60[1] += 1
            above60[0] += s.close_adj[i] > sum(s.close_adj[i - 59:i + 1]) / 60
    hist = [{"date": x, "pct": round(a / n * 100, 1)} for x, (a, n) in above20.items() if n]
    if not hist or hist[-1]["date"] != days[-1]:
        problems.append("最新交易日 %s 沒有個股收盤資料，市場寬度算不出來" % days[-1])
        return None
    a, n = above20[days[-1]]
    return {"date": days[-1], "stocks": n, "above_ma20": a, "above_ma20_pct": round(a / n * 100, 1),
            "above_ma60_pct": round(above60[0] / above60[1] * 100, 1) if above60[1] else None,
            "history_ma20_pct": hist,
            "note": "上市普通股（tw-models 股票池，不含已下市、不含 0050），收盤價站上自己 20 日／60 日均線的比例（用還原價）"}


def health_block(cal):
    latest, rows, worst = cal[-1], [], 0
    for rel in HEALTH_FILES:
        p = os.path.join(ROOT, rel)
        d = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        date = d.get("date")
        n = d.get("stale_days")
        if n is None and date:
            n = len([x for x in cal if x > date])
        rows.append({"file": rel, "date": date, "stale_days": n})
        worst = max(worst, 99 if n is None else n)
    light = "green" if worst <= 1 else ("yellow" if worst <= 3 else "red")
    return {"light": light, "label": {"green": "綠", "yellow": "黃", "red": "紅"}[light],
            "rule": "各檔落後最新台股交易日：全部 0～1 天綠、有 2～3 天黃、任一超過 3 天（或讀不到）紅",
            "latest_trading_day": latest, "files": rows,
            "behind": [r["file"] for r in rows if r["stale_days"] is None or r["stale_days"] > 1]}


def main():
    problems = []
    cal = T.calendar()
    if not cal:
        C.write_json(OUT, {"date": None, "footer": FOOTER}, ["讀不到加權指數資料"], SOURCES)
        return
    d = cal[-1]
    out = {"date": d, "index": index_block(d, problems), "chips": chips_block(d, problems),
           "breadth": breadth_block(cal, problems), "data_health": health_block(cal), "footer": FOOTER}
    C.write_json(OUT, out, problems, SOURCES)
    i, b, h = out["index"] or {}, out["breadth"] or {}, out["data_health"]
    print("market_overview", d, "| TAIEX", i.get("close"), "| above MA20", b.get("above_ma20_pct"), "% | health", h["light"], h["behind"])


if __name__ == "__main__":
    main()
