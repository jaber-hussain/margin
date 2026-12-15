"""Turn everyday phrases into reminder times, with no AI and no internet.

    parse("call Ahmed about the quote friday 4pm")
      -> when = next Friday 16:00, title = "call Ahmed about the quote"

Supported (case-insensitive):
  relative     in 10 min, in 2 hours, in an hour, in half an hour, in 3 days, in 1 week
  day words    today, tonight, tomorrow/tmrw/tmr, day after tomorrow
  weekdays     friday, fri, on mon, next tuesday, this sat
  dates        18 dec, dec 18, 18th december, 18/12, 18/12/2027, 2026-12-18
  times        5pm, 5:30 pm, at 5, at 17:30, 17:30, noon, midnight
  part of day  morning (9:00), afternoon (14:00), evening (18:00), night/tonight (20:00)
  repeats      every day / daily, weekdays, every monday, every week / weekly,
               every month / monthly, every morning, every evening

Dates are day-first (18/12 = 18 December).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

WEEKDAYS = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tues": 1, "tue": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thurs": 3, "thur": 3, "thu": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}
MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
PART_OF_DAY = {"morning": time(9, 0), "afternoon": time(14, 0), "evening": time(18, 0), "night": time(20, 0)}
DEFAULT_TIME = time(9, 0)

_WD_FULL = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_WD_SHORT = r"tues|tue|thurs|thur|thu|mon|wed|fri|sat|sun"
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_AMPM = r"(?:a\.?m\.?|p\.?m\.?)"


@dataclass
class Parsed:
    title: str
    when: datetime | None = None
    repeat: str | None = None  # "daily" | "weekdays" | "weekly:<0-6>" | "monthly"
    has_time: bool = False

    @property
    def found(self) -> bool:
        return self.when is not None


class _Text:
    """Lower-cased working copy; matched phrases are blanked out as they are used."""

    def __init__(self, original: str):
        self.original = original
        self.low = original.lower()
        self.mask = list(original)

    def take(self, pattern: str) -> re.Match | None:
        m = re.search(pattern, self.low)
        if not m:
            return None
        s, e = m.span()
        self.low = self.low[:s] + " " * (e - s) + self.low[e:]
        for i in range(s, e):
            self.mask[i] = " "
        return m

    def rest(self) -> str:
        return "".join(self.mask)


def _hour_from(h: int, minute: int, ampm: str | None) -> time | None:
    if ampm:
        ampm = ampm.replace(".", "")
        if not 1 <= h <= 12:
            return None
        if ampm == "pm" and h != 12:
            h += 12
        if ampm == "am" and h == 12:
            h = 0
    if not (0 <= h <= 23 and 0 <= minute <= 59):
        return None
    return time(h, minute)


def _next_weekday(today: date, wd: int, allow_today: bool) -> date:
    delta = (wd - today.weekday()) % 7
    if delta == 0 and not allow_today:
        delta = 7
    return today + timedelta(days=delta)


def _clean_title(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(?:remind\s+me\s+(?:to\s+|about\s+)?|reminder\s*:?\s*|remind\s+|todo\s*:?\s*|task\s*:?\s*)", "", s, flags=re.I)
    # Connector words left dangling after the time phrase was removed.
    connectors = r"(?:at|on|by|in|for|from|the|this|next|every|of|and|,|-|–|:)"
    prev = None
    while prev != s:
        prev = s
        s = re.sub(rf"\s+{connectors}$", "", s, flags=re.I).strip()
        s = re.sub(rf"^{connectors}\s+", "", s, flags=re.I).strip()
        s = s.strip(" ,-–:")
    s = re.sub(r"\s+(?:at|on|by)\s+(?=,|$)", "", s, flags=re.I)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def parse(text: str, now: datetime | None = None) -> Parsed:
    now = now or datetime.now().astimezone()
    tz = now.tzinfo
    today = now.date()
    t = _Text(text)

    day: date | None = None
    tod: time | None = None
    repeat: str | None = None
    rel: timedelta | None = None
    default_tod: time | None = None
    from_weekday = False
    weekday_today_ok = True

    # ---- repeats -------------------------------------------------------
    m = t.take(rf"\bevery\s+({_WD_FULL}|{_WD_SHORT})\b")
    if m:
        wd = WEEKDAYS[m.group(1)]
        repeat = f"weekly:{wd}"
        day = _next_weekday(today, wd, allow_today=True)
    elif t.take(r"\b(?:every\s+weekday|weekdays|on\s+weekdays|every\s+work\s*day)\b"):
        repeat = "weekdays"
    elif m := t.take(r"\bevery\s+(morning|afternoon|evening|night)\b"):
        repeat = "daily"
        tod = PART_OF_DAY[m.group(1)]
    elif t.take(r"\b(?:every\s+day|everyday|daily)\b"):
        repeat = "daily"
    elif t.take(r"\b(?:every\s+week|weekly)\b"):
        repeat = f"weekly:{today.weekday()}"
    elif t.take(r"\b(?:every\s+month|monthly)\b"):
        repeat = "monthly"

    # ---- relative ------------------------------------------------------
    m = t.take(
        r"\bin\s+(half\s+an?|an?|\d+(?:\.\d+)?)\s*"
        r"(minutes?|mins?|m|hours?|hrs?|hr|h|days?|d|weeks?|wks?|w)\b"
    )
    if m:
        qty_s, unit = m.group(1), m.group(2)
        qty = 0.5 if qty_s.startswith("half") else 1.0 if qty_s in ("a", "an") else float(qty_s)
        if unit.startswith(("min", "m")) and not unit.startswith("mo"):
            rel = timedelta(minutes=qty)
        elif unit.startswith("h"):
            rel = timedelta(hours=qty)
        elif unit.startswith("d"):
            rel = timedelta(days=qty)
        else:
            rel = timedelta(weeks=qty)

    # ---- explicit dates ------------------------------------------------
    if day is None and (m := t.take(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")):
        try:
            day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    if day is None and (m := t.take(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")):
        d_, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        day = _make_date(today, d_, mo, y)
    if day is None and (m := t.take(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH})\b(?:\s+(\d{{4}}))?")):
        day = _make_date(today, int(m.group(1)), MONTHS[m.group(2)], m.group(3))
    if day is None and (m := t.take(rf"\b({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?")):
        day = _make_date(today, int(m.group(2)), MONTHS[m.group(1)], m.group(3))

    # ---- day words -----------------------------------------------------
    if day is None:
        if t.take(r"\b(?:the\s+)?day\s+after\s+(?:tomorrow|tmrw|tmr)\b"):
            day = today + timedelta(days=2)
        elif t.take(r"\b(?:tomorrow|tmrw|tmrrw|tmr|tomorow)\b"):
            day = today + timedelta(days=1)
        elif t.take(r"\btonight\b"):
            day, default_tod = today, PART_OF_DAY["night"]
        elif t.take(r"\btoday\b"):
            day = today

    # ---- weekdays ------------------------------------------------------
    if day is None and repeat is None:
        m = t.take(rf"\b(next|this|on|coming)?\s*\b({_WD_FULL})\b") or t.take(
            rf"\b(next|this|on|coming)\s+({_WD_SHORT})\b"
        ) or t.take(rf"\b()({_WD_SHORT})\b(?=\s+(?:at\s+)?(?:\d|noon|midday|midnight)|\s+(?:morning|afternoon|evening|night)\b|\s*$)")
        if m:
            qualifier = (m.group(1) or "").strip()
            weekday_today_ok = qualifier not in ("next",)
            day = _next_weekday(today, WEEKDAYS[m.group(2)], allow_today=weekday_today_ok)
            from_weekday = True

    # ---- times ---------------------------------------------------------
    if tod is None or repeat:
        explicit = None
        if m := t.take(rf"\b(?:at\s+|@\s*)?(\d{{1,2}})(?::(\d{{2}}))?\s*({_AMPM})(?=\W|$)"):
            explicit = _hour_from(int(m.group(1)), int(m.group(2) or 0), m.group(3))
        elif m := t.take(r"\b(?:at\s+|@\s*)?([01]?\d|2[0-3]):([0-5]\d)\b"):
            explicit = _hour_from(int(m.group(1)), int(m.group(2)), None)
        elif m := t.take(r"\b(?:at\s+|@\s*)(\d{1,2})\b(?!\s*(?:/|-|:|%|\.\d))"):
            h = int(m.group(1))
            if 1 <= h <= 7:
                h += 12  # "at 5" almost always means 5 pm
            explicit = _hour_from(h, 0, None)
        elif t.take(r"\b(?:at\s+)?(?:noon|midday)\b"):
            explicit = time(12, 0)
        elif t.take(r"\b(?:at\s+)?midnight\b"):
            explicit = time(23, 59)
        if explicit is not None:
            tod = explicit

    if tod is None:
        need_ctx = day is None and rel is None
        pattern = (
            r"\b(?:this|in\s+the)\s+(morning|afternoon|evening|night)\b"
            if need_ctx
            else r"\b(?:this\s+|in\s+the\s+)?(morning|afternoon|evening|night)\b"
        )
        if m := t.take(pattern):
            tod = PART_OF_DAY[m.group(1)]
    if tod is None:
        tod = default_tod

    has_time = tod is not None or (rel is not None and rel < timedelta(days=1))

    # ---- combine -------------------------------------------------------
    when: datetime | None = None
    if rel is not None:
        when = now + rel
        if tod is not None and rel >= timedelta(days=1):
            when = datetime.combine(when.date(), tod, tz)
        when = when.replace(second=0, microsecond=0)
    elif day is not None:
        when = datetime.combine(day, tod or DEFAULT_TIME, tz)
        if when <= now and repeat:
            when = next_occurrence(repeat, when, now)
        elif when <= now and from_weekday:
            when += timedelta(days=7)  # "friday 4pm" said on Friday at 5pm = next Friday
        # An explicit "today 9am" already in the past is kept (it shows as overdue).
    elif tod is not None:
        when = datetime.combine(today, tod, tz)
        if when <= now:
            when += timedelta(days=1)
    elif repeat is not None:
        when = datetime.combine(today, DEFAULT_TIME, tz)

    if repeat and when is not None:
        if repeat == "weekdays" and when.weekday() >= 5:
            when = next_occurrence(repeat, when, when)
        if when <= now:
            when = next_occurrence(repeat, when, now)

    title = _clean_title(t.rest()) or text.strip()
    return Parsed(title=title, when=when, repeat=repeat, has_time=has_time)


def _make_date(today: date, d: int, m: int, y: str | None) -> date | None:
    try:
        if y:
            yy = int(y)
            if yy < 100:
                yy += 2000
            return date(yy, m, d)
        candidate = date(today.year, m, d)
        if candidate < today:
            candidate = date(today.year + 1, m, d)
        return candidate
    except ValueError:
        return None


def next_occurrence(repeat: str, last: datetime, after: datetime) -> datetime:
    """First occurrence of a repeat rule strictly after `after`, keeping `last`'s time of day."""
    cur = last
    for _ in range(4000):
        if repeat == "daily":
            cur = cur + timedelta(days=1)
        elif repeat == "weekdays":
            cur = cur + timedelta(days=1)
            while cur.weekday() >= 5:
                cur += timedelta(days=1)
        elif repeat.startswith("weekly"):
            cur = cur + timedelta(days=7)
        elif repeat == "monthly":
            y, m = (cur.year + (cur.month // 12), cur.month % 12 + 1)
            d = min(last.day, calendar.monthrange(y, m)[1])
            cur = cur.replace(year=y, month=m, day=d)
        else:
            raise ValueError(f"unknown repeat rule: {repeat}")
        if cur > after:
            return cur
    raise ValueError("could not find next occurrence")


def describe_repeat(repeat: str | None) -> str:
    if not repeat:
        return ""
    if repeat == "daily":
        return "every day"
    if repeat == "weekdays":
        return "weekdays"
    if repeat == "monthly":
        return "every month"
    if repeat.startswith("weekly:"):
        wd = int(repeat.split(":")[1])
        return "every " + calendar.day_name[wd]
    return repeat
