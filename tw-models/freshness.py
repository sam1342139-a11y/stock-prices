"""Add stale_days to the Taiwan model outputs: how many trading days each file's date is behind the latest
Taiwan trading day in the data. More than 3 -> a "資料過舊" entry in that file's problems (the FCN page shows
problems as a yellow warning); normal situations never go into problems.

Runs at the end of every update-tw-models run (also when a step failed or the data checks kept the old files),
so a list that stops updating is flagged even if the rest of the run worked.
tw-models/latest/after_market.json is deliberately not touched (the morning routine reads its format as is).

Usage: python3 tw-models/freshness.py
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.join(ROOT, "tw-models"))
import twdata as T

FILES = ["tw-models/latest/swing.json", "tw-models/latest/long.json", "tw-models/latest/core_satellite.json",
         "tw-models/latest/regime_tw.json", "tw-models/paper/latest.json"]
MAX_STALE = 3
TAG = "資料過舊"


def stale_days(cal, date):
    return len([x for x in cal if x > date])


def main():
    cal = T.calendar()
    latest = cal[-1]
    for rel in FILES:
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            continue
        d = json.load(open(path, encoding="utf-8"))
        date = d.get("date")
        if not date:
            continue
        n = stale_days(cal, date)
        probs = [p for p in d.get("problems", []) if not str(p).startswith(TAG)]
        if n > MAX_STALE:
            probs.append("%s：資料日 %s，最新台股交易日 %s，落後 %d 個交易日" % (TAG, date, latest, n))
        d["problems"] = probs
        d["stale_days"] = n
        d["latest_trading_day"] = latest
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        print(rel, date, "stale_days=%d" % n)


if __name__ == "__main__":
    main()
