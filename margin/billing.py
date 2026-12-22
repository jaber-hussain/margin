"""How each client pays, and what that means for money coming in.

Billing types
  upwork_hourly  Upwork tracks and bills the hours (week Mon-Sun, client reviews Mon-Fri, funds released the
                 following Wednesday). Margin never invoices; it compares your hours with the weekly limit and
                 estimates the payout after Upwork's fee.
  upwork_fixed   Upwork fixed-price: milestones are funded, submitted, and paid after the client approves (or
                 automatically after the 14-day review window).
  monthly        Retainer: a fixed amount per month, optionally with included hours. Margin reminds you on the
                 billing day and invoices the month in one click (extra hours added at your hourly rate).
  fixed          Direct fixed-price project: milestones (e.g. 50% deposit, 50% on delivery), each invoiced.
  hourly         Direct hourly: invoice the hours tracked from your timeline at your rate.
  salary         Salaried job: a fixed salary each month, paid on a pay day. Never invoiced; Margin tracks your
                 hours for the job, expects the salary on pay day, and logs it in one click when it arrives
                 (optionally minus a transfer fee, e.g. Payoneer or Wise).

For every client Margin shows the effective hourly rate (what you are paid / hours you actually spent).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from . import crm
from .db import Store, now_ts

BILLING_TYPES = {
    "upwork_hourly": "Upwork hourly",
    "upwork_fixed": "Upwork fixed-price",
    "monthly": "Monthly retainer",
    "fixed": "Fixed project",
    "hourly": "Hourly (direct)",
    "salary": "Salaried job",
}
PLATFORM = {"upwork_hourly", "upwork_fixed"}
NO_INVOICE = {"upwork_hourly", "upwork_fixed", "salary"}  # someone else bills, or nobody does
MILESTONE_FLOW = {
    "upwork_fixed": ["planned", "funded", "submitted", "paid"],
    "fixed": ["planned", "invoiced", "paid"],
}
UPWORK_REVIEW_DAYS = 14


def _ts(d: date) -> int:
    return int(datetime.combine(d, datetime.min.time()).astimezone().timestamp())


def week_bounds(now: datetime | None = None) -> tuple[int, int]:
    """Upwork's billing week: Monday 00:00 to the next Monday (local time)."""
    today = (now or datetime.now()).date()
    start = today - timedelta(days=today.weekday())
    return _ts(start), _ts(start + timedelta(days=7))


def month_bounds(now: datetime | None = None) -> tuple[int, int]:
    today = (now or datetime.now()).date()
    start = today.replace(day=1)
    return _ts(start), _ts((start + timedelta(days=32)).replace(day=1))


def upwork_hourly_payout(week_start: int) -> int:
    """Hours from week W are reviewed Mon-Fri of W+1 and released the Wednesday after (W + 16 days)."""
    return week_start + 16 * 86400


def after_fee(amount: float, fee_pct: float) -> float:
    return round(amount * (1 - (fee_pct or 0) / 100), 2)


def _hours(store: Store, c: dict, start: int, end: int) -> float:
    return crm.hours_by_client(store, start, end, [c]).get(c["id"], {}).get("secs", 0) / 3600


def milestones(store: Store, cid: int) -> list[dict]:
    return store.q("SELECT * FROM milestones WHERE client_id=? AND deleted_at IS NULL ORDER BY COALESCE(due_at, 9e18), id",
                   (cid,))


def _paid(store: Store, cid: int, start: int | None = None, end: int | None = None) -> float:
    if start is None:
        row = store.one("SELECT COALESCE(SUM(amount),0) AS t FROM payments WHERE deleted_at IS NULL AND client_id=?", (cid,))
    else:
        row = store.one("SELECT COALESCE(SUM(amount),0) AS t FROM payments WHERE deleted_at IS NULL AND client_id=? "
                        "AND ts>=? AND ts<?", (cid, start, end))
    return round(row["t"], 2)


def _month_key(now: datetime) -> str:
    return now.strftime("%Y-%m")


def is_job(c: dict) -> bool:
    return (c.get("billing") or "") == "salary"


def pay_day(c: dict, now: datetime) -> date:
    day = min(max(int(c.get("billing_day") or 1), 1), 28)
    return now.date().replace(day=day)


def salary_logged(store: Store, cid: int, now: datetime) -> int | None:
    """The payment id if this month's salary has been logged, else None."""
    pid = store.get_kv(f"salary_logged:{cid}:{_month_key(now)}")
    if not pid:
        return None
    p = store.get("payments", int(pid))
    return p["id"] if p and not p["deleted_at"] else None


