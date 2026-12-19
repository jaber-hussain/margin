"""Timesheets for a client or job: hours per day from your timeline, and what you did each day.

"What you did" comes from two places, both already in Margin: the commits and PRs that belong to the client
(when repos are set up in Settings), and the sessions of the AI day explanation that overlap the client's time.
The output is a printable page (Ctrl+P -> Save as PDF, ready to send) and a CSV.
"""

from __future__ import annotations

import csv
import html
import io
from datetime import date, datetime, timedelta

from . import crm
from .db import Store

MIN_OVERLAP = 10 * 60  # a session counts toward a client when at least 10 minutes of it were their time


def periods(today: date | None = None) -> dict[str, tuple[date, date]]:
    """{key: (first day, day after the last)} for the choices in the pad."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    prev_first = (first - timedelta(days=1)).replace(day=1)
    return {
        "week": (monday, monday + timedelta(days=7)),
        "last_week": (monday - timedelta(days=7), monday),
        "month": (first, (first + timedelta(days=32)).replace(day=1)),
        "last_month": (prev_first, first),
    }


def _ts(d: date) -> int:
    return int(datetime.combine(d, datetime.min.time()).astimezone().timestamp())


def _hm_to_ts(day: date, hm: str) -> int | None:
    try:
        t = datetime.strptime(hm.strip()[:5], "%H:%M").time()
    except ValueError:
        return None
    return int(datetime.combine(day, t).astimezone().timestamp())


def build(store: Store, client: dict, first: date, after: date, explained=None, shipped=None) -> dict:
    """explained(day_iso) -> the cached AI day explanation or None; shipped(day_iso) -> [str] for this client."""
    won = [c for c in store.rows("clients") if c["stage"] == "won"]
    if client["id"] not in {c["id"] for c in won}:
        won.append(client)
    days = []
    d = first
    while d < after:
        start, end = _ts(d), _ts(d + timedelta(days=1))
        att = crm.Attribution(store, start, end, won)
        mine = []  # (s, e) pieces of this client's time
        for r in store.activity_between(start, end):
            if r["kind"] == "active":
                mine += [(a, b) for cid, a, b in att.split(r, start, end) if cid == client["id"]]
        secs = sum(b - a for a, b in mine)
        tasks: list[str] = list(shipped(d.isoformat()) if shipped else [])
        ex = explained(d.isoformat()) if explained else None
        for s in (ex or {}).get("sessions", []):
            a, b = _hm_to_ts(d, s.get("start", "")), _hm_to_ts(d, s.get("end", ""))
            if a is None or b is None:
                continue
            overlap = sum(max(0, min(b, y) - max(a, x)) for x, y in mine)
            if overlap >= MIN_OVERLAP and s["label"] not in tasks:
                tasks.append(s["label"])
        if secs or tasks:
            days.append({"day": d.isoformat(), "secs": secs, "hours": round(secs / 3600, 2), "tasks": tasks})
        d += timedelta(days=1)
    total = sum(x["secs"] for x in days)
    last = after - timedelta(days=1)
    label = f"{first:%d %b} – {last:%d %b %Y}" if first.year == last.year else f"{first:%d %b %Y} – {last:%d %b %Y}"
    return {"client": client["company"] or client["name"], "person": client["name"] if client["company"] else "",
            "label": label, "first": first.isoformat(), "last": last.isoformat(), "days": days,
            "total_secs": total, "total_hours": round(total / 3600, 2)}


def _hm(secs: int) -> str:
    m = round(secs / 60)
    return f"{m // 60}:{m % 60:02d}"


def to_csv(ts: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Day", "Hours", "Hours (h:mm)", "Work done"])
    for x in ts["days"]:
        d = datetime.strptime(x["day"], "%Y-%m-%d")
        w.writerow([x["day"], d.strftime("%A"), f"{x['hours']:.2f}", _hm(x["secs"]), "; ".join(x["tasks"])])
    w.writerow(["Total", "", f"{ts['total_hours']:.2f}", _hm(ts["total_secs"]), ""])
    return "\ufeff" + buf.getvalue()  # BOM so Excel reads the text as UTF-8


def to_html(ts: dict, profile: dict) -> str:
    e = lambda s: html.escape(str(s or ""))  # noqa: E731
    rows = "".join(
        f"<tr><td>{datetime.strptime(x['day'], '%Y-%m-%d'):%a %d %b}</td><td class=n>{_hm(x['secs'])}</td>"
        f"<td>{'<br>'.join(e(t) for t in x['tasks']) or '<span class=muted>–</span>'}</td></tr>" for x in ts["days"])
    if not rows:
        rows = "<tr><td colspan=3 class=muted>No time recorded for this client in this period.</td></tr>"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Timesheet {e(ts['client'])} {e(ts['label'])}</title>
<style>
body{{font:14px/1.5 "Segoe UI",system-ui,sans-serif;color:#1d1d21;max-width:820px;margin:40px auto;padding:0 24px}}
h1{{font-size:26px;margin:0}} .top{{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:28px}}
.muted{{color:#6b6e76}} table{{width:100%;border-collapse:collapse;margin:20px 0}} th,td{{padding:8px 6px;border-bottom:1px solid #e4e4e7;text-align:left;vertical-align:top}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.5px;color:#6b6e76}} .n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
td:first-child{{white-space:nowrap}} .total td{{border:0;font-weight:700;font-size:16px}}
@media print{{.noprint{{display:none}} body{{margin:0 auto}}}}
</style></head><body>
<p class="noprint muted">Press Ctrl+P and choose "Save as PDF" to send this timesheet.</p>
<div class="top"><div><h1>Timesheet</h1><div class="muted">{e(ts['label'])}</div></div>
<div style="text-align:right"><b>{e(profile.get('name'))}</b><br>{e(profile.get('email'))}</div></div>
<div class="muted">For</div><b>{e(ts['client'])}</b>{f"<br>{e(ts['person'])}" if ts['person'] else ''}
<table><thead><tr><th>Day</th><th class=n>Hours</th><th>Work done</th></tr></thead><tbody>{rows}</tbody>
<tfoot><tr class="total"><td>Total</td><td class=n>{_hm(ts['total_secs'])}</td><td class=muted style="font-weight:400;font-size:13px">{ts['total_hours']:.2f} hours</td></tr></tfoot></table>
<p class="muted" style="font-size:12px">Hours are counted from the work recorded on my PC for this client.</p>
</body></html>"""
