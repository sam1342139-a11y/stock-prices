"""每天抓追蹤債券的國泰世華「國外債券參考報價」。

輸出 bonds/quotes.json：每檔最新申購價、贖回價、報價日期、參考殖利率、近一年贖回價走勢
（近 92 天每天一點，更早每 5 個交易日一點）。核對幣別、票面利率、到期日，對不上就寫進 problems。
抓不到就寫進 problems，不估算。只放公開報價，不放任何客戶資料。
"""
import datetime, json, os, sys, urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import common as C

BASE = "https://www.cathaybk.com.tw/cathaybk/service/newwealth"


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json;charset=UTF-8", "User-Agent": "Mozilla/5.0"})
    last = None
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(str(last))


def main():
    cfg = C.read_json("bonds/bonds.json", {"bonds": []})
    problems, out = [], []
    try:
        listing = {b["bondsId"]: b for b in post("/search/Search.asmx/BondsSearch", {})["data"]}
    except Exception as e:  # noqa: BLE001
        C.write_json("bonds/quotes.json", {"bonds": []}, ["國泰世華債券報價清單抓不到（%s）" % e], [])
        return
    today = C.tw_today()
    start = (today - datetime.timedelta(days=366)).isoformat()
    for b in cfg["bonds"]:
        x = listing.get(b["id"])
        if not x:
            problems.append("%s：國泰世華報價清單沒有這檔，不確定" % b["id"])
            continue
        if x.get("bondsCcy") != b["cur"] or abs(float(x.get("bondsRate") or 0) - b["rate"]) > 0.0005 or x.get("bondsExdate") != b["mat"]:
            problems.append("%s：幣別／票面利率／到期日跟設定對不上，不採用" % b["id"])
            continue
        rec = {"id": b["id"], "name": x.get("bondsName"), "cur": b["cur"], "rate": b["rate"], "mat": b["mat"],
               "buy": x.get("rfbPrice") or None, "sell": x.get("rfsPrice") or None, "date": x.get("prcDate"),
               "ytm": x.get("rfyPrice"), "hist": []}
        try:
            h = post("/fund/bondservice.asmx/getbondhistorydata", {"bondId": b["id"], "startDate": start, "endDate": today.isoformat()})
            pts = []
            for s in h.get("RfsPriceList") or []:
                ms, v = json.loads(s) if isinstance(s, str) else s
                if v and v > 0:
                    pts.append([datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).date().isoformat(), v])
            cut = (today - datetime.timedelta(days=92)).isoformat()
            rec["hist"] = [p for k, p in enumerate(pts) if p[0] >= cut or k % 5 == 0]
        except Exception as e:  # noqa: BLE001
            problems.append("%s：歷史報價抓不到（%s），只有最新報價" % (b["id"], e))
        if not rec["sell"]:
            problems.append("%s：今天沒有贖回參考報價" % b["id"])
        out.append(rec)
    C.write_json("bonds/quotes.json", {"bonds": out}, problems,
                 ["國泰世華官網 國外債券參考報價 www.cathaybk.com.tw"])
    print("bonds:", [(r["id"], r["date"], r["sell"]) for r in out])
    print("problems:", problems)


if __name__ == "__main__":
    main()
