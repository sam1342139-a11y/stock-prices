"""FCN morning helper: split conversion table -> fcn/split_adjust.json.

Reads fcn/splits.json (permanent split record) and fcn/prices_checked.json (raw / adjusted history per split),
and writes one lookup per split: for every date before the split, the old (pre-split) price and the new
(split-adjusted) price, so the morning run can replace old prices by table lookup instead of judging by itself.
Nothing here changes any existing file (latest.json, prices_checked.json, splits.json keep their format and paths).
If a split has no history this run (e.g. Twelve Data failed), the previous table in split_adjust.json is kept.
"""
import datetime, json, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "fcn", "split_adjust.json")


def load(rel):
    try:
        return json.load(open(os.path.join(ROOT, rel), encoding="utf-8"))
    except Exception:
        return {}


def main():
    record = load("fcn/splits.json").get("splits", [])
    checked = load("fcn/prices_checked.json")
    hist = {s["ticker"]: s for s in checked.get("splits", [])}
    prev = {s["ticker"] + s["effective_date"]: s for s in load("fcn/split_adjust.json").get("splits", [])}
    problems, out = [], []
    for s in record:
        t, eff, last = s["ticker"], s["effective_date"], s["last_date_before"]
        factor = float(s["factor"])
        h = hist.get(t) if hist.get(t, {}).get("effective_date") == eff else None
        table = None
        if h and h.get("raw_history") and h.get("adjusted_history"):
            raw, adj = h["raw_history"], h["adjusted_history"]
            table = {d: {"old": raw[d], "new": adj[d]} for d in sorted(raw) if d in adj and d <= last}
            bad = [d for d, v in table.items() if v["old"] and abs(v["old"] / v["new"] / factor - 1) > 0.02]
            if bad:
                problems.append("%s 有 %d 天『舊價÷新價』和拆股比例 %s 差超過 2%%（例 %s），請勿直接套用" % (t, len(bad), s["ratio"], bad[0]))
        elif prev.get(t + eff):
            table = prev[t + eff].get("old_to_new")
            problems.append("%s 這次沒有還原歷史，沿用上次的對照表" % t)
        else:
            problems.append("%s 沒有還原歷史可用，只能用 multiplier 自行換算" % t)
        out.append({"ticker": t, "ratio": s["ratio"], "factor": factor, "multiplier": round(1 / factor, 6),
                    "effective_date": eff, "last_date_before": last,
                    "rule": "日期 <= last_date_before 的舊價，乘以 multiplier 就是還原後價格；日期 >= effective_date 的價格不用換",
                    "table_from": min(table) if table else None, "old_to_new": table})
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    res = {"generated_at_utc": now, "problems": problems,
           "sources": ["fcn/splits.json（拆合股永久紀錄）", "fcn/prices_checked.json（Twelve Data 原始價與還原價）"],
           "status": "ok" if record and not any("沒有還原歷史可用" in p for p in problems) else "partial",
           "usage": "晨間：本地歷史裡該代號、日期 <= last_date_before 的價格若等於 old，就換成 new（table_from 之前的日期用 multiplier 換算）；"
                    "已經是 new 或日期 >= effective_date 的不用動。status 不是 ok 時，該代號照舊標註『拆股、歷史價未還原』。",
           "splits": out}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("split_adjust:", res["status"], [(s["ticker"], len(s["old_to_new"] or {})) for s in out], problems)


if __name__ == "__main__":
    main()
