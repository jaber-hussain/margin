"""Read-only calendar sync from secret iCal addresses (Google Calendar, Outlook and others).

Google Calendar: Settings -> your calendar -> "Secret address in iCal format". Margin downloads it now and
then, expands repeating meetings, and keeps the meetings from 5 weeks back to 2 weeks ahead. Nothing is
ever written back to the calendar. All-day events (holidays, birthdays) are skipped: they aren't meetings.
"""

from __future__ import annotations

import logging
import urllib.request
from datetime import date, datetime, timedelta

from .db import Store, now_ts

log = logging.getLogger("margin.calendar")
DAYS_BACK, DAYS_AHEAD = 35, 14


class CalendarError(Exception):
    pass


def _url(raw: str) -> str:
    u = raw.strip()
    if u.lower().startswith("webcal://"):
        u = "https://" + u[9:]
    if not u.lower().startswith("https://"):
        raise CalendarError("Use the calendar's https:// (or webcal://) iCal address")
    return u


def fetch(raw_url: str) -> bytes:
    req = urllib.request.Request(_url(raw_url), headers={"User-Agent": "margin-desk"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except OSError as e:
        raise CalendarError(f"Couldn't download the calendar: {e}") from None


def _ts(v) -> int | None:
    if isinstance(v, datetime):
        return int((v if v.tzinfo else v.astimezone()).timestamp())
    return None  # a date: all-day


def parse(ics: bytes, start: datetime, end: datetime) -> tuple[str, list[dict]]:
    """(calendar name, [{uid, start_ts, end_ts, title}]) for timed events between start and end."""
    import icalendar
    import recurring_ical_events

    try:
        cal = icalendar.Calendar.from_ical(ics)
    except ValueError as e:
        raise CalendarError(f"That isn't an iCal calendar ({e})") from None
    name = str(cal.get("X-WR-CALNAME") or "")
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        s = ev.get("DTSTART")
        e = ev.get("DTEND")
        s_ts = _ts(s.dt) if s else None
        if s_ts is None:
            continue  # all-day
        e_ts = _ts(e.dt) if e else None
        if e_ts is None:
            dur = ev.get("DURATION")
            e_ts = s_ts + int(dur.dt.total_seconds()) if dur else s_ts + 30 * 60
        if str(ev.get("STATUS", "")).upper() == "CANCELLED" or e_ts <= s_ts:
            continue
        out.append({"uid": f"{ev.get('UID', '')}@{s_ts}", "start_ts": s_ts, "end_ts": e_ts,
                    "title": str(ev.get("SUMMARY") or "(no title)")[:200]})
    return name, out


def sync(store: Store, urls: list[str], today: date | None = None) -> dict:
    """Refresh every feed's meetings in the window. A feed that fails keeps its old meetings."""
    today = today or date.today()
    start = datetime.combine(today - timedelta(days=DAYS_BACK), datetime.min.time()).astimezone()
    end = datetime.combine(today + timedelta(days=DAYS_AHEAD), datetime.min.time()).astimezone()
    done, errors = 0, []
    for i, url in enumerate(urls):
        feed = f"feed{i}:{url[-16:]}"
        try:
            name, events = parse(fetch(url), start, end)
        except CalendarError as e:
            errors.append(str(e))
            log.info("calendar %d: %s", i, e)
            continue
        with store.lock:  # one transaction: the old window is replaced, never half-empty
            store.conn.execute("BEGIN")
            try:
                store.conn.execute("DELETE FROM calendar_events WHERE feed=? AND end_ts>? AND start_ts<?",
                                   (feed, int(start.timestamp()), int(end.timestamp())))
                store.conn.executemany(
                    "INSERT INTO calendar_events(feed, uid, start_ts, end_ts, title, calendar, synced_at) VALUES(?,?,?,?,?,?,?)",
                    [(feed, e["uid"], e["start_ts"], e["end_ts"], e["title"], name, now_ts()) for e in events])
                store.conn.execute("COMMIT")
            except Exception:
                store.conn.execute("ROLLBACK")
                raise
        done += len(events)
    # feeds that were removed from Settings take their meetings with them
    keep = {f"feed{i}:{u[-16:]}" for i, u in enumerate(urls)}
    for row in store.q("SELECT DISTINCT feed FROM calendar_events"):
        if row["feed"] not in keep:
            store.x("DELETE FROM calendar_events WHERE feed=?", (row["feed"],))
    return {"events": done, "errors": errors}


def meetings_between(store: Store, start: int, end: int) -> list[dict]:
    return store.q("SELECT * FROM calendar_events WHERE end_ts>? AND start_ts<? ORDER BY start_ts", (start, end))
