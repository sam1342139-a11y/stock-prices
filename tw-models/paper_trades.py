"""Trade log for the paper-trading portfolios (tw-models/paper/trades.csv). Logging only: never changes NAV.

The engine works in back-adjusted prices (dividends reinvested through the adjustment), and paper.py re-runs the
whole history every day, so adjusted numbers of old days drift after each ex-dividend date. The log therefore:
  * converts every fill to the REAL traded price (raw open +/- slippage) and real-equivalent shares, which do not
    drift (amount = shares x price is the engine's cash flow);
  * adds a "股利再投入" row on ex-dividend days for held positions: the engine's implicit reinvestment, shown as
    the extra shares bought at the ex-date reference price (no fee, no cash in or out);
  * is append-only: rows already in the file are never rewritten; only dates after the last logged date of each
    portfolio are added, so running twice on the same day adds nothing.
"""
import csv, os
import twdata as T
import models as M

HEADER = ["date", "portfolio", "side", "code", "name", "shares", "price", "amount", "fee", "tax", "reason", "slippage"]
NUM = {"shares", "price", "amount", "fee", "tax", "slippage"}


def name_of(code):
    return M.info(code).get("name") or ("元大台灣50" if code == "0050" else "")


def _cum(s, i):
    """Adjustment multiplier on day i (adjusted = raw x cum)."""
    return s.close_adj[i] / s.close[i] if s.close[i] else 1.0


def rows_from_fills(fills, portfolio, cal):
    """fills: engine fills (chronological). cal: trading days of the run. Returns trade rows (dicts)."""
    if not fills:
        return []
    first = fills[0]["date"]
    by_day = {}
    for f in fills:
        by_day.setdefault(f["date"], []).append(f)
    held = {}   # code -> adjusted shares (engine units)
    rows = []
    for d in cal:
        # 1) ex-dividend / adjustment days for positions held from the previous close
        for code, sh in sorted(held.items()):
            if sh <= 0:
                continue
            s = T.prices(code)
            i = s.idx.get(d)
            if not i:
                continue
            c0, c1 = _cum(s, i - 1), _cum(s, i)
            if abs(c1 - c0) < 1e-12:
                continue
            delta = sh * (c1 - c0)
            px = s.close[i - 1] * c0 / c1          # ex-date reference price (= previous close x factor)
            rows.append(_row(d, portfolio, "buy" if delta > 0 else "sell", code, abs(delta), px, 0.0, 0.0, 0.0,
                             "股利再投入（除權息日按參考價自動再投入，模擬）" if delta > 0 else "權值調整（減資或股數變動）"))
        # 2) fills of the day
        for f in by_day.get(d, []):
            code = f["code"]
            s = T.prices(code)
            i = s.idx.get(d)
            if i is None:                       # delisted: last available close
                i = len(s.dates) - 1
            cum = _cum(s, i)
            shares = f["shares_adj"] * cum
            price = f["px_adj"] / cum
            before = held.get(code, 0.0)
            if d == first:
                reason = "首次建倉"
            elif f["reason"].startswith("下市"):
                reason = f["reason"]
            elif f["side"] == "sell" and (f["frac"] or 0) >= 0.999:
                reason = "每季換股：移出"
            elif f["side"] == "buy" and before <= 0:
                reason = "每季換股：新進"
            else:
                reason = "七三再平衡" if portfolio == "core_satellite" else "每季再平衡（等權）"
            rows.append(_row(d, portfolio, f["side"], code, shares, price, f["amount"], f["fee"], f["tax"], reason, f["slippage"]))
            held[code] = before + (f["shares_adj"] if f["side"] == "buy" else -f["shares_adj"])
            if held[code] <= 1e-9:
                held.pop(code)
    return rows


def _row(d, portfolio, side, code, shares, price, amount, fee, tax, reason, slippage=0.0):
    if not amount:
        amount = shares * price
    return {"date": d, "portfolio": portfolio, "side": side, "code": code, "name": name_of(code),
            "shares": round(shares, 4), "price": round(price, 4), "amount": round(amount, 2), "fee": round(fee, 2),
            "tax": round(tax, 2), "reason": reason, "slippage": round(slippage, 2)}


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        out = []
        for r in csv.DictReader(f):
            out.append({k: (float(v) if k in NUM and v != "" else v) for k, v in r.items()})
        return out


def append(path, new_rows):
    """Add rows dated after each portfolio's last logged date; existing rows are kept as they are.
    Returns (all rows, number added)."""
    old = read(path)
    last = {}
    for r in old:
        last[r["portfolio"]] = max(last.get(r["portfolio"], ""), r["date"])
    order = {"core_satellite": 0, "long": 1, "etf_0050": 2}
    add = sorted([r for r in new_rows if r["date"] > last.get(r["portfolio"], "")],
                 key=lambda r: (r["date"], order.get(r["portfolio"], 9)))
    if not old or add:
        rows = old + add
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, HEADER, lineterminator="\n")
            w.writeheader()
            for r in rows:
                w.writerow({k: r[k] for k in HEADER})
        return rows, len(add)
    return old, 0


def recent(rows, n=30):
    """Latest n rows (newest first) for the web page."""
    return sorted(rows, key=lambda r: r["date"], reverse=True)[:n]   # stable: same-day rows keep file order
