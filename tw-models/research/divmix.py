"""Research: high-dividend ETFs + two large caps, with ETF cash dividends reinvested into the large caps.

RESEARCH ONLY, generic strategy test on public market data. Does not touch tw-models/config.json, latest/, paper/,
any schedule or pending_orders, and writes no file into the repository: the report is printed to the job log.

Rules (fixed before running):
  - 1,000,000 NTD split equally across 00878, 00919, 0056, 2330, 2454 on the first day all five have prices
    (00919 listed in Oct 2022), bought at that day's open (fractional shares, commission 0.1425% x 0.6).
  - every cash dividend received (from all five) is reinvested 50/50 into 2330 and 2454 at the open of the first
    trading day >= the actual payment date (FinMind TaiwanStockDividend; ex-date + 30 days if missing).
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
    divs = []  # [ex_date, pay_on, code, cash per share] from FinMind TaiwanStockDividend (covers ETFs)
    for c in CODES:
        try:
            rows = H.fm("TaiwanStockDividend", data_id=c, start_date="2022-01-01", end_date=end)
        except Exception as e:
            PROBLEMS.append("%s 配息資料抓不到（%s）" % (c, e))
            continue
        for r in rows:
            ex = r.get("CashExDividendTradingDate") or ""
            amt = float(r.get("CashEarningsDistribution") or 0) + float(r.get("CashStatutorySurplus") or 0)
            if not ex or amt <= 0 or ex <= start or ex > end:
                continue
            pay = r.get("CashDividendPaymentDate") or (datetime.date.fromisoformat(ex) + datetime.timedelta(days=30)).isoformat()
            divs.append([ex, pay, c, amt])
    divs.sort()
    for c in CODES:
        ev = [(x[0], x[3]) for x in divs if x[2] == c]
        print("dividends %s: %d events %s " % (c, len(ev), ev[-4:]), flush=True)
    s5 = S["0050"]

    import bisect

    def p50(d, f):  # 0050 adjusted price on d, or the last one before (0050 was suspended for its 2025 split)
        k = bisect.bisect_right(s5.dates, d) - 1
        return getattr(s5, f)[k]

    def simulate(thr):
        """thr: if 2330+2454 > thr of total value when a dividend is paid, that payment buys 0050 instead (None = never).
        0050 bought this way is tracked with adjusted prices (its own dividends reinvested in 0050, not counted as cash)."""
        sh = {c: CAP / len(CODES) * (1 - COMM) / px(c, start, "open") for c in CODES}
        u50 = 0.0  # 0050 units in adjusted-price terms
        got_by_year, got_by_month, pending, nav, di = {}, {}, [], [], 0
        for d in days:
            while di < len(divs) and divs[di][0] <= d:
                ex, pay, c, amt = divs[di]
                cashv = sh[c] * amt
                pending.append((pay, cashv))
                got_by_year[ex[:4]] = got_by_year.get(ex[:4], 0) + cashv
                di += 1
            due = sum(v for p, v in pending if p <= d)
            if due:
                pending = [(p, v) for p, v in pending if p > d]
                big = sum(sh[c] * px(c, d, "open") for c in BUY)
                tot = sum(sh[c] * px(c, d, "open") for c in CODES) + u50 * p50(d, "open_adj")
                if thr is not None and big / tot > thr:
                    u50 += due * (1 - COMM) / p50(d, "open_adj")
                else:
                    for c in BUY:
                        sh[c] += due / 2 * (1 - COMM) / px(c, d, "open")
            v = sum(sh[c] * (px(c, d, "close") or 0) for c in CODES) + u50 * p50(d, "close_adj") + sum(v for _, v in pending)
            nav.append((d, v))
        endv = {c: sh[c] * px(c, end, "close") for c in CODES}
        endv["0050"] = u50 * p50(end, "close_adj")
        tot = sum(endv.values())
        return nav, got_by_year, sum(endv[c] for c in BUY) / tot * 100, endv["0050"] / tot * 100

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
    b = stats(bench)
    yrs = (len(days) - 1) / 252.0
    L = ["期間：%s ～ %s（約 %.1f 年；00919 上市後才有共同資料）；每 100 萬起算" % (start, end, yrs),
         "| 版本 | 期末 | 年化 | 最大跌幅 | 期末台積電+聯發科占比 | 期末0050占比 | 2026 年配息（五檔） | 2026 月均 |", "|---|---|---|---|---|---|---|---|"]
    for thr in (None, 0.5, 0.6, 0.7):
        nav, gy, big, share50 = simulate(thr)
        a = stats(nav)
        g = gy.get("2026", 0)
        L.append("| %s | %s | %.2f%% | %.2f%% | %.0f%% | %.0f%% | %s | %s |" % ("不設門檻" if thr is None else "門檻 %.0f%%" % (thr * 100),
                 format(round(a[0]), ","), a[1], a[2], big, share50, format(round(g), ","), format(round(g / 12), ",")))
        print("yearly", thr, {y: round(x, 1) for y, x in a[3].items()}, flush=True)
    L.append("| 全買 0050（配息再投入） | %s | %.2f%% | %.2f%% | | 100%% | | |" % (format(round(b[0]), ","), b[1], b[2]))
    print("yearly 0050", {y: round(x, 1) for y, x in b[3].items()}, flush=True)
    L.append("problems: " + ("none" if not PROBLEMS else "; ".join(PROBLEMS)))
    print("\n===== RESULT =====\n" + "\n".join(L) + "\n===== END =====", flush=True)


if __name__ == "__main__":
    main()
