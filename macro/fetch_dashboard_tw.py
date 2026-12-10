"""總經儀表板：台灣指標（region TW），由 fetch_dashboard.py 呼叫，輸出併入同一個 macro/dashboard.json。

來源（都是官方公開資料，免金鑰；加權指數與外資買賣超用 FinMind，FINMIND_TOKEN）：
- 主計總處 ws.dgbas.gov.tw（XML）：CPI、核心 CPI（不含蔬果及能源）年增率、失業率、經濟成長率（季）
- 中央銀行 www.cbc.gov.tw（CSV）：重貼現率、十年期政府公債次級市場利率（月）、五大銀行一年期定存固定利率、M1B／M2 年增率（日平均數）
- 國發會 ws.ndc.gov.tw：景氣對策信號（分數＋燈號）、製造業 PMI
- 財政部 web02.mof.gov.tw：出口總值（美元）→ 年增率
- 經濟部 service.moea.gov.tw：外銷訂單金額（美元）→ 年增率（網站很慢，給較長的等待時間）
- FinMind：加權指數（TAIEX）、外資買賣超（億元）
新台幣匯率不重抓，台灣的匯率組直接引用美國那邊的 DEXTAUS、USDTWD。
某一項失敗只寫進 problems，其他照出；查不到填 null，不估算。
"""
import csv, datetime, io, json, os, re, time, urllib.parse, urllib.request, zipfile, xml.etree.ElementTree as ET

from fetch_dashboard import finalize, transform, YEARS, STALE_DAYS

UA = {"User-Agent": "Mozilla/5.0 (stock-prices-bot)"}
DGBAS = "https://ws.dgbas.gov.tw/001/Upload/461/relfile/11525/"
CBC = "https://www.cbc.gov.tw/public/data/OpenData/"
NDC_SIGNAL = ("https://ws.ndc.gov.tw/Download.ashx?u=LzAwMS9hZG1pbmlzdHJhdG9yLzEwL3JlbGZpbGUvNTc4MS82MzkyL2VhMjM1YmQ5LWQwNTItNGE2"
              "OS1hYmZjLWQ1Yzc4NWQzZDBlMi56aXA%3d&n=5pmv5rCj5oyH5qiZ5Y%2bK54eI6JmfLnppcA%3d%3d&icon=.zip")
NDC_PMI = ("https://ws.ndc.gov.tw/Download.ashx?u=LzAwMS9hZG1pbmlzdHJhdG9yLzEwL3JlbGZpbGUvNTc4MS82MzkxL2JmOGE0ZWI3LTEwZmUtNGZhMC1i"
           "NjQ2LTMwZTg5MGQwMjE4YS5jc3Y%3d&n=6Ie654Gj5o6h6LO857aT55CG5Lq65oyH5pW4KHBtaeWPim5taSkuY3N2&icon=.csv")
MOF_TRADE = ("https://web02.mof.gov.tw/njswww/webMain.aspx?sys=220&ym=9000&kind=21&type=4&funid=i8101&cycle=41&outmode=12"
             "&compmode=00&outkind=1&fld0=1&codlst0=11001001&utf=1")
MOEA_ORDERS = "https://service.moea.gov.tw/EE520/opendata/b.csv"
FINMIND = "https://api.finmindtrade.com/api/v4/data"
FIVE_BANKS = ("臺灣銀行", "合作金庫", "土地銀行", "第一銀行", "華南銀行")   # 央行「五大銀行」

