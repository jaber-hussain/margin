from datetime import datetime

from margin import billing, crm, insights
from margin.db import Store, now_ts


def setup():
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "billing": "monthly",
                              "monthly_amount": 750, "match": "tellajob", "currency": "USD"})
    sara = s.insert("clients", {"name": "Sara", "company": "ClinicCo", "stage": "won", "billing": "upwork_hourly",
                                "rate": 25, "fee_pct": 10, "match": "clinic-bot", "currency": "USD"})
    omar = s.insert("clients", {"name": "Omar", "company": "ShopAI", "stage": "proposal", "source": "upwork", "value": 1200})
    s.insert("clients", {"name": "Lina", "company": "", "stage": "messaged", "source": "linkedin"})
    # Omar got a proposal 6 days ago and never answered
    s.x("INSERT INTO client_events(client_id, ts, kind, text) VALUES(?,?,?,?)", (omar["id"], now_ts() - 6 * 86400, "proposal", "sent"))
    ms, _ = billing.month_bounds()
    for c, title, hours in ((aj, "api.py - tellajob - Visual Studio Code", 10), (sara, "clinic-bot - Cursor", 4)):
        s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
            (ms + 3600, ms + 3600 + hours * 3600, "active", "code.exe", "VS Code", title))
    billing.log_platform_payment(s, sara["id"], 200, "Week 49")
    return s, aj, sara, omar


def test_facts_are_worked_out_in_code():
    s, aj, sara, omar = setup()
    f = insights.business_facts(s, target_rate=40)
    assert f["received_month"] == {"USD": 180.0} and f["fees_month"] == {"USD": 20.0}
    assert {c["name"] for c in f["waiting_reply"]} == {"Omar", "Lina"}
    assert [c["name"] for c in f["needs_followup"]] == ["Omar"]
    rates = {p["name"]: p["effective_rate"] for p in f["clients"]}
    assert rates == {"Pumpkindeal": 75.0, "ClinicCo": 22.5}
    assert {p["name"] for p in f["clients"] if p["below_target"]} == {"ClinicCo"}
    assert f["coming_total"] == {"USD": 750.0}


def test_context_only_has_what_the_question_is_about():
    s, *_ = setup()
    f = insights.business_facts(s, target_rate=40)
    money = insights.business_context("How much did I earn this month?", f)
    assert "received this month (after fees): USD 180" in money and "still coming in" in money
    assert "best paying per hour, highest first: Pumpkindeal USD 75/h, ClinicCo USD 22.50/h" in money
    assert "WAITING FOR A REPLY" not in money

    replies = insights.business_context("Which clients haven't replied?", f)
    assert "WAITING FOR A REPLY" in replies and "Omar (ShopAI): stage Proposal, last contact 6 days ago" in replies
    assert "NEEDS A FOLLOW-UP" in replies and "MONEY:" not in replies

    hours = insights.business_context("How many hours did I work for Pumpkindeal this week?", f)
    assert "Pumpkindeal (Monthly retainer)" in hours and "HOURS (counted from your timeline)" in hours

    other = insights.business_context("what did I note about the vector db?", f)
    assert other.count("\n") == 1  # just the one-line overview


def test_currencies_are_never_added_together():
    s, aj, sara, omar = setup()
    pk = s.insert("clients", {"name": "Bilal", "company": "LahoreSoft", "stage": "won", "billing": "salary",
                              "monthly_amount": 150000, "currency": "PKR"})
    billing.log_salary(s, pk["id"])
    f = insights.business_facts(s)
    assert f["received_month"] == {"USD": 180.0, "PKR": 150000.0}
    assert "PKR 150,000 + USD 180" in insights.business_context("total income this month?", f)


def test_weekly_report_figures():
    from datetime import date, timedelta
    s = Store(":memory:")
    monday = insights.week_start(date.today()) - timedelta(days=7)
    ws = insights._ts_of(monday)
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "billing": "upwork_hourly",
                              "rate": 30, "fee_pct": 10, "match": "tellajob", "currency": "USD"})
    # 6h of Tellajob work on Tuesday, 2h of other work, 3h the week before
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (ws + 86400 + 9 * 3600, ws + 86400 + 15 * 3600, "active", "code.exe", "VS Code", "api.py - tellajob"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (ws + 2 * 86400 + 9 * 3600, ws + 2 * 86400 + 11 * 3600, "active", "chrome.exe", "Chrome", "YouTube"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (ws - 5 * 86400, ws - 5 * 86400 + 3 * 3600, "active", "code.exe", "VS Code", "tellajob"))
    p = billing.log_platform_payment(s, aj["id"], 200, "Week 50")
    s.x("UPDATE payments SET ts=? WHERE id=?", (ws + 3 * 86400, p["id"]))
    t = s.add_task("Ship the RAG demo")
    s.x("UPDATE tasks SET done_at=? WHERE id=?", (ws + 4 * 86400, t["id"]))
    lead = s.insert("clients", {"name": "Lina", "stage": "found", "source": "linkedin"})
    s.x("UPDATE clients SET created_at=? WHERE id=?", (ws + 86400, lead["id"]))

    rep = insights.week_report(s, monday, target_rate=40)
    sec = {x["title"].split(":")[0]: x["items"] for x in rep["sections"]}
    assert sec["Work"][0] == "At the PC: 8.0h active (week before: 3.0h)"
    assert sec["Work"][1] == "Matched to clients and jobs: 6.0h"
    assert sec["Work"][2].startswith("Pumpkindeal: 6.0h (week before 3.0h), effective USD 27/h, below your USD 40/h target")
    assert sec["Money"][0] == "Received: USD 180 (after USD 20 in fees)"
    assert sec["Tasks done"] == ["Ship the RAG demo"]
    assert "New leads: 1" in sec["Clients and leads"] and rep["has_data"]
    text = insights.report_text(rep)
    assert text.startswith("Weekly report, ") and "MONEY" in text and "- Received: USD 180" in text
