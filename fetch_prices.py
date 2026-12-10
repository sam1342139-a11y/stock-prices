import json, os, sys, time, urllib.request, urllib.parse, urllib.error, datetime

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
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_group(symbols):
    # Twelve Data reports rate limits either inside the JSON (code 429) or as a real
    # HTTP 429; connection errors and timeouts also happen. Retry all of them instead
    # of crashing, so latest.json is always written (with problems if still failing).
    last = "unknown error"
    for attempt in range(4):
        if attempt:
            time.sleep(WAIT)
        try:
            data = call_api(symbols)
        except urllib.error.HTTPError as e:
            last = "HTTP %s %s" % (e.code, e.reason)
            continue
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
            for row in d["values"]:
                hist.setdefault(row["datetime"], {})[s] = round(float(row["close"]), 2)
            latest[s] = d["values"][0]["datetime"]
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
