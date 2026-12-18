import json
from datetime import datetime

from margin import billing, crm
from margin.db import Store


def client(s, **kw):
    base = {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob", "currency": "USD"}
    base.update(kw)
    return s.insert("clients", base)


def work(s, start, hours, title="feature.py - tellajob - Visual Studio Code"):
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (start, start + int(hours * 3600), "active", "code.exe", "VS Code", title))


def test_week_bounds_and_upwork_payout():
    ws, we = billing.week_bounds(datetime(2026, 12, 17, 15, 0))  # Thursday
    assert datetime.fromtimestamp(ws).strftime("%a %d") == "Mon 14" and we - ws == 7 * 86400
    assert datetime.fromtimestamp(billing.upwork_hourly_payout(ws)).strftime("%a %d") == "Wed 30"


def test_upwork_hourly_summary_caps_at_limit_and_takes_fee():
    s = Store(":memory:")
    c = client(s, billing="upwork_hourly", rate=30, weekly_limit=10, fee_pct=10)
    ws, _ = billing.week_bounds()
    work(s, ws + 3600, 12)
    sm = billing.summary(s, c)
    assert sm["hours_week"] == 12 and "of 10h limit" in sm["headline"]
    assert "Over the limit by 2.0h" in sm["detail"]
    exp = sm["expected"][0]
    assert exp["gross"] == 300 and exp["amount"] == 270  # capped at 10h, minus 10% fee
    assert sm["effective_rate"] == 27 and not sm["can_invoice_hours"]


def test_monthly_retainer_invoice_with_extra_hours_and_reminder():
    s = Store(":memory:")
    c = client(s, billing="monthly", monthly_amount=750, included_hours=20, rate=30, billing_day=1)
    ms, _ = billing.month_bounds()
    work(s, ms + 3600, 22)
    sm = billing.summary(s, c)
    assert sm["can_invoice_month"] and sm["effective_rate"] == round(750 / 22, 2)
    assert "2.0h over the included hours" in sm["detail"]
    made = billing.retainer_reminders(s)
    assert len(made) == 1 and "retainer invoice" in made[0]["title"]
    assert billing.retainer_reminders(s) == []  # once per month
    inv = billing.retainer_invoice(s, c["id"])
    lines = json.loads(inv["lines"])
    assert lines[0]["rate"] == 750 and lines[1]["qty"] == 2.0 and inv["total"] == 810
    assert billing.summary(s, c)["invoiced_this_month"] is True


def test_upwork_fixed_milestones_payment_after_fee():
    s = Store(":memory:")
    c = client(s, billing="upwork_fixed", value=1000, fee_pct=10)
    m1 = billing.add_milestone(s, c["id"], "Prototype", 400)
    billing.add_milestone(s, c["id"], "Launch", 600)
    billing.set_milestone_status(s, m1["id"], "funded")
    billing.set_milestone_status(s, m1["id"], "submitted")
    sm = billing.summary(s, c)
    assert sm["expected"][0]["amount"] == 360 and "add up to the budget" in sm["detail"]
    billing.set_milestone_status(s, m1["id"], "paid")
    pay = s.q("SELECT * FROM payments")
    assert pay[0]["amount"] == 360 and pay[0]["fee"] == 40
    assert billing.summary(s, c)["headline"].startswith("Paid 400 of 1,000")
    try:
        billing.set_milestone_status(s, m1["id"], "invoiced")
        raise AssertionError("upwork milestones can't be invoiced")
    except ValueError:
        pass


def test_direct_fixed_milestone_invoice_then_paid():
    s = Store(":memory:")
    c = client(s, billing="fixed", value=800)
    m = billing.add_milestone(s, c["id"], "50% deposit", 400)
    inv = billing.invoice_milestone(s, m["id"])
    assert inv["total"] == 400 and s.get("milestones", m["id"])["status"] == "invoiced"
    crm.mark_paid(s, inv["id"])
    assert s.get("milestones", m["id"])["status"] == "paid"
    assert s.q("SELECT amount FROM payments")[0]["amount"] == 400


def test_platform_payment_and_target_flag():
    s = Store(":memory:")
    c = client(s, billing="upwork_hourly", rate=15, fee_pct=10)
    p = billing.log_platform_payment(s, c["id"], 200, "Week 50")
    assert p["amount"] == 180 and p["fee"] == 20
    assert billing.summary(s, c, target_rate=25)["below_target"] is True
    assert crm.earnings(s)["fees_month"] == 20


