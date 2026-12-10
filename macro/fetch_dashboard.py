"""總經儀表板資料檔：macro/dashboard.json（FCN 網頁「總經」分頁用）。

和 macro/macro.json 分開，不改動 macro.json（晨間總更新與 FCN 監控仍讀 macro.json）。
來源：FRED 免金鑰 CSV（沿用 fetch_macro.fred）＋ Twelve Data 美元兌台幣（有 TWELVEDATA_KEY 才抓）。

每個指標：最新值 value、前一期 prev、變動 change（都是轉換後的數字，小數兩位），以及近 5 年走勢 history。
- transform：level＝原值；yoy＝年增率 %（和去年同月／同季比）；mom_diff＝和上一期的差（非農就業月增，千人）
- history：日資料取每週最後一筆、週／月／季資料原樣；value／prev／change 用完整資料算（日資料就是前一個交易日）
- 某一檔失敗或停更不影響其他指標，原因寫進 problems；查不到填 null，不填 0
"""
import datetime, json, os, sys, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fetch_macro import fred, get  # noqa: E402  (same FRED CSV reader as macro.json)

OUT = os.path.join(HERE, "dashboard.json")
YEARS = 5
STALE_DAYS = {"D": 14, "W": 21, "M": 100, "Q": 200}   # 最新資料日比今天早這麼多天就當作可能停更

# (代碼, 中文名, 單位, 頻率, 轉換)
GROUPS = [
    ("rates", "利率", [
        ("DFF", "聯邦基金有效利率", "%", "D", "level"),
        ("DGS2", "美國 2 年期公債殖利率", "%", "D", "level"),
        ("DGS10", "美國 10 年期公債殖利率", "%", "D", "level"),
        ("T10Y2Y", "10 年減 2 年利差", "百分點", "D", "level"),
        ("MORTGAGE30US", "30 年期房貸利率", "%", "W", "level"),
    ]),
    ("inflation", "通膨", [
        ("CPIAUCSL", "CPI 年增率", "%", "M", "yoy"),
        ("CPILFESL", "核心 CPI 年增率", "%", "M", "yoy"),
        ("PCEPI", "PCE 物價年增率", "%", "M", "yoy"),
        ("PCEPILFE", "核心 PCE 物價年增率", "%", "M", "yoy"),
        ("DNRGRG3M086SBEA", "PCE 能源分項年增率", "%", "M", "yoy"),
        ("DHUTRG3Q086SBEA", "PCE 住房與公用事業分項年增率（季）", "%", "Q", "yoy"),
        ("CUSR0000SAH1", "CPI 住房分項年增率（月）", "%", "M", "yoy"),
        ("T5YIE", "5 年期平衡通膨率", "%", "D", "level"),
    ]),
    ("jobs", "就業", [
        ("UNRATE", "失業率", "%", "M", "level"),
        ("PAYEMS", "非農就業月增", "千人", "M", "mom_diff"),
        ("ICSA", "初領失業救濟金", "千人", "W", "level"),
    ]),
    ("growth", "成長", [
        ("A191RL1Q225SBEA", "實質 GDP 季增年率", "%", "Q", "level"),
        ("RSAFS", "零售銷售年增率", "%", "M", "yoy"),
        ("UMCSENT", "密大消費者信心指數", "點", "M", "level"),
    ]),
    ("market", "市場", [
        ("VIXCLS", "VIX 恐慌指數", "點", "D", "level"),
        ("DCOILWTICO", "WTI 原油", "美元", "D", "level"),
        ("DTWEXBGS", "美元指數（廣義）", "指數", "D", "level"),
        ("BAMLH0A0HYM2", "高收益債利差", "%", "D", "level"),
    ]),
    ("fx", "匯率", [
        ("DEXTAUS", "美元兌台幣（FRED）", "台幣", "D", "level"),
        ("USDTWD", "美元兌台幣（Twelve Data）", "台幣", "W", "level"),
        ("DEXJPUS", "美元兌日圓", "日圓", "D", "level"),
    ]),
]
SCALE = {"ICSA": 1 / 1000}   # 人 -> 千人


def usdtwd_weekly():
    key = os.environ.get("TWELVEDATA_KEY", "").strip()
    if not key:
        raise RuntimeError("沒有 TWELVEDATA_KEY，略過")
    q = urllib.parse.urlencode({"symbol": "USD/TWD", "interval": "1week", "outputsize": 53 * YEARS + 5})
    data = json.loads(get("https://api.twelvedata.com/time_series?" + q,
                          {"Authorization": "apikey " + key, "User-Agent": "stock-prices-bot"}))
    if data.get("status") != "ok":
        raise RuntimeError(data.get("message"))
    return [(v["datetime"][:10], float(v["close"])) for v in reversed(data["values"])]


