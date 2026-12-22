"""Facts about the business (clients, money, hours), worked out in code.

The local model is good at words and bad at sums, so every number it may quote is computed here first:
the `?` questions and the weekly report only ever rephrase these facts, they never add anything up.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import billing, crm, fx
from .db import Store, now_ts

WAITING_STAGES = ("messaged", "proposal")  # we wrote last, they haven't answered

_MONEY = re.compile(r"\b(earn\w*|income|paid|pay\w*|money|invoice\w*|owe\w*|revenue|salar\w*|fees?|cash|"
                    r"expect\w*|coming|profit\w*|rates?|hourly|usd|pkr|dollars?|rupees?|bill\w*|best|worst|worth)\b|\$")
_CLIENTS = re.compile(r"\b(clients?|leads?|repl\w*|respond\w*|answer\w*|follow\w*|proposals?|pipeline|prospects?|"
                      r"deals?|customers?|jobs?|waiting|silent|ghost\w*|won|lost)\b")
_HOURS = re.compile(r"\b(hours?|hrs?|time|worked|spent|spend|busy|week)\b")


def _money(v: float, cur: str) -> str:
    v = round(float(v or 0), 2)
    return f"{cur} {v:,.2f}" if v % 1 else f"{cur} {v:,.0f}"


def _days_ago(ts: int, now: int) -> str:
    d = max(0, (now - ts) // 86400)
    return "today" if d == 0 else "yesterday" if d == 1 else f"{d} days ago"


def _by_currency(rows: list[dict], key: str = "amount") -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for r in rows:
        out[r.get("currency") or "USD"] += float(r.get(key) or 0)
    return {k: round(v, 2) for k, v in out.items()}


def _when(e: dict, ts: int, fmt: str = "%d %b") -> str:
    if not e.get("when"):
        return "no date yet"
    d = datetime.fromtimestamp(e["when"]).strftime(fmt)
    return f"was due {d}" if e["when"] < ts - 86400 else f"around {d}"


def _totals(d: dict[str, float]) -> str:
    return " + ".join(_money(v, c) for c, v in sorted(d.items())) if d else "nothing"


def business_facts(store: Store, now: datetime | None = None, target_rate: float = 0, home: str = "") -> dict:
    now = now or datetime.now()
    ts = now_ts()
    clients = crm.list_clients(store)
    won = [c for c in clients if c["stage"] == "won"]
    leads = [c for c in clients if c["stage"] not in ("won", "lost")]

    per_client = []
    for c in won:
        s = billing.summary(store, c, now=now, target_rate=target_rate)
        per_client.append({"id": c["id"], "name": c["company"] or c["name"], "person": c["name"], "company": c["company"],
                           "is_job": billing.is_job(c), **s})

    ms, me = billing.month_bounds(now)
    lms, _ = billing.month_bounds(datetime.fromtimestamp(ms - 86400))
    pay_month = store.q("SELECT amount, fee, currency FROM payments WHERE deleted_at IS NULL AND ts>=? AND ts<?", (ms, me))
    pay_last = store.q("SELECT amount, currency FROM payments WHERE deleted_at IS NULL AND ts>=? AND ts<?", (lms, ms))
    unpaid = store.q("""SELECT i.number, i.total, i.currency, i.due_at, i.status, c.name, c.company FROM invoices i
                        JOIN clients c ON c.id=i.client_id WHERE i.deleted_at IS NULL AND i.status='sent'
                        ORDER BY i.due_at""")
    coming = sorted((dict(e, client=p["name"], currency=p["currency"]) for p in per_client for e in p["expected"]),
                    key=lambda e: e["when"] or 9e18)

    return {
        "now": now, "ts": ts, "target_rate": target_rate,
        "clients": per_client,
        "leads": leads,
        "lost": [c for c in clients if c["stage"] == "lost"],
        "needs_followup": [c for c in leads if c["needs_followup"]],
        "waiting_reply": [c for c in leads if c["stage"] in WAITING_STAGES],
        "received_month": _by_currency(pay_month),
        "fees_month": _by_currency(pay_month, "fee"),
        "received_last_month": _by_currency(pay_last),
        "unpaid": unpaid,
        "overdue": [i for i in unpaid if i["due_at"] and i["due_at"] < ts],
        "coming": coming,
        "coming_total": _by_currency(coming),
        "home": _home_facts(store, home, ms, me, coming) if home else None,
        "hours_week": round(sum(p["hours_week"] for p in per_client), 2),
        "hours_month": round(sum(p["hours_month"] for p in per_client), 2),
    }


def _home_facts(store: Store, home: str, ms: int, me: int, coming: list[dict]) -> dict:
    received, m1 = fx.payments_in_home(store, home, ms, me)
    expected, m2 = fx.convert(store, _by_currency(coming), home)
    return {"currency": home.upper(), "received": received, "expected": expected, "missing": sorted(set(m1) | set(m2))}


def topics(question: str, facts: dict) -> tuple[set[str], list[dict]]:
    """Which parts of the business a question is about, and which clients it names."""
    q = question.lower()
    found = set()
    if _MONEY.search(q):
        found.add("money")
    if _CLIENTS.search(q):
        found.add("clients")
    if _HOURS.search(q):
        found.add("hours")
    words = set(re.findall(r"[a-z0-9]{3,}", q))
    named = []
    for c in facts["clients"] + facts["leads"] + facts["lost"]:
        names = {w for w in re.findall(r"[a-z0-9]{3,}", f"{c.get('name', '')} {c.get('company', '')} {c.get('person', '')}".lower())}
        if names & words:
            named.append(c)
    return found, named


def _client_line(p: dict, target: float) -> str:
    cur = p["currency"]
    bits = [f"{p['name']} ({p['label']})", f"{p['hours_week']:.1f}h this week", f"{p['hours_month']:.1f}h this month"]
    if p["effective_rate"] is not None:
        bits.append(f"effective rate {_money(p['effective_rate'], cur)}/h"
                    + (f" (BELOW your target {_money(target, cur)}/h)" if p["below_target"] else ""))
    else:
        bits.append("effective rate not known yet")
    bits.append(f"received {_money(p['paid_month'], cur)} this month, {_money(p['paid_total'], cur)} in total")
    if p["headline"]:
        bits.append(p["headline"])
    if p["detail"]:
        bits.append(p["detail"])
    return "- " + "; ".join(bits)


def _lead_line(c: dict, ts: int) -> str:
    line = f"- {c['name']}" + (f" ({c['company']})" if c.get("company") else "") + f": stage {c['stage_label']}, "
    line += f"last contact {_days_ago(c['last_contact'], ts)}, source {c['source']}"
    if c.get("value"):
        line += f", deal value {_money(c['value'], c.get('currency') or 'USD')}"
    if c["needs_followup"]:
        line += ", NEEDS A FOLLOW-UP"
    return line


def business_context(question: str, facts: dict, limit: int = 6000) -> str:
    """The business facts a question needs, as plain lines with every number already worked out."""
    found, named = topics(question, facts)
    ts, target = facts["ts"], facts["target_rate"]
    out = [f"BUSINESS FACTS (worked out by Margin from your data, {facts['now']:%A %d %B %Y}):"]

    if not found and not named:  # not about the business: a short overview only
        out.append(f"- {len(facts['clients'])} clients/jobs, {len(facts['leads'])} open leads, "
                   f"{len(facts['needs_followup'])} need a follow-up; received this month: {_totals(facts['received_month'])}")
        return "\n".join(out)

    if "clients" in found or (named and not found):
        out.append("WAITING FOR A REPLY (you wrote last):")
        out += [_lead_line(c, ts) for c in facts["waiting_reply"]] or ["- nobody"]
        out.append("NEED A FOLLOW-UP NOW:")
        out += [_lead_line(c, ts) for c in facts["needs_followup"]] or ["- nobody"]
        other = [c for c in facts["leads"] if c not in facts["waiting_reply"]]
        if other:
            out.append("OTHER OPEN LEADS:")
            out += [_lead_line(c, ts) for c in other[:15]]
        out.append(f"LOST LEADS: {len(facts['lost'])}")

    if found & {"money", "clients", "hours"} or named:
        out.append("CLIENTS AND JOBS (won):")
        out += [_client_line(p, target) for p in facts["clients"]] or ["- none yet"]

    if "money" in found:
        out.append("MONEY:")
        out.append(f"- received this month (after fees): {_totals(facts['received_month'])}")
        if facts["fees_month"] and any(facts["fees_month"].values()):
            out.append(f"- fees taken this month: {_totals(facts['fees_month'])}")
        out.append(f"- received last month: {_totals(facts['received_last_month'])}")
        h = facts.get("home")
        if h:
            out.append(f"- in your home currency ({h['currency']}), converted by Margin: received this month "
                       f"{_money(h['received'], h['currency'])}, still expected {_money(h['expected'], h['currency'])}"
                       + (f" (no rate yet for {', '.join(h['missing'])}, so those are left out)" if h["missing"] else ""))
        out.append(f"- still coming in (expected, after fees): {_totals(facts['coming_total'])}")
        for e in facts["coming"][:12]:
            out.append(f"  - {_money(e['amount'], e['currency'])} from {e['client']} {_when(e, ts)} ({e['label']})")
        out.append(f"- unpaid invoices: {len(facts['unpaid'])}, overdue: {len(facts['overdue'])}")
        for i in facts["unpaid"][:12]:
            late = " OVERDUE" if i in facts["overdue"] else ""
            out.append(f"  - {i['number']} {i['company'] or i['name']} {_money(i['total'], i['currency'])} "
                       f"due {datetime.fromtimestamp(i['due_at']):%d %b}{late}")
        rated = sorted((p for p in facts["clients"] if p["effective_rate"] is not None), key=lambda p: -p["effective_rate"])
        if rated:
            out.append("- best paying per hour, highest first: " + ", ".join(
                f"{p['name']} {_money(p['effective_rate'], p['currency'])}/h" for p in rated))
        if target:
            low = [p["name"] for p in rated if p["below_target"]]
            out.append(f"- below your target rate: {', '.join(low) if low else 'none'}")

    if "hours" in found:
        out.append(f"HOURS (counted from your timeline): {facts['hours_week']:.1f}h this week, "
                   f"{facts['hours_month']:.1f}h this month across clients and jobs")
        busiest = sorted(facts["clients"], key=lambda p: -p["hours_week"])
        if busiest:
            out.append("- this week by client: " + ", ".join(f"{p['name']} {p['hours_week']:.1f}h" for p in busiest))

    text = "\n".join(out)
    return text[:limit]


# ================================================================ weekly report
def week_start(d: date) -> date:
    """Monday of the week that contains date d."""
    return d - timedelta(days=d.weekday())


def _ts_of(d) -> int:
    return int(datetime.combine(d, datetime.min.time()).astimezone().timestamp())


def _active_secs(store: Store, start: int, end: int) -> int:
    row = store.one("""SELECT COALESCE(SUM(MIN(end_ts, ?) - MAX(start_ts, ?)), 0) AS s FROM activity
                       WHERE kind='active' AND end_ts > ? AND start_ts < ?""", (end, start, start, end))
    return int(row["s"] or 0)


def _h(secs: float) -> str:
    return f"{secs / 3600:.1f}h"


def week_report(store: Store, monday, target_rate: float = 0, now: datetime | None = None) -> dict:
    """Last week's figures (Monday to Sunday), all worked out here. Sections of plain lines, plus the totals."""
    now = now or datetime.now()
    ws, we = _ts_of(monday), _ts_of(monday + timedelta(days=7))
    ps = _ts_of(monday - timedelta(days=7))
    won = [c for c in store.rows("clients") if c["stage"] == "won"]
    hours = crm.hours_by_client(store, ws, we, won)
    prev = crm.hours_by_client(store, ps, ws, won)
    active = _active_secs(store, ws, we)
    active_prev = _active_secs(store, ps, ws)
    end_of_week = datetime.fromtimestamp(we - 1)
    end_of_prev = datetime.fromtimestamp(ws - 1)

    sections = []
    work = [f"At the PC: {_h(active)} active" + (f" (week before: {_h(active_prev)})" if active_prev else "")]
    rows = []
    for c in won:
        h, hp = hours.get(c["id"], {}).get("secs", 0), prev.get(c["id"], {}).get("secs", 0)
        if not h and not hp:
            continue
        s_now = billing.summary(store, c, now=end_of_week, target_rate=target_rate)
        s_prev = billing.summary(store, c, now=end_of_prev, target_rate=target_rate)
        cur = c["currency"] or "USD"
        line = f"{c['company'] or c['name']}: {_h(h)} (week before {_h(hp)})"
        if s_now["effective_rate"] is not None:
            line += f", effective {_money(s_now['effective_rate'], cur)}/h"
            if s_prev["effective_rate"] is not None and s_prev["effective_rate"] != s_now["effective_rate"]:
                line += f" (was {_money(s_prev['effective_rate'], cur)}/h)"
            if s_now["below_target"]:
                line += f", below your {_money(target_rate, cur)}/h target"
        rows.append((h, line))
    work += [line for _, line in sorted(rows, key=lambda r: -r[0])] or ["No hours matched to a client or job"]
    client_secs = sum(v.get("secs", 0) for v in hours.values())
    work.insert(1, f"Matched to clients and jobs: {_h(client_secs)}")
    sections.append({"title": "Work", "items": work})

    pays = store.q("""SELECT p.amount, p.fee, p.currency, p.note, c.name, c.company FROM payments p
                      LEFT JOIN clients c ON c.id=p.client_id WHERE p.deleted_at IS NULL AND p.ts>=? AND p.ts<? ORDER BY p.ts""",
                   (ws, we))
    received = _by_currency(pays)
    fees = _by_currency(pays, "fee")
    money = [f"Received: {_totals(received)}" + (f" (after {_totals(fees)} in fees)" if any(fees.values()) else "")]
    money += [f"  {_money(p['amount'], p['currency'] or 'USD')} from {p['company'] or p['name'] or 'unknown'} ({p['note']})" for p in pays[:10]]
    facts = business_facts(store, now=now, target_rate=target_rate)
    horizon = now_ts() + 7 * 86400
    soon = [e for e in facts["coming"] if e["when"] and e["when"] < horizon]
    money.append(f"Expected in the next 7 days (or already due): {_totals(_by_currency(soon))}")
    money += [f"  {_money(e['amount'], e['currency'])} from {e['client']} {_when(e, facts['ts'], '%a %d %b')} ({e['label']})"
              for e in soon[:10]]
    money.append(f"Unpaid invoices: {len(facts['unpaid'])}" + (f", {len(facts['overdue'])} overdue" if facts["overdue"] else ""))
    money += [f"  {i['number']} {i['company'] or i['name']} {_money(i['total'], i['currency'])} due "
              f"{datetime.fromtimestamp(i['due_at']):%d %b}" + (" (overdue)" if i in facts["overdue"] else "")
              for i in facts["unpaid"][:10]]
    sections.append({"title": "Money", "items": money})

    done = store.q("SELECT title FROM tasks WHERE deleted_at IS NULL AND done_at>=? AND done_at<? ORDER BY done_at", (ws, we))
    sections.append({"title": f"Tasks done: {len(done)}", "items": [t["title"] for t in done[:12]]
                     + ([f"and {len(done) - 12} more"] if len(done) > 12 else [])})

    new = store.q("SELECT name, company, source FROM clients WHERE deleted_at IS NULL AND created_at>=? AND created_at<?", (ws, we))
    moved = store.q("""SELECT c.name, c.company, e.text FROM client_events e JOIN clients c ON c.id=e.client_id
                       WHERE e.kind='stage' AND e.ts>=? AND e.ts<? AND c.deleted_at IS NULL ORDER BY e.ts""", (ws, we))
    leads = [f"New leads: {len(new)}"] + [f"  {n['name']}" + (f" ({n['company']})" if n["company"] else "") + f", {n['source']}" for n in new[:10]]
    leads.append(f"Moved forward: {len(moved)}")
    leads += [f"  {m['company'] or m['name']}: {m['text']}" for m in moved[:10]]
    fu = facts["needs_followup"]
    leads.append(f"Waiting for your follow-up now: {len(fu)}")
    leads += [f"  {c['name']}" + (f" ({c['company']})" if c.get("company") else "") + f", {c['stage_label']}, "
              f"last contact {_days_ago(c['last_contact'], facts['ts'])}" for c in fu[:10]]
    sections.append({"title": "Clients and leads", "items": leads})

    sunday = monday + timedelta(days=6)
    label = (f"{monday:%d} – {sunday:%d %b %Y}" if monday.month == sunday.month else f"{monday:%d %b} – {sunday:%d %b %Y}")
    return {"week": monday.isoformat(), "label": label, "sections": sections,
            "totals": {"client_secs": client_secs, "received": received},
            "has_data": bool(active or pays or done or new or moved)}


def report_text(rep: dict) -> str:
    """The report as plain text (for copying, and for the model to read)."""
    out = [f"Weekly report, {rep['label']}"]
    if rep.get("summary"):
        out += ["", rep["summary"]]
    for s in rep["sections"]:
        out += ["", s["title"].upper()] + [f"- {i}" if not i.startswith("  ") else f"    {i.strip()}" for i in s["items"]]
    return "\n".join(out)
