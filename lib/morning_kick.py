"""晨間補跑：由外部定時服務（例如 cron-job.org）在台灣早上呼叫 morning-kick 工作流程時執行。

GitHub 內建排程（schedule）在 2026-12 曾延遲 12～15 小時或整批沒觸發；這支程式不靠內建排程：
  1. 檢查今天早上（台灣 05:00 之後）各資料檔是否已更新；
  2. 沒更新的，依序用 workflow_dispatch 觸發對應的工作流程，等前一個跑完再觸發下一個
     （錯開時間，避免同時打 Twelve Data 撞到每分鐘額度）；
  3. 全部跑完再檢查一次：latest.json 的資料日比前一個美股交易日舊、或不完整，就寄信提醒。
GITHUB_TOKEN 只用來觸發與查詢本存放庫的工作流程；不寫入任何檔案、不 commit。

用法（工作流程內）：python3 lib/morning_kick.py [--force]   --force = 不管新不新都全部重跑
env: GH_TOKEN, GITHUB_REPOSITORY；寄信用 GMAIL_USER、GMAIL_APP_PASSWORD、MAIL_TO（沒有就只印出）
"""
import datetime, json, os, subprocess, sys, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
API = "https://api.github.com/repos/" + os.environ.get("GITHUB_REPOSITORY", "sam1342139-a11y/stock-prices")
TW = datetime.timezone(datetime.timedelta(hours=8))
WAIT_MIN = 30          # 每個工作流程最多等幾分鐘

# (工作流程檔, 檢查的資料檔, 時間欄位, 中文名) 依序執行；收盤價最先
STEPS = [
    ("update-prices.yml", "latest.json", "fetched_at_utc", "美股收盤價"),
    ("update-macro.yml", "macro/macro.json", "fetched_at_utc", "總經＋總經儀表板"),
    ("update-fx.yml", "fx/position.json", "generated_at_utc", "匯率位置"),
    ("update-regime.yml", "regime/regime.json", "generated_at_utc", "市場風險燈號"),
]

# 美股休市日（NYSE）：只用來判斷「前一個美股交易日」，漏列只會多寄一封提醒信
US_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
    "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05",
    "2027-09-06", "2027-11-25", "2027-12-24",
}


def gh(method, path, body=None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                                          "Accept": "application/vnd.github+json", "User-Agent": "stock-prices-bot"})
    with urllib.request.urlopen(req, timeout=60) as r:
        t = r.read()
        return json.loads(t) if t else {}


def utc(s):
    """'2026-12-15 00:40:12' or ISO -> aware datetime (None if missing)."""
    if not s:
        return None
    s = s.replace("T", " ").replace("Z", "")[:19]
    return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def load(rel):
    try:
        return json.load(open(os.path.join(ROOT, rel), encoding="utf-8"))
    except Exception:
        return {}


def this_morning_utc(now):
    """今天台灣 05:00 換成 UTC（美股收盤後），之後寫入的才算今天早上的新資料。"""
    tw = now.astimezone(TW)
    return datetime.datetime(tw.year, tw.month, tw.day, 5, 0, tzinfo=TW).astimezone(datetime.timezone.utc)


def expected_us_day(now):
    """前一個美股交易日：台灣今天的前一天往回找，跳過週末與休市日。"""
    d = now.astimezone(TW).date() - datetime.timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in US_HOLIDAYS:
        d -= datetime.timedelta(days=1)
    return d.isoformat()


def pull():
    subprocess.run(["git", "-C", ROOT, "pull", "-q", "--ff-only", "origin", "main"], check=False)


def run_and_wait(wf):
    """觸發 wf 並等它跑完；回傳 (結論, 網址)。"""
    t0 = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=15)
    gh("POST", "/actions/workflows/%s/dispatches" % wf, {"ref": "main"})
    run = None
    deadline = time.time() + WAIT_MIN * 60
    while time.time() < deadline:
        time.sleep(20)
        if run is None:
            runs = gh("GET", "/actions/workflows/%s/runs?event=workflow_dispatch&per_page=5" % wf).get("workflow_runs", [])
            new = [r for r in runs if utc(r["created_at"]) >= t0]
            run = new[-1] if new else None
            continue
        r = gh("GET", "/actions/runs/%d" % run["id"])
        if r.get("status") == "completed":
            return r.get("conclusion"), r.get("html_url")
    return "timeout（超過 %d 分鐘）" % WAIT_MIN, run.get("html_url") if run else ""


def main():
    force = "--force" in sys.argv
    now = datetime.datetime.now(datetime.timezone.utc)
    since = this_morning_utc(now)
    report, alerts = [], []
    for wf, rel, field, name in STEPS:
        t = utc(load(rel).get(field))
        if not force and t and t >= since:
            report.append("%s：今天早上已更新（%s UTC），不用補跑" % (name, t.strftime("%m-%d %H:%M")))
            continue
        try:
            conclusion, url = run_and_wait(wf)
        except Exception as e:
            conclusion, url = "觸發失敗：%s" % e, ""
        report.append("%s：已補跑，結果 %s %s" % (name, conclusion, url))
        if conclusion != "success":
            alerts.append("%s 補跑沒有成功（%s）%s" % (name, conclusion, url))
        pull()
    # 最後檢查收盤價
    pull()
    lj, want = load("latest.json"), expected_us_day(now)
    if not lj.get("complete") or (lj.get("asof") or "") < want:
        alerts.append("latest.json 仍未更新到前一個美股交易日 %s（目前 asof %s、complete %s、problems %s）"
                      % (want, lj.get("asof"), lj.get("complete"), lj.get("problems")))
    report.append("latest.json：asof %s（預期 %s）、complete %s" % (lj.get("asof"), want, lj.get("complete")))
    print("\n".join(report))
    if alerts:
        from notify import send
        send("【排程提醒】晨間資料沒有更新（%s）" % now.astimezone(TW).strftime("%m/%d"),
             "晨間補跑後仍有問題：\n- " + "\n- ".join(alerts) + "\n\n執行紀錄：\n- " + "\n- ".join(report)
             + "\n\n請到 GitHub → Actions 檢查，必要時手動 Run workflow。")
        sys.exit(1)


if __name__ == "__main__":
    main()
