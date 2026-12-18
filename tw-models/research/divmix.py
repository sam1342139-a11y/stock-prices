"""Research: high-dividend ETFs + two large caps, with ETF cash dividends reinvested into the large caps.

RESEARCH ONLY, generic strategy test on public market data. Does not touch tw-models/config.json, latest/, paper/,
any schedule or pending_orders, and writes no file into the repository: the report is printed to the job log.

Rules (fixed before running):
  - 1,000,000 NTD split equally across 00878, 00919, 0056, 2330, 2454 on the first day all five have prices
    (00919 listed in Oct 2022), bought at that day's open (fractional shares, commission 0.1425% x 0.6).
  - every cash dividend received (from all five) is reinvested 50/50 into 2330 and 2454 at the open of the first
    trading day >= ex-date + 30 calendar days (approximate payment date).
  - no selling, no rebalancing. Comparison: 0050 bought on the same day, dividends reinvested (adjusted prices).
Output: final value, CAGR, max drawdown, yearly returns, dividends received per year (and per month on average).
"""
import datetime, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
TW = os.path.dirname(HERE)
sys.path.insert(0, TW)
sys.path.insert(1, os.path.join(os.path.dirname(TW), "lib"))
import twdata as T
import fetch_history as H

CODES = ["00878", "00919", "0056", "2330", "2454"]
BUY = ["2330", "2454"]
PROBLEMS = []
CAP = 1_000_000.0
COMM = 0.001425 * 0.6


def ensure(code, end):
    if T.prices(code).dates and T.dividends(code):
        return
    try:
        hdr, rows = H.get_prices(code, end)
        H.write_gz(os.path.join(T.DATA, "prices", code + ".csv.gz"), hdr, rows)
        hdr, rows = H.get_dividends(code, end)
        H.write_gz(os.path.join(T.DATA, "dividends", code + ".csv.gz"), hdr, rows)
        T.prices.cache_clear()
        T.dividend_factors.cache_clear()
    except Exception as e:
        PROBLEMS.append("%s 資料抓不到（%s）" % (code, e))


def main():
    cal = T.calendar()
    end = cal[-1]
    for c in CODES + ["0050"]:
        ensure(c, end)
    S = {c: T.prices(c) for c in CODES + ["0050"]}
    start = max(S[c].dates[0] for c in CODES)
    days = [d for d in cal if d >= start]
    # raw (unadjusted) open/close
    def px(c, d, f):
        s = S[c]
        i = s.idx.get(d)
        return None if i is None else getattr(s, f)[i]
    sh = {c: 0.0 for c in CODES}
    for c in CODES:
        sh[c] = CAP / len(CODES) * (1 - COMM) / px(c, start, "open")
    divs = []  # (pay_on, amount, from_code, ex_date)
    for c in CODES:
        for r in T.dividends(c):
            k = r["kind"] or ""
            if r["ex_date"] > start and not ("權" in k and "息" not in k):  # ETFs: cash only (kind may be blank)
                try:
                    amt = float(r["amount"] or 0)
                except ValueError:
                    continue
                pay = (datetime.date.fromisoformat(r["ex_date"]) + datetime.timedelta(days=30)).isoformat()
                divs.append([r["ex_date"], pay, c, amt])
    divs.sort()
    for c in CODES:
        ev = [(x[0], x[3]) for x in divs if x[2] == c]
        print("dividends %s: %d events %s kinds %s" % (c, len(ev), ev[-4:], sorted({r["kind"] for r in T.dividends(c)})), flush=True)
    got_by_year, pending, cash = {}, [], 0.0
    nav = []
    di = 0
    for d in days:
        # ex-date: entitlement fixed by shares held the day before
        while di < len(divs) and divs[di][0] <= d:
            ex, pay, c, amt = divs[di]
            cashv = sh[c] * amt
            pending.append((pay, cashv))
            got_by_year[ex[:4]] = got_by_year.get(ex[:4], 0) + cashv
            di += 1
        due = sum(v for p, v in pending if p <= d)
        if due:
            pending = [(p, v) for p, v in pending if p > d]
            for c in BUY:
                o = px(c, d, "open")
                sh[c] += due / 2 * (1 - COMM) / o
        v = sum(sh[c] * (px(c, d, "close") or 0) for c in CODES) + sum(v for _, v in pending)
        nav.append((d, v))
    s5 = S["0050"]
    i0 = s5.idx[start]
    b0 = CAP * (1 - COMM) / s5.open_adj[i0]
    bench = [(d, b0 * s5.close_adj[s5.idx[d]]) for d in days if d in s5.idx]
    def stats(curve):
        yrs = (len(curve) - 1) / 252.0
        fin = curve[-1][1]
        peak, mdd = curve[0][1], 0.0
        for _, v in curve:
            peak = max(peak, v); mdd = min(mdd, v / peak - 1)
        yearly, prev = {}, CAP
        for k, (d, v) in enumerate(curve):
            if k == len(curve) - 1 or curve[k + 1][0][:4] != d[:4]:
                yearly[d[:4]] = (v / prev - 1) * 100; prev = v
        return fin, ((fin / CAP) ** (1 / yrs) - 1) * 100, mdd * 100, yearly
    a, b = stats(nav), stats(bench)
    yrs = (len(days) - 1) / 252.0
    L = ["期間：%s ～ %s（約 %.1f 年；00919 上市後才有共同資料）" % (start, end, yrs),
         "| 組合 | 期末（100 萬起） | 年化 | 最大跌幅 |", "|---|---|---|---|",
         "| 高股息3檔＋台積電＋聯發科（配息買台積電/聯發科） | %s | %.2f%% | %.2f%% |" % (format(round(a[0]), ","), a[1], a[2]),
         "| 0050（配息再投入） | %s | %.2f%% | %.2f%% |" % (format(round(b[0]), ","), b[1], b[2]),
         "", "| 年 | 組合 | 0050 | 領到配息（全部五檔） | 每月平均 |", "|---|---|---|---|---|"]
    for y in sorted(a[3]):
        g = got_by_year.get(y, 0)
        L.append("| %s | %.2f%% | %.2f%% | %s | %s |" % (y, a[3][y], b[3].get(y, 0), format(round(g), ","), format(round(g / 12), ",")))
    L.append("")
    L.append("期末持股市值占比：" + "、".join("%s %.0f%%" % (c, sh[c] * px(c, end, "close") / sum(sh[x] * px(x, end, "close") for x in CODES) * 100) for c in CODES))
    L.append("problems: " + ("none" if not PROBLEMS else "; ".join(PROBLEMS)))
    print("\n===== RESULT =====\n" + "\n".join(L) + "\n===== END =====", flush=True)


if __name__ == "__main__":
    main()