# (群組 key, 群組名, [(代碼, 中文名, 單位, 頻率, 轉換)])
GROUPS = [
    ("tw_rates", "利率", [
        ("TW_DISCOUNT", "央行重貼現率", "%", "M", "level"),
        ("TW_GOV10Y", "10 年期公債殖利率（次級市場，月）", "%", "M", "level"),
        ("TW_DEPOSIT1Y", "一年期定存利率（五大銀行平均，固定）", "%", "M", "level"),
    ]),
    ("tw_inflation", "通膨", [
        ("TW_CPI", "CPI 年增率", "%", "M", "yoy"),
        ("TW_CORE_CPI", "核心 CPI 年增率（不含蔬果及能源）", "%", "M", "yoy"),
    ]),
    ("tw_jobs", "就業", [
        ("TW_UNEMP", "失業率", "%", "M", "level"),
    ]),
    ("tw_growth", "成長", [
        ("TW_GDP", "實質 GDP 年增率（經濟成長率）", "%", "Q", "level"),
        ("TW_EXPORT", "出口金額年增率（美元）", "%", "M", "yoy"),
        ("TW_ORDERS", "外銷訂單年增率（美元）", "%", "M", "yoy"),
    ]),
    ("tw_cycle", "景氣", [
        ("TW_SIGNAL", "景氣對策信號分數", "分", "M", "level"),
        ("TW_PMI", "製造業 PMI", "點", "M", "level"),
    ]),
    ("tw_money", "資金", [
        ("TW_M1B", "M1B 年增率", "%", "M", "yoy"),
        ("TW_M2", "M2 年增率", "%", "M", "yoy"),
    ]),
    ("tw_market", "市場", [
        ("TW_TAIEX", "加權指數", "點", "D", "level"),
        ("TW_FOREIGN", "外資買賣超", "億元", "D", "level"),
    ]),
]
TW_FX = ("tw_fx", "匯率", ["DEXTAUS", "USDTWD"])   # 引用美國那邊已有的指標，不重抓


def get(url, timeout=60, tries=3, headers=None):
    err = None
    for i in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers or UA), timeout=timeout).read()
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    raise RuntimeError("下載失敗：%s" % err)