def _invoice(s, c, total):
    lines = json.dumps([{"desc": "Work", "qty": 1, "rate": total}])
    return s.insert("invoices", {"client_id": c["id"], "number": crm.next_invoice_number(s), "issued_at": 1, "due_at": 2,
                                 "status": "sent", "currency": "USD", "lines": lines, "total": total, "notes": ""})


def live_payments(s):
    return s.q("SELECT * FROM payments WHERE deleted_at IS NULL")


def test_empty_invoice_paid_records_no_payment_and_paid_twice_counts_once():
    s = Store(":memory:")
    c = client(s)
    crm.mark_paid(s, _invoice(s, c, 0)["id"])
    assert live_payments(s) == []
    inv = _invoice(s, c, 750)
    crm.mark_paid(s, inv["id"])
    crm.mark_paid(s, inv["id"])
    assert [p["amount"] for p in live_payments(s)] == [750]


def test_unpaid_again_and_deleted_invoice_take_their_payment_with_them():
    s = Store(":memory:")
    c = client(s, billing="fixed", value=800)
    m = billing.add_milestone(s, c["id"], "Deposit", 400)
    inv = billing.invoice_milestone(s, m["id"])
    crm.mark_paid(s, inv["id"])
    assert len(live_payments(s)) == 1 and s.get("milestones", m["id"])["status"] == "paid"
    crm.unmark_paid(s, inv["id"])
    assert live_payments(s) == [] and s.get("milestones", m["id"])["status"] == "invoiced"
    s.update("invoices", inv["id"], {"status": "sent"})
    crm.mark_paid(s, inv["id"])
    crm.delete_invoice(s, inv["id"])
    assert live_payments(s) == []
    crm.delete_invoice(s, inv["id"], undo=True)
    assert [p["amount"] for p in live_payments(s)] == [400]


def test_salaried_job_expected_on_pay_day_and_never_invoiced():
    s = Store(":memory:")
    c = client(s, billing="salary", monthly_amount=1200, billing_day=5, fee_pct=2)
    ms, _ = billing.month_bounds()
    work(s, ms + 3600, 40)
    sm = billing.summary(s, c)
    assert sm["is_job"] and sm["can_log_salary"] and not sm["can_invoice_hours"] and not sm["can_invoice_month"]
    assert sm["hours_month"] == 40 and sm["effective_rate"] == round(1176 / 40, 2)  # after the 2% transfer fee
    exp = sm["expected"][0]
    assert exp["gross"] == 1200 and exp["amount"] == 1176
    assert datetime.fromtimestamp(exp["when"]).day == 5
    assert billing.retainer_reminders(s) == []
    for make in (lambda: crm.build_invoice(s, c["id"], 0, 2**31), lambda: billing.retainer_invoice(s, c["id"])):
        try:
            make()
            raise AssertionError("a salaried job must not be invoiced")
        except ValueError:
            pass
    assert s.q("SELECT * FROM invoices") == []


def test_salary_logged_once_per_month_and_counts_as_earnings():
    s = Store(":memory:")
    c = client(s, billing="salary", monthly_amount=1000, billing_day=1)
    p = billing.log_salary(s, c["id"])
    assert p["amount"] == 1000 and "Salary" in p["note"]
    sm = billing.summary(s, c)
    assert sm["salary_received"] and not sm["can_log_salary"] and sm["expected"] == []
    assert "received" in sm["detail"] and sm["paid_month"] == 1000
    try:
        billing.log_salary(s, c["id"])
        raise AssertionError("second salary in one month")
    except ValueError:
        pass
    s.soft_delete("payments", p["id"])  # deleting the payment makes the month expected again
    assert billing.summary(s, c)["can_log_salary"]
    assert billing.log_salary(s, c["id"], amount=1100)["amount"] == 1100  # a bonus month


def test_log_salary_rejects_non_jobs():
    s = Store(":memory:")
    c = client(s, billing="hourly", rate=20)
    try:
        billing.log_salary(s, c["id"])
        raise AssertionError("only salaried jobs")
    except ValueError:
        pass
