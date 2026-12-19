from datetime import date, datetime

from margin import timesheet
from margin.db import Store


def at(d: date, hm: str) -> int:
    return int(datetime.combine(d, datetime.strptime(hm, "%H:%M").time()).astimezone().timestamp())


def test_week_timesheet_with_hours_and_work_done():
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    mon, tue = date(2026, 12, 7), date(2026, 12, 8)
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (at(mon, "09:00"), at(mon, "11:30"), "active", "code.exe", "VS Code", "api.py - tellajob - Visual Studio Code"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (at(mon, "11:30"), at(mon, "12:30"), "active", "chrome.exe", "Chrome", "YouTube"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (at(tue, "14:00"), at(tue, "14:45"), "active", "code.exe", "VS Code", "db.py - tellajob - Visual Studio Code"))
    explained = {"2026-12-07": {"sessions": [{"label": "Login redirect fix", "start": "09:00", "end": "11:30"},
                                             {"label": "Watching videos", "start": "11:30", "end": "12:30"}]}}
    shipped = {"2026-12-08": ["Fix #142 login redirect"]}

    ts = timesheet.build(s, aj, mon, date(2026, 12, 14), explained.get, lambda d: shipped.get(d, []))
    assert ts["label"] == "07 Dec – 13 Dec 2026" and ts["total_hours"] == 3.25
    assert [(d["day"], d["hours"], d["tasks"]) for d in ts["days"]] == [
        ("2026-12-07", 2.5, ["Login redirect fix"]),
        ("2026-12-08", 0.75, ["Fix #142 login redirect"]),
    ]
    page = timesheet.to_html(ts, {"name": "Jaber Hussain", "email": "me@example.com"})
    assert "Timesheet" in page and "Pumpkindeal" in page and "3:15" in page and "Login redirect fix" in page
    assert "Watching videos" not in page
    rows = timesheet.to_csv(ts).lstrip("\ufeff").splitlines()
    assert rows[0] == "Date,Day,Hours,Hours (h:mm),Work done"
    assert rows[1] == "2026-12-07,Monday,2.50,2:30,Login redirect fix"
    assert rows[-1] == "Total,,3.25,3:15,"


def test_periods():
    p = timesheet.periods(date(2026, 12, 19))
    assert p["last_week"] == (date(2026, 12, 7), date(2026, 12, 14))
    assert p["month"] == (date(2026, 12, 1), date(2027, 1, 1))
    assert p["last_month"] == (date(2026, 11, 1), date(2026, 12, 1))