def summary(store: Store, c: dict, now: datetime | None = None, target_rate: float = 0) -> dict:
    """Everything the pad shows about one client's money."""
    now = now or datetime.now()
    b = c.get("billing") or "hourly"
    fee = float(c.get("fee_pct") or 0)
    rate = float(c.get("rate") or 0)
    ws, we = week_bounds(now)
    ms, me = month_bounds(now)
    h_week, h_month, h_total = _hours(store, c, ws, we), _hours(store, c, ms, me), _hours(store, c, 0, now_ts() + 1)
    out = {
        "billing": b, "label": BILLING_TYPES.get(b, b), "fee_pct": fee, "currency": c.get("currency") or "USD",
        "hours_week": round(h_week, 2), "hours_month": round(h_month, 2), "hours_total": round(h_total, 2),
        "paid_month": _paid(store, c["id"], ms, me), "paid_total": _paid(store, c["id"]),
        "effective_rate": None, "headline": "", "detail": "", "expected": [], "milestones": [],
        "can_invoice_hours": b == "hourly", "can_invoice_month": b == "monthly", "uses_milestones": b in MILESTONE_FLOW,
        "platform": b in PLATFORM, "is_job": b == "salary", "can_log_salary": False,
    }
    if b == "salary":
        amount = float(c.get("monthly_amount") or 0)
        net = after_fee(amount, fee)
        got = salary_logged(store, c["id"], now) is not None
        pd = pay_day(c, now)
        out["effective_rate"] = round(net / h_month, 2) if amount and h_month >= 0.5 else None
        out["headline"] = f"{now:%B}: {h_month:.1f}h · {h_week:.1f}h this week" + (f" · {amount:,.0f}/month" if amount else "")
        if not amount:
            out["detail"] = "Set the monthly salary to see your effective hourly rate"
        elif got:
            out["detail"] = f"{now:%B} salary received"
        else:
            out["detail"] = f"Salary expected on {pd:%d %B}" + (" (pay day has passed)" if now.date() > pd else "")
        out["salary_received"] = got
        out["can_log_salary"] = bool(amount) and not got
        if amount and not got:
            out["expected"].append({"label": f"{now:%B} salary", "gross": amount, "amount": net, "when": _ts(pd)})
    elif b == "upwork_hourly":
        limit = float(c.get("weekly_limit") or 0)
        billable = min(h_week, limit) if limit else h_week
        gross = billable * rate
        out["effective_rate"] = after_fee(rate, fee) if rate else None
        out["headline"] = f"This Upwork week: {h_week:.1f}h" + (f" of {limit:g}h limit" if limit else "")
        out["detail"] = (f"Over the limit by {h_week - limit:.1f}h (not billed unless the client adds a bonus)"
                         if limit and h_week > limit else "Upwork bills the client; Margin only compares hours")
        if gross > 0:
            out["expected"].append({"label": "Upwork hours this week", "gross": round(gross, 2),
                                    "amount": after_fee(gross, fee), "when": upwork_hourly_payout(ws)})
    elif b == "monthly":
        amount = float(c.get("monthly_amount") or 0)
        inc = float(c.get("included_hours") or 0)
        invoiced = bool(store.get_kv(f"retainer_invoiced:{c['id']}:{_month_key(now)}"))
        out["effective_rate"] = round(after_fee(amount, fee) / h_month, 2) if amount and h_month >= 0.5 else None
        out["headline"] = f"{now:%B}: {h_month:.1f}h" + (f" of {inc:g}h included" if inc else "") + f" · {amount:,.0f}/month"
        if inc and h_month > inc:
            extra = (h_month - inc) * rate
            out["detail"] = f"{h_month - inc:.1f}h over the included hours" + (f" (≈ {extra:,.0f} extra at your rate)" if rate else "")
        else:
            out["detail"] = "Invoiced for this month" if invoiced else f"Bill on day {int(c.get('billing_day') or 1)} of the month"
        out["invoiced_this_month"] = invoiced
        if amount and not invoiced:
            day = min(max(int(c.get("billing_day") or 1), 1), 28)
            due = now.date().replace(day=day)
            out["expected"].append({"label": f"{now:%B} retainer", "gross": amount, "amount": after_fee(amount, fee),
                                    "when": _ts(due)})
    elif b in MILESTONE_FLOW:
        budget = float(c.get("value") or 0)
        ms_list = milestones(store, c["id"])
        paid = sum(m["amount"] for m in ms_list if m["status"] == "paid")
        planned = sum(m["amount"] for m in ms_list)
        out["milestones"] = ms_list
        out["flow"] = MILESTONE_FLOW[b]
        out["effective_rate"] = round(after_fee(budget, fee) / h_total, 2) if budget and h_total >= 0.5 else None
        out["headline"] = f"Paid {paid:,.0f} of {budget:,.0f}" + (f" · {h_total:.1f}h spent" if h_total else "")
        out["detail"] = ("Milestones add up to the budget" if budget and abs(planned - budget) < 0.01
                         else f"Milestones total {planned:,.0f}" + (f" of {budget:,.0f} budget" if budget else ""))
        for m in ms_list:
            if b == "upwork_fixed" and m["status"] == "submitted":
                when = (m["submitted_at"] or now_ts()) + UPWORK_REVIEW_DAYS * 86400
                out["expected"].append({"label": f"Milestone: {m['title']}", "gross": m["amount"],
                                        "amount": after_fee(m["amount"], fee), "when": when})
            elif b == "fixed" and m["status"] == "invoiced":
                inv = store.get("invoices", m["invoice_id"]) if m["invoice_id"] else None
                out["expected"].append({"label": f"Milestone: {m['title']}", "gross": m["amount"],
                                        "amount": after_fee(m["amount"], fee), "when": inv["due_at"] if inv else None,
                                        "invoice": m["invoice_id"]})
    else:  # hourly, direct
        out["effective_rate"] = after_fee(rate, fee) if rate else None
        out["headline"] = f"{now:%B}: {h_month:.1f}h" + (f" · ≈ {h_month * rate:,.0f} to invoice" if rate else "")
        out["detail"] = "Set an hourly rate to invoice tracked hours" if not rate else "Invoice tracked hours at your rate"
    er = out["effective_rate"]
    out["below_target"] = bool(target_rate and er is not None and er < target_rate)
    return out


