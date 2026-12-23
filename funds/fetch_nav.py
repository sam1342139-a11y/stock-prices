"""每天抓追蹤基金的每日淨值（投信官網）。

輸出：
- funds/history/<代碼>.csv：完整每日淨值（date, nav）
- funds/nav.json：每檔最新淨值、單日 / 近一個月 / 近三個月漲跌、近一年走勢、
  配息（國泰世華基金頁「近期配息紀錄」；推算年化配息率 = 當期配息率 × 每年次數，是推算值）
抓不到就寫進 problems，不估算。只放公開的基金淨值，不放任何客戶資料。
"""
import datetime, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import common as C

BR_URL = "https://www.blackrock.com/tw/products/{id}/fund/1535604550309.ajax?fileType=xls&fileName={file}&dataType=fund"


def blackrock_history(f):
    """貝萊德台灣官網的基金資料下載檔（Excel XML），讀「歷史淨值」工作表。"""
    t = C.http_get(BR_URL.format(id=f["blackrock_id"], file=f["blackrock_file"]))
    if f["isin"] not in t:
        raise RuntimeError("下載檔裡找不到 ISIN %s，可能網址對到別的基金" % f["isin"])
    i = t.find('ss:Name="歷史淨值"')
    if i < 0:
        raise RuntimeError("下載檔沒有「歷史淨值」工作表")
    sheet = t[i:t.find("</ss:Worksheet>", i)]
    out = {}
    for row in re.findall(r"<ss:Row>(.*?)</ss:Row>", sheet, re.S):
        cells = re.findall(r"<ss:Data[^>]*>(.*?)</ss:Data>", row, re.S)
        m = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", cells[0]) if cells else None
        if not m or len(cells) < 2:
            continue
        nav = float(cells[1].replace(",", ""))
        if nav > 0:
            out["%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))] = nav
    if not out:
        raise RuntimeError("「歷史淨值」工作表是空的")
    return out


CB_URL = "https://www.cathaybk.com.tw/cathaybk/personal/investment/fund/details/?fundid={code}"


_CB_PAGES = {}


def cathaybk_page(code):
    if code not in _CB_PAGES:
        _CB_PAGES[code] = C.http_get(CB_URL.format(code=code))
    return _CB_PAGES[code]


PER_YEAR = {"月配": 12, "季配": 4, "半年配": 2, "年配": 1}


def cathaybk_dividends(f):
    """國泰世華基金頁的「配息頻率」與「近期配息紀錄」（除息日、每單位配息、當期配息率）。
    回傳要加進 nav.json 的欄位；頁面沒有配息紀錄就是不配息。"""
    import html as H
    t = cathaybk_page(f["code"])
    if f["isin"] not in t:
        raise RuntimeError("國泰世華基金頁找不到 ISIN %s" % f["isin"])
    s = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S)
    s = re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", s)))
    m = re.search(r"配息頻率 (\S+)", s)
    freq = m.group(1) if m else None
    i = s.find("近期配息紀錄")
    recs = re.findall(r"(\d{4})/(\d\d)/(\d\d) (\d{4})/(\d\d)/(\d\d) ([\d.]+) ([\d.]+)%", s[i:i + 4000]) if i >= 0 else []
    recs = [("%s-%s-%s" % r[3:6], float(r[6]), float(r[7])) for r in recs]
    year = str(C.tw_today().year)
    recent = recs and recs[0][0] >= (C.tw_today() - datetime.timedelta(days=400)).isoformat()
    if freq not in PER_YEAR or not recent:
        return {"div_freq": "不配息"}
    n = PER_YEAR[freq]
    ytd = [r for r in recs if r[0].startswith(year)]
    return {
        "div_freq": freq,
        "div_last_exdate": recs[0][0],
        "div_last_amount": recs[0][1],
        "div_last_rate_pct": recs[0][2],
        "div_annualized_est_pct": round(recs[0][2] * n, 2),
        "div_ytd_count": len(ytd),
        "div_ytd_avg_annualized_est_pct": round(sum(r[2] for r in ytd) / len(ytd) * n, 2) if ytd else None,
        "div_history": [list(r) for r in recs[:24]],
    }


