"""Sinopac Shioaji API test in SIMULATION mode (no real money): one login, then one stock order.

Required by Sinopac before API trading: log in with simulation=True and place one order.
Reads SHIOAJI_API_KEY / SHIOAJI_SECRET_KEY from the environment (GitHub Secrets). The repository is public and so
are its Actions logs: the keys, account numbers and any library output are never printed; only the order status.
Test window: weekdays 08:00-18:00 Taiwan time (after 18:00 Sinopac accepts Taiwan IPs only; GitHub runs abroad).
"""
import contextlib, datetime, io, os, sys, time

TW = datetime.timezone(datetime.timedelta(hours=8))


def restore(saved, null):
    if null is None:
        return
    sys.stdout.flush(); sys.stderr.flush()
    os.dup2(saved[0], 1); os.dup2(saved[1], 2)
    os.close(null)


def main():
    now = datetime.datetime.now(TW)
    if now.weekday() >= 5 or not (8 <= now.hour < 18):
        print("現在是台灣時間 %s，不在測試時段（平日 08:00～18:00），沒有執行。" % now.strftime("%m/%d %H:%M"))
        sys.exit(1)
    key, secret = os.environ.get("SHIOAJI_API_KEY", "").strip(), os.environ.get("SHIOAJI_SECRET_KEY", "").strip()
    if not key or not secret:
        print("找不到 SHIOAJI_API_KEY 或 SHIOAJI_SECRET_KEY（請到 GitHub Secrets 新增）。")
        sys.exit(1)
    os.environ.setdefault("SJ_LOG_PATH", "none")   # no shioaji.log file
    quiet = io.StringIO()
    step = "載入套件"
    sys.stdout.flush(); sys.stderr.flush()
    saved = os.dup(1), os.dup(2)              # native (Rust/C) code writes to fd 1/2 directly: silence those too
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1); os.dup2(null, 2)
    try:
        with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
            import shioaji as sj
            step = "登入（模擬模式）"
            api = sj.Shioaji(simulation=True)
            api.login(api_key=key, secret_key=secret)
            time.sleep(2)   # Sinopac asks for at least 1 second between login and the order
            step = "下載商品檔"
            api.fetch_contracts(contract_download=True)
            step = "下單（模擬模式）"
            contract = api.Contracts.Stocks["2890"]
            K = lambda n: getattr(sj, n, None) or getattr(sj.constant, n)   # sj.X since 1.3; sj.constant.X before
            order = api.Order(price=contract.reference, quantity=1,
                              action=K("Action").Buy,
                              price_type=K("StockPriceType").LMT,
                              order_type=K("OrderType").ROD,
                              order_lot=K("StockOrderLot").Common,
                              account=api.stock_account)
            trade = api.place_order(contract, order)
            time.sleep(1)
            status = trade.status.status
            try:
                api.logout()
            except Exception:
                pass
    except Exception as e:
        restore(saved, null)
        print("%s失敗（%s）。為了不洩漏帳號資料，詳細訊息不顯示。" % (step, type(e).__name__))
        sys.exit(1)
    restore(saved, null)
    name = getattr(status, "value", None) or str(status).split(".")[-1]
    print("shioaji %s｜模擬下單：買 2890 一張（限價、ROD、整股）｜委託狀態：%s" % (getattr(sj, "__version__", "?"), name))
    if name not in ("PendingSubmit", "Submitted", "PreSubmitted", "Filled"):
        sys.exit(1)


if __name__ == "__main__":
    main()