# ------------------------------------------------------------------ actions
def add_milestone(store: Store, cid: int, title: str, amount: float, due_at: int | None = None) -> dict:
    return store.insert("milestones", {"client_id": cid, "title": title.strip() or "Milestone", "amount": float(amount or 0),
                                       "due_at": due_at, "status": "planned"})


def set_milestone_status(store: Store, mid: int, status: str) -> dict:
    m = store.get("milestones", mid)
    if not m:
        raise ValueError("no such milestone")
    c = store.get("clients", m["client_id"])
    flow = MILESTONE_FLOW.get(c["billing"], MILESTONE_FLOW["fixed"])
    if status not in flow:
        raise ValueError(f"'{status}' isn't a step for {BILLING_TYPES.get(c['billing'], c['billing'])}")
    fields = {"status": status}
    if status == "submitted":
        fields["submitted_at"] = now_ts()
    if status == "paid" and m["status"] != "paid":
        fields["paid_at"] = now_ts()
        if m["invoice_id"]:
            inv = store.get("invoices", m["invoice_id"])
            if inv and inv["status"] != "paid":
                crm.mark_paid(store, inv["id"])  # records the payment and marks this milestone paid
                return store.get("milestones", mid)
        gross = float(m["amount"])
        fee = round(gross * float(c["fee_pct"] or 0) / 100, 2)
        store.insert("payments", {"client_id": c["id"], "ts": now_ts(), "amount": round(gross - fee, 2), "fee": fee,
                                  "currency": c["currency"] or "USD", "note": f"Milestone: {m['title']}",
                                  "milestone_id": mid})
        crm.add_event(store, c["id"], "payment", f"Milestone paid: {m['title']} ({gross:,.2f})")
    elif status == "submitted":
        crm.add_event(store, c["id"], "note", f"Milestone submitted: {m['title']}")
    return store.update("milestones", mid, fields)


def invoice_milestone(store: Store, mid: int, due_days: int = 14) -> dict:
    m = store.get("milestones", mid)
    c = store.get("clients", m["client_id"])
    now = now_ts()
    lines = [{"desc": m["title"], "qty": 1, "rate": float(m["amount"])}]
    inv = store.insert("invoices", {
        "client_id": c["id"], "number": crm.next_invoice_number(store), "issued_at": now, "due_at": now + due_days * 86400,
        "status": "draft", "currency": c["currency"] or "USD", "lines": json.dumps(lines),
        "total": float(m["amount"]), "notes": f"Milestone: {m['title']}",
    })
    store.update("milestones", mid, {"invoice_id": inv["id"], "status": "invoiced"})
    return inv


