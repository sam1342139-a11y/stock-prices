import json, os, sys, time, urllib.error, urllib.request, urllib.parse, datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
from common import us_bar_final

SYMBOLS = ["AAPL","AMAT","AMD","ARM","ASML","ASX","AVGO",
           "AMZN","CRWD","GOOG","INTC","KLAC","LITE","MSFT",
           "MU","NVDA","SNDK","SOXX","SPCX","SPY","TSLA",
           "TSM","ENTG","NBIS","BE","SOXL"]
GROUP = 7
WAIT = 65
KEY = os.environ.get("TWELVEDATA_KEY", "").strip()


def call_api(symbols):
    q = urllib.parse.urlencode({"symbol": ",".join(symbols), "interval": "1day",
                                "outputsize": 10, "apikey": KEY})
    try:
        with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:  # rate limit sent as an HTTP status (not in the JSON body): let fetch_group wait and retry
            return {"status": "error", "code": 429, "message": "Too Many Requests"}
        raise


def fetch_group(symbols):
    # rate limits (429 in the JSON or as HTTP status) and connection errors / timeouts are retried;
    # if a group still fails, main() records it in problems and latest.json is still written
    last = "rate limited"
    for attempt in range(4):
        if attempt:
            time.sleep(WAIT)
        try:
            data = call_api(symbols)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last = "%s: %s" % (type(e).__name__, e)
            continue
        if isinstance(data, dict) and data.get("status") == "error" and data.get("code") == 429:
            last = "rate limited"
            continue
        return data
    return {"status": "error", "message": last}


def main():
    if not KEY:
        print("missing TWELVEDATA_KEY")
        sys.exit(1)
    groups = [SYMBOLS[i:i + GROUP] for i in range(0, len(SYMBOLS), GROUP)]
    hist, problems, latest = {}, [], {}
    for gi, g in enumerate(groups):
        if gi:
            time.sleep(WAIT)
        data = fetch_group(g)
        if data.get("status") == "error":
            problems.append("group failed %s: %s" % (",".join(g), data.get("message")))
            continue
        for s in g:
            d = data.get(s)
            if not d or d.get("status") != "ok" or not d.get("values"):
                problems.append("%s no data" % s)
                continue
            # drop today's bar while the US session is still open (a late run would store an intraday price)
            rows = [r for r in d["values"] if us_bar_final(r["datetime"])]
            if not rows:
                problems.append("%s no finished daily bar" % s)
                continue
            for row in rows:
                hist.setdefault(row["datetime"], {})[s] = round(float(row["close"]), 2)
            latest[s] = rows[0]["datetime"]
    asof = max(latest.values()) if latest else None
    for s in SYMBOLS:
        if s in latest and latest[s] != asof:
            problems.append("%s latest date %s differs from %s" % (s, latest[s], asof))
    complete = (not problems) and asof is not None and len(latest) == len(SYMBOLS)
    out = {
        "complete": complete,
        "asof": asof,
        "fetched_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
        "problems": problems,
        "prices": hist.get(asof, {}) if complete else {},
        "history": {d: hist[d] for d in sorted(hist) if len(hist[d]) == len(SYMBOLS)},
    }
    with open("latest.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("complete=%s asof=%s problems=%s" % (complete, asof, problems))
    if not complete:
        sys.exit(1)


if __name__ == "__main__":
    main()
