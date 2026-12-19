from datetime import date, datetime

from margin import calendar_sync, crm
from margin.db import Store

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
X-WR-CALNAME:Work
BEGIN:VEVENT
UID:one@test
DTSTART:20261216T100000Z
DTEND:20261216T110000Z
SUMMARY:Pumpkindeal sprint review
END:VEVENT
BEGIN:VEVENT
UID:weekly@test
DTSTART;TZID=Asia/Karachi:20261201T150000
DTEND;TZID=Asia/Karachi:20261201T153000
RRULE:FREQ=WEEKLY;COUNT=4
SUMMARY:Standup with ClinicCo
END:VEVENT
BEGIN:VEVENT
UID:holiday@test
DTSTART;VALUE=DATE:20261225
DTEND;VALUE=DATE:20261226
SUMMARY:Christmas
END:VEVENT
BEGIN:VEVENT
UID:gone@test
DTSTART:20261217T090000Z
DTEND:20261217T100000Z
STATUS:CANCELLED
SUMMARY:Cancelled call
END:VEVENT
END:VCALENDAR
"""


def ts(s):
    return int(datetime.fromisoformat(s).timestamp())


def test_parse_expands_repeats_and_skips_all_day_and_cancelled():
    start, end = datetime.fromisoformat("2026-11-25T00:00:00+00:00"), datetime.fromisoformat("2027-01-05T00:00:00+00:00")
    name, evs = calendar_sync.parse(ICS, start, end)
    titles = sorted(e["title"] for e in evs)
    assert name == "Work"
    assert titles == ["Pumpkindeal sprint review"] + ["Standup with ClinicCo"] * 4
    stand = sorted(e["start_ts"] for e in evs if "Standup" in e["title"])
    assert stand[0] == ts("2026-12-01T15:00:00+05:00") and stand[1] - stand[0] == 7 * 86400
    assert all(e["end_ts"] - e["start_ts"] in (3600, 1800) for e in evs)


def test_sync_and_meeting_hours(monkeypatch):
    s = Store(":memory:")
    monkeypatch.setattr(calendar_sync, "fetch", lambda url: ICS)
    res = calendar_sync.sync(s, ["https://example.com/basic.ics"], today=date(2026, 12, 18))
    assert res == {"events": 5, "errors": []}
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "pumpkindeal, tellajob"})
    t0 = ts("2026-12-16T10:00:00+00:00")
    # during the hour-long review the PC showed Tellajob code for 20 minutes, then went idle (screen-share ended)
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (t0, t0 + 1200, "active", "code.exe", "VS Code", "api.py - tellajob"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (t0 + 3600, t0 + 5400, "active", "code.exe", "VS Code", "api.py - tellajob"))
    h = crm.hours_by_client(s, t0 - 3600, t0 + 86400, [aj])
    assert h[aj["id"]]["secs"] == 3600 + 1800  # the whole meeting once, plus the 30 min after it

    # syncing again replaces, never duplicates; removing the feed removes its meetings
    calendar_sync.sync(s, ["https://example.com/basic.ics"], today=date(2026, 12, 18))
    assert s.one("SELECT COUNT(*) AS n FROM calendar_events")["n"] == 5
    calendar_sync.sync(s, [], today=date(2026, 12, 18))
    assert s.one("SELECT COUNT(*) AS n FROM calendar_events")["n"] == 0


def test_bad_addresses():
    import pytest
    with pytest.raises(calendar_sync.CalendarError):
        calendar_sync.fetch("http://insecure.example.com/cal.ics")
    with pytest.raises(calendar_sync.CalendarError):
        calendar_sync.parse(b"not a calendar", datetime(2026, 1, 1).astimezone(), datetime(2026, 2, 1).astimezone())


def test_meeting_named_after_the_client_counts_without_keywords(monkeypatch):
    s = Store(":memory:")
    monkeypatch.setattr(calendar_sync, "fetch", lambda url: ICS)
    calendar_sync.sync(s, ["https://example.com/basic.ics"], today=date(2026, 12, 18))
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    cc = s.insert("clients", {"name": "Sara", "company": "ClinicCo", "stage": "won", "match": "clinic-bot"})
    t0 = ts("2026-12-16T00:00:00+00:00")
    h = crm.hours_by_client(s, t0, t0 + 86400, [aj, cc])
    assert h == {aj["id"]: {"secs": 3600, "days": {datetime.fromtimestamp(ts("2026-12-16T10:00:00+00:00")).date().isoformat(): 3600}}}