def retainer_invoice(store: Store, cid: int, now: datetime | None = None, due_days: int = 14) -> dict:
    """One invoice for this month's retainer, plus any hours over the included hours at the hourly rate."""
    now = now or datetime.now()
    c = store.get("clients", cid)
    if c["billing"] != "monthly":
        raise ValueError(f"{c['company'] or c['name']} isn't billed as a monthly retainer")
    amount = float(c["monthly_amount"] or 0)
    if amount <= 0:
        raise ValueError("Set the monthly amount for this client first")
    lines = [{"desc": f"Monthly retainer, {now:%B %Y}", "qty": 1, "rate": amount}]
    ms, me = month_bounds(now)
    inc, rate = float(c["included_hours"] or 0), float(c["rate"] or 0)
    h = _hours(store, c, ms, me)
    if inc and rate and h > inc:
        lines.append({"desc": f"Extra hours beyond {inc:g}h included", "qty": round((h - inc) * 4) / 4, "rate": rate})
    total = round(sum(l["qty"] * l["rate"] for l in lines), 2)
    ts = now_ts()
    inv = store.insert("invoices", {
        "client_id": cid, "number": crm.next_invoice_number(store), "issued_at": ts, "due_at": ts + due_days * 86400,
        "status": "draft", "currency": c["currency"] or "USD", "lines": json.dumps(lines), "total": total,
        "notes": f"Retainer for {now:%B %Y}",
    })
    store.set_kv(f"retainer_invoiced:{cid}:{_month_key(now)}", str(inv["id"]))
    return inv


def log_platform_payment(store: Store, cid: int, gross: float, note: str = "", ts: int | None = None) -> dict:
    """A payment as the client paid it; the platform fee is taken off so earnings show what you received."""
    c = store.get("clients", cid)
    fee = round(float(gross) * float(c["fee_pct"] or 0) / 100, 2)
    p = store.insert("payments", {"client_id": cid, "ts": ts or now_ts(), "amount": round(float(gross) - fee, 2), "fee": fee,
                                  "currency": c["currency"] or "USD", "note": note or "Payment"})
    crm.add_event(store, cid, "payment", f"Received {float(gross) - fee:,.2f} ({note or 'payment'}" + (f", fee {fee:,.2f})" if fee else ")"))
    return p


def log_salary(store: Store, cid: int, now: datetime | None = None, amount: float | None = None) -> dict:
    """Record this month's salary as received (once per month). `amount` overrides the usual salary,
    e.g. when a month was paid short or with a bonus; the job's fee % (transfer fee) is taken off."""
    now = now or datetime.now()
    c = store.get("clients", cid)
    if not c or c["billing"] != "salary":
        raise ValueError("That isn't a salaried job")
    if salary_logged(store, cid, now):
        raise ValueError(f"{now:%B} salary is already logged")
    gross = float(amount if amount not in (None, "") else c["monthly_amount"] or 0)
    if gross <= 0:
        raise ValueError("Set the monthly salary for this job first")
    p = log_platform_payment(store, cid, gross, f"Salary, {now:%B %Y}", ts=now_ts())
    store.set_kv(f"salary_logged:{cid}:{_month_key(now)}", str(p["id"]))
    return p


def retainer_reminders(store: Store, now: datetime | None = None) -> list[dict]:
    """On each retainer's billing day, add a reminder task to send the invoice (once per month)."""
    now = now or datetime.now()
    made = []
    for c in store.rows("clients"):
        if c["stage"] != "won" or c["billing"] != "monthly" or not c["monthly_amount"]:
            continue
        day = min(max(int(c["billing_day"] or 1), 1), 28)
        if now.day < day:
            continue
        key = f"retainer_reminded:{c['id']}:{_month_key(now)}"
        if store.get_kv(key) or store.get_kv(f"retainer_invoiced:{c['id']}:{_month_key(now)}"):
            continue
        when = max(now_ts() + 60, int(datetime.combine(now.date(), datetime.min.time()).replace(hour=10).astimezone().timestamp()))
        made.append(store.add_task(f"Send {now:%B} retainer invoice to {c['company'] or c['name']}",
                                   due_at=when, remind_at=when, client_id=c["id"]))
        store.set_kv(key, "1")
    return made