def cathaybk_history(f):
    """國泰世華官網基金明細頁：頁面內嵌近 3 個月每日淨值（Nav3M），先核對 ISIN。"""
    t = cathaybk_page(f["code"])
    if f["isin"] not in t:
        raise RuntimeError("國泰世華基金頁找不到 ISIN %s，可能代碼對到別的基金" % f["isin"])
    m = re.search(r"var Nav3M\s*=\s*(\[.*?\]);", t, re.S)
    if not m:
        raise RuntimeError("國泰世華基金頁沒有淨值資料（Nav3M）")
    import json
    series = [s for s in json.loads(m.group(1)) if s.get("id") == f["code"]]
    if not series:
        raise RuntimeError("國泰世華基金頁的淨值資料不是這檔基金")
    out = {}
    for ms, nav in series[0]["data"]:
        if nav and nav > 0:
            d = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).date()
            out[d.isoformat()] = float(nav)
    if not out:
        raise RuntimeError("國泰世華基金頁的淨值資料是空的")
    return out


def pct(a, b):
    return round((a / b - 1) * 100, 2) if b else None


def nav_on_or_before(hist, day):
    """hist 為依日期排序的 [(date, nav)]；回傳 day 當天或之前最近一筆。"""
    best = None
    for d, v in hist:
        if d <= day:
            best = (d, v)
        else:
            break
    return best


def main():
    cfg = C.read_json("funds/funds.json", {"funds": []})
    problems, sources, funds = [], [], []
    for f in cfg["funds"]:
        rec = {k: f[k] for k in ("code", "isin", "name", "currency", "group")}
        rec["held"] = f.get("group") == "holding" or bool(f.get("held"))
        rec["core"] = f.get("group") == "core" or bool(f.get("core"))
        old = {r["date"]: float(r["nav"]) for r in C.read_csv("funds/history/%s.csv" % f["code"])}
        try:
            if f["source"] == "blackrock_tw":
                new = blackrock_history(f)
                rec["source"] = "貝萊德台灣官網 歷史淨值下載檔"
                sources.append("貝萊德台灣官網 www.blackrock.com/tw（%s）" % f["code"])
            elif f["source"] == "cathaybk":
                new = cathaybk_history(f)
                rec["source"] = "國泰世華官網基金頁（近 3 個月每日淨值）"
                sources.append("國泰世華官網基金頁 www.cathaybk.com.tw（%s）" % f["code"])
            else:
                raise RuntimeError("淨值來源還沒決定，不確定")
        except Exception as e:
            problems.append("%s %s：抓不到淨值（%s）" % (f["code"], f["name"], e))
            new = {}
        merged = dict(old)
        merged.update(new)
        hist = sorted(merged.items())
        if new or hist:
            C.write_csv("funds/history/%s.csv" % f["code"], ["date", "nav"], [[d, v] for d, v in hist])
        if not hist:
            rec.update(latest_nav=None, latest_date=None)
            funds.append(rec)
            continue
        last_d, last_v = hist[-1]
        if not new and hist:
            problems.append("%s：今天沒抓到，顯示的是 %s 的舊淨值" % (f["code"], last_d))
        age = (C.tw_today() - datetime.date.fromisoformat(last_d)).days
        if age > 5:
            problems.append("%s：最新淨值是 %s，已經 %d 天沒更新" % (f["code"], last_d, age))
        ld = datetime.date.fromisoformat(last_d)
        rec.update(latest_nav=last_v, latest_date=last_d)
        rec["chg_1d_pct"] = pct(last_v, hist[-2][1]) if len(hist) > 1 else None
        rec["prev_date"] = hist[-2][0] if len(hist) > 1 else None
        for key, days in (("chg_1m_pct", 30), ("chg_3m_pct", 91), ("chg_1y_pct", 365)):
            b = nav_on_or_before(hist, (ld - datetime.timedelta(days=days)).isoformat())
            rec[key] = pct(last_v, b[1]) if b else None
        start = (ld - datetime.timedelta(days=365)).isoformat()
        rec["history_1y"] = [[d, v] for d, v in hist if d >= start]
        try:
            rec.update(cathaybk_dividends(f))
        except Exception as e:
            problems.append("%s：配息資料抓不到（%s），配息欄位不確定" % (f["code"], e))
        funds.append(rec)
    C.write_json("funds/nav.json", {"funds": funds}, problems, sources)
    print("funds:", [(r["code"], r.get("latest_date"), r.get("latest_nav")) for r in funds])
    print("problems:", problems)


if __name__ == "__main__":
    main()