def transform(rows, how, freq):
    if how == "level":
        return rows
    if how == "mom_diff":
        return [(d, v - rows[i - 1][1]) for i, (d, v) in enumerate(rows) if i > 0]
    # yoy: same month / quarter one year earlier, matched by date so a missing month never shifts the comparison
    by_date = dict(rows)
    out = []
    for d, v in rows:
        base = by_date.get("%04d%s" % (int(d[:4]) - 1, d[4:]))
        if base:
            out.append((d, (v / base - 1) * 100))
    return out


def weekly_last(rows):
    """Daily -> last observation of each ISO week."""
    out = {}
    for d, v in rows:
        y, w, _ = datetime.date.fromisoformat(d).isocalendar()
        out[(y, w)] = (d, v)
    return [out[k] for k in sorted(out)]


def build(code, name, unit, freq, how, today, start):
    rows = usdtwd_weekly() if code == "USDTWD" else fred(code, start)
    if not rows:
        raise RuntimeError("沒有資料（代碼可能不存在或停更）")
    k = SCALE.get(code, 1)
    rows = [(d, v * k) for d, v in rows]
    series = transform(rows, how, freq)
    if not series:
        raise RuntimeError("資料不足，算不出%s" % ("年增率" if how == "yoy" else "變動"))
    return finalize(name, unit, freq, how, series, today, "Twelve Data" if code == "USDTWD" else "FRED",
                    raw_last=rows[-1][0])


def finalize(name, unit, freq, how, series, today, source, raw_last=None):
    """series = [(YYYY-MM-DD, already transformed value)] oldest first -> indicator dict (shared by US and TW)."""
    cut = (today - datetime.timedelta(days=round(365.25 * YEARS))).isoformat()
    hist = [(d, v) for d, v in series if d >= cut]
    if freq == "D":
        hist = weekly_last(hist)
    r2 = lambda x: None if x is None else round(x, 2)
    date, value = series[-1]
    prev = series[-2][1] if len(series) > 1 else None
    item = {"name": name, "unit": unit, "freq": freq, "transform": how, "source": source,
            "date": date, "value": r2(value), "prev": r2(prev),
            "change": r2(value - prev) if prev is not None else None,
            "history": [[d, r2(v)] for d, v in hist]}
    if hist and hist[0][0] > (datetime.date.fromisoformat(cut) + datetime.timedelta(days=120)).isoformat():
        item["note"] = "資料來源只提供到 %s 起，走勢不足 %d 年" % (hist[0][0], YEARS)
    if raw_last and raw_last > date:   # newest raw figure exists but its change could not be computed (e.g. base month missing)
        item["problem"] = "最新一期 %s 算不出%s（比較基期在來源沒有資料），value 是 %s 的數字" % (
            raw_last, "年增率" if how == "yoy" else "變動", date)
    return item


def main():
    today = datetime.date.today()
    start = (today - datetime.timedelta(days=round(365.25 * (YEARS + 1)) + 31)).isoformat()  # extra year for yoy
    indicators, problems, groups = {}, [], []
    for key, gname, items in GROUPS:
        groups.append({"key": key, "name": gname, "region": "US", "items": [c for c, *_ in items]})
        for code, name, unit, freq, how in items:
            try:
                item = build(code, name, unit, freq, how, today, start)
                if item.get("problem"):
                    problems.append("%s（%s）%s" % (code, name, item.pop("problem")))
                age = (today - datetime.date.fromisoformat(item["date"])).days
                if age > STALE_DAYS[freq]:
                    problems.append("%s（%s）最新資料是 %s，已 %d 天沒更新，請確認是否停更" % (code, name, item["date"], age))
            except Exception as e:
                item = {"name": name, "unit": unit, "freq": freq, "transform": how, "date": None, "value": None,
                        "prev": None, "change": None, "history": []}
                problems.append("%s（%s）：%s" % (code, name, e))
            indicators[code] = item
    # Taiwan indicators (region TW): appended after the US groups, US codes / groups / order unchanged
    try:
        from fetch_dashboard_tw import taiwan
        tw_groups, tw_items, tw_problems, tw_sources = taiwan(today)
    except Exception as e:   # never let Taiwan break the US part
        tw_groups, tw_items, tw_problems, tw_sources = [], {}, ["台灣指標整體失敗：%s" % e], []
    groups += tw_groups
    indicators.update(tw_items)
    problems += tw_problems
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    result = {"generated_at_utc": now, "fetched_at_utc": now, "problems": problems,
              "sources": ["FRED（美國聯準會聖路易分行資料庫）https://fred.stlouisfed.org/",
                          "Twelve Data（USD/TWD 週收盤）https://api.twelvedata.com/time_series"] + tw_sources,
              "groups": groups, "indicators": indicators}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    ok = sum(1 for v in indicators.values() if v["value"] is not None)
    print("dashboard: %d/%d indicators, %d KB, problems=%s" % (ok, len(indicators), os.path.getsize(OUT) // 1024, problems))
    if ok == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