def text(b):
    for enc in ("utf-8-sig", "big5", "cp950"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return None   # "-", "", "…" -> no data


def ym(y, m):
    return "%04d-%02d-01" % (int(y), int(m))


def period(tp):
    """2026M11 -> 2026-11-01, 2026Q3 -> 2026-07-01"""
    m = re.match(r"(\d{4})M(\d{1,2})$", tp)
    if m:
        return ym(*m.groups())
    m = re.match(r"(\d{4})Q(\d)$", tp)
    return ym(m.group(1), int(m.group(2)) * 3 - 2) if m else None


def roc_ym(s):
    """11510 / 09001 -> 2026-10-01 / 2001-01-01"""
    s = s.strip()
    return ym(int(s[:-2]) + 1911, s[-2:]) if s.isdigit() and len(s) in (4, 5) else None


# ---- 主計總處 XML（SDMX 風格：Item / TIME_PERIOD / TYPE 原始值|年增率(%) / Item_VALUE） ----
def dgbas(path, item_pat, kind):
    root = ET.fromstring(get(DGBAS + path, timeout=120))
    rows = {}
    for o in root.iter("Obs"):
        if re.search(item_pat, o.findtext("Item") or "") and (o.findtext("TYPE") or "") == kind:
            d, v = period(o.findtext("TIME_PERIOD") or ""), num(o.findtext("Item_VALUE"))
            if d and v is not None:
                rows[d] = v
    return sorted(rows.items())


def unemployment():
    root = ET.fromstring(get(DGBAS + "230038/mp0101a07.xml", timeout=120))
    rows = []
    for rec in root:
        d = period((rec.findtext("年月別_Year_and_month") or "").strip())
        v = num(rec.findtext("總計_Total_百分比"))
        if d and v is not None:
            rows.append((d, v))
    return sorted(rows)


# ---- 中央銀行 CSV ----
def cbc_csv(name):
    return list(csv.reader(io.StringIO(text(get(CBC + urllib.parse.quote(name), timeout=90)))))


def discount_rate(today):
    rows = list(csv.reader(io.StringIO(text(get("https://www.cbc.gov.tw/Public/Data/opendata/webF1.csv")))))
    changes = sorted((datetime.datetime.strptime(r[0].strip(), "%Y/%m/%d").date(), num(r[1]))
                     for r in rows[1:] if len(r) > 1 and num(r[1]) is not None)
    if not changes:
        return [], None
    # 每月月底適用的利率（調整日之間沿用），到本月為止
    out, d = [], datetime.date(changes[0][0].year, changes[0][0].month, 1)
    while d <= today:
        nxt = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
        eff = [v for c, v in changes if c < nxt]
        if eff:
            out.append((d.isoformat(), eff[-1]))
        d = nxt
    last = changes[-1]
    prev = [v for c, v in changes[:-1]]
    note = "最近一次調整：%s（%s → %s）" % (last[0].isoformat(), prev[-1] if prev else "-", last[1])
    return out, note


def gov10y():
    r = cbc_csv("經研處/EG43M01.csv")
    col = next(i for i, h in enumerate(r[0]) if "十年期政府公債次級市場" in h)
    return [(period(x[0]), num(x[col])) for x in r[1:] if len(x) > col and period(x[0]) and num(x[col]) is not None]


def deposit_1y():
    r = list(csv.DictReader(io.StringIO(text(get(CBC + "A13Rate.csv", timeout=90)))))
    by = {}
    for x in r:
        if x.get("銀行") in FIVE_BANKS and num(x.get("定存利率-一年期-固定")) is not None:
            by.setdefault(x["年月"], {})[x["銀行"]] = num(x["定存利率-一年期-固定"])
    # 只用五家都有數字的月份，不用部分銀行估算
    rows = sorted((roc_ym(k), sum(v.values()) / 5) for k, v in by.items() if len(v) == 5 and roc_ym(k))
    latest = max(by) if by else None
    note = None
    if rows and latest and roc_ym(latest) > rows[-1][0]:
        note = "央行這份資料 %s 之後只有部分銀行（最新 %s：%s），算不出五大銀行平均，顯示的是五家都有資料的最後一個月" % (
            rows[-1][0][:7], roc_ym(latest)[:7], "、".join(sorted(by[latest])))
    return rows, note


def money(which):
    r = cbc_csv("經研處/EF15M01.csv")
    col = next(i for i, h in enumerate(r[0]) if which in h.replace(" ", "") and "年增率" in h)
    return [(period(x[0]), num(x[col])) for x in r[1:] if len(x) > col and period(x[0]) and num(x[col]) is not None]


# ---- 國發會 ----
def signal():
    z = zipfile.ZipFile(io.BytesIO(get(NDC_SIGNAL, timeout=90)))
    name = next(n for n in z.namelist() if n.startswith("景氣指標與燈號"))
    rows, light = [], {}
    for x in csv.DictReader(io.StringIO(text(z.read(name)))):
        d, v = x.get("Date", "").strip(), num(x.get("景氣對策信號綜合分數"))
        if len(d) == 6 and v is not None:
            rows.append((ym(d[:4], d[4:]), v))
            light[rows[-1][0]] = (x.get("景氣對策信號") or "").strip()
    rows.sort()
    color = {"紅": "紅燈", "黃紅": "黃紅燈", "綠": "綠燈", "黃藍": "黃藍燈", "藍": "藍燈"}
    if not rows:
        return rows, None
    d, v = rows[-1]
    return rows, "%d 月%s（%d 分）" % (int(d[5:7]), color.get(light.get(d), light.get(d) or "燈號不明"), v)


def pmi():
    r = csv.DictReader(io.StringIO(text(get(NDC_PMI, timeout=90))))
    return sorted((ym(x["Date"][:4], x["Date"][4:]), num(x["PMI"])) for x in r
                  if len(x.get("Date", "")) == 6 and num(x.get("PMI")) is not None)


# ---- 財政部、經濟部 ----
def exports():
    out = []
    for x in csv.reader(io.StringIO(text(get(MOF_TRADE, timeout=90)))):
        m = re.match(r"\s*(\d+)年\s*(\d+)月", x[0]) if x else None
        if m and len(x) > 2 and num(x[2]) is not None:
            out.append((ym(int(m.group(1)) + 1911, m.group(2)), num(x[2])))
    return sorted(out)


def orders():
    out = []
    for x in csv.DictReader(io.StringIO(text(get(MOEA_ORDERS, timeout=150, tries=2)))):
        k = {kk.strip("﻿").strip(): vv for kk, vv in x.items() if kk}
        d, v = roc_ym(k.get("資料期(民國年)", "")), num(k.get("統計值(美元)"))
        if "外銷訂單金額" in (k.get("統計項目") or "") and d and v is not None:
            out.append((d, v))
    return sorted(out)


# ---- FinMind ----
def finmind(dataset, start, data_id=None):
    q = {"dataset": dataset, "start_date": start}
    if data_id:
        q["data_id"] = data_id
    h = dict(UA)
    tok = os.environ.get("FINMIND_TOKEN", "").strip()
    if tok:
        h["Authorization"] = "Bearer " + tok
    d = json.loads(get(FINMIND + "?" + urllib.parse.urlencode(q), timeout=90, headers=h))
    if d.get("status") != 200:
        raise RuntimeError(d.get("msg"))
    return d.get("data", [])


def taiex(start):
    return [(x["date"], float(x["close"])) for x in finmind("TaiwanStockPrice", start, "TAIEX") if x.get("close")]


def foreign(start):
    return sorted((x["date"], (x["buy"] - x["sell"]) / 1e8) for x in finmind("TaiwanStockTotalInstitutionalInvestors", start)
                  if x.get("name") == "Foreign_Investor")


def taiwan(today):
    """-> (groups, indicators, problems, sources)"""
    start = (today - datetime.timedelta(days=round(365.25 * (YEARS + 1)) + 31)).isoformat()
    notes = {}

    def disc():
        rows, notes["TW_DISCOUNT"] = discount_rate(today)
        return rows

    def dep():
        rows, notes["TW_DEPOSIT1Y"] = deposit_1y()
        return rows

    def sig():
        rows, notes["TW_SIGNAL"] = signal()
        return rows

    fetch = {
        "TW_DISCOUNT": disc, "TW_GOV10Y": gov10y, "TW_DEPOSIT1Y": dep,
        "TW_CPI": lambda: dgbas("230555/pr0101a1m.xml", r"^總指數\(指數基期", "年增率(%)"),
        "TW_CORE_CPI": lambda: dgbas("230544/pr0103a1m.xml", r"不含蔬果及能源\)【即核心物價】", "年增率(%)"),
        "TW_UNEMP": unemployment,
        "TW_GDP": lambda: dgbas("230514/na8101a1q.xml", r"^經濟成長率", "原始值"),
        "TW_EXPORT": exports, "TW_ORDERS": orders,
        "TW_SIGNAL": sig, "TW_PMI": pmi,
        "TW_M1B": lambda: money("Ｍ１Ｂ"), "TW_M2": lambda: money("Ｍ２"),
        "TW_TAIEX": lambda: taiex(start), "TW_FOREIGN": lambda: foreign(start),
    }
    already_yoy = {"TW_CPI", "TW_CORE_CPI", "TW_M1B", "TW_M2"}   # 來源直接給年增率
    source = {"TW_DISCOUNT": "中央銀行", "TW_GOV10Y": "中央銀行", "TW_DEPOSIT1Y": "中央銀行", "TW_M1B": "中央銀行",
              "TW_M2": "中央銀行", "TW_CPI": "主計總處", "TW_CORE_CPI": "主計總處", "TW_UNEMP": "主計總處",
              "TW_GDP": "主計總處", "TW_EXPORT": "財政部", "TW_ORDERS": "經濟部", "TW_SIGNAL": "國發會",
              "TW_PMI": "國發會", "TW_TAIEX": "FinMind（證交所）", "TW_FOREIGN": "FinMind（證交所）"}
    groups, items, problems = [], {}, []
    for key, gname, lst in GROUPS:
        groups.append({"key": key, "name": gname, "region": "TW", "items": [c for c, *_ in lst]})
        for code, name, unit, freq, how in lst:
            try:
                rows = fetch[code]()
                if not rows:
                    raise RuntimeError("沒有資料（來源格式可能改了）")
                series = rows if (how == "level" or code in already_yoy) else transform(rows, how, freq)
                if not series:
                    raise RuntimeError("資料不足，算不出年增率")
                item = finalize(name, unit, freq, how, series, today, source[code],
                                raw_last=None if code in already_yoy else rows[-1][0])
                if notes.get(code):
                    item["note"] = notes[code]
                if item.get("problem"):
                    problems.append("%s（%s）%s" % (code, name, item.pop("problem")))
                age = (today - datetime.date.fromisoformat(item["date"])).days
                if code != "TW_DISCOUNT" and age > STALE_DAYS[freq]:
                    problems.append("%s（%s）最新資料是 %s，已 %d 天沒更新%s" % (
                        code, name, item["date"], age, "：" + notes[code] if notes.get(code) else "，請確認是否停更"))
            except Exception as e:
                item = {"name": name, "unit": unit, "freq": freq, "transform": how, "source": source[code],
                        "date": None, "value": None, "prev": None, "change": None, "history": []}
                problems.append("%s（%s）：%s" % (code, name, e))
            items[code] = item
    groups.append({"key": TW_FX[0], "name": TW_FX[1], "region": "TW", "items": TW_FX[2]})
    sources = ["主計總處 https://ws.dgbas.gov.tw/", "中央銀行 https://www.cbc.gov.tw/", "國發會 https://ws.ndc.gov.tw/",
               "財政部 https://web02.mof.gov.tw/", "經濟部 https://service.moea.gov.tw/", "FinMind https://api.finmindtrade.com/"]
    return groups, items, problems, sources
