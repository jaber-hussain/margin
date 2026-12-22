import json
import time
from datetime import date, datetime

from margin import crm, toolkit
from margin.db import Store


def store():
    return Store(":memory:")


def test_pipeline_log_contact_moves_stage_and_schedules_followup():
    s = store()
    c = s.insert("clients", {"name": "Sara", "company": "Acme", "source": "upwork"})
    r = crm.log_contact(s, c["id"], "message", "Sent intro", follow_days=3)
    assert s.get("clients", c["id"])["stage"] == "messaged"
    assert r["task"]["title"] == "Follow up with Sara (Acme)" and r["task"]["client_id"] == c["id"]
    # a second message replaces the open follow-up instead of stacking
    crm.log_contact(s, c["id"], "proposal", "Sent proposal", follow_days=4)
    open_tasks = s.q("SELECT * FROM tasks WHERE client_id=? AND deleted_at IS NULL", (c["id"],))
    assert len(open_tasks) == 1
    assert s.get("clients", c["id"])["stage"] == "proposal"
    kinds = [e["kind"] for e in crm.events(s, c["id"])]
    assert kinds.count("stage") == 2


def test_followups_flag_silent_leads():
    s = store()
    c = s.insert("clients", {"name": "Old lead", "stage": "messaged"})
    s.x("UPDATE clients SET created_at=? WHERE id=?", (int(time.time()) - 10 * 86400, c["id"]))
    assert [f["name"] for f in crm.followups(s)] == ["Old lead"]


def test_waiting_lists_every_open_lead_oldest_first():
    s = store()
    now = int(time.time())
    old = s.insert("clients", {"name": "Daniel", "company": "Brightpath", "stage": "proposal"})
    crm.add_event(s, old["id"], "proposal", "Sent proposal", ts=now - 6 * 86400)
    booked = s.insert("clients", {"name": "Tom", "company": "Ledgerly", "stage": "call"})
    crm.add_event(s, booked["id"], "call", "Intro call", ts=now - 2 * 86400)
    s.add_task("Follow up with Tom (Ledgerly)", due_at=now + 86400, remind_at=now + 86400)
    s.x("UPDATE tasks SET client_id=? WHERE title LIKE 'Follow up with Tom%'", (booked["id"],))
    s.insert("clients", {"name": "Won", "stage": "won"})
    w = crm.waiting(s)
    assert [x["name"] for x in w] == ["Daniel", "Tom"]
    assert w[0]["last_kind"] == "Proposal sent" and w[0]["needs_followup"] and not w[0]["booked"]
    assert w[0]["nudge_at"] == w[0]["last_contact"] + 4 * 86400
    assert w[1]["booked"]["title"].startswith("Follow up with Tom") and not w[1]["needs_followup"]


def test_lead_suggestions_from_activity():
    s = store()
    now = int(time.time())
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (now - 600, now - 300, "active", "chrome.exe", "Chrome", "AI Chatbot Developer for Dental Clinic - Upwork - Google Chrome"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (now - 300, now - 100, "active", "chrome.exe", "Chrome", "Find Work - Upwork - Google Chrome"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (now - 100, now, "active", "chrome.exe", "Chrome", "(3) Jane Doe - Head of Ops - Acme | LinkedIn - Google Chrome"))
    sug = crm.lead_suggestions(s)
    titles = {x["title"] for x in sug}
    assert titles == {"AI Chatbot Developer for Dental Clinic", "Jane Doe - Head of Ops - Acme"}
    li = next(x for x in sug if x["source"] == "linkedin")
    c = crm.lead_from_suggestion(s, li["key"], "linkedin", li["title"])
    assert c["name"] == "Jane Doe" and c["company"] == "Acme"
    assert {x["source"] for x in crm.lead_suggestions(s)} == {"upwork"}
    crm.dismiss_lead(s, next(iter(crm.lead_suggestions(s)))["key"])
    assert crm.lead_suggestions(s) == []


def test_hours_and_invoice():
    s = store()
    c = s.insert("clients", {"name": "Ahmed", "company": "ClinicCo", "stage": "won", "rate": 30, "match": "clinic-bot, clinicco"})
    other = s.insert("clients", {"name": "X", "stage": "won", "match": "zzz-nothing"})
    start, end = crm.period_bounds("month")
    t = start + 3600
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (t, t + 2 * 3600, "active", "code.exe", "Visual Studio Code", "bot.py - clinic-bot - Visual Studio Code"))
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (t + 7200, t + 9000, "active", "chrome.exe", "Chrome", "YouTube"))
    hrs = crm.hours_by_client(s, start, end)
    assert hrs[c["id"]]["secs"] == 7200 and other["id"] not in hrs
    inv = crm.build_invoice(s, c["id"], start, end)
    lines = json.loads(inv["lines"])
    assert lines[0]["qty"] == 2.0 and lines[0]["rate"] == 30 and inv["total"] == 60.0
    assert inv["number"] == f"INV-{date.today().year}-001"
    assert crm.next_invoice_number(s).endswith("002")
    s.update("invoices", inv["id"], {"status": "sent"})
    assert crm.earnings(s)["outstanding"] == 60.0
    crm.mark_paid(s, inv["id"])
    e = crm.earnings(s)
    assert e["this_month"] == 60.0 and e["outstanding"] == 0
    html = crm.invoice_html(s.get("invoices", inv["id"]), c, {"name": "Me", "payment": "IBAN XX"})
    assert "INV-" in html and "60.00" in html and "IBAN XX" in html


def test_prompt_versions():
    s = store()
    p = toolkit.create_prompt(s, "Summarizer", "Summarize: {{input}}")
    toolkit.save_prompt(s, p["id"], None, "Summarize: {{input}}", None)  # unchanged -> no new version
    p2 = toolkit.save_prompt(s, p["id"], "Summarizer v2", "Summarize in 3 bullets: {{input}}", "nlp")
    assert p2["version"] == 2 and p2["name"] == "Summarizer v2"
    assert [v["version"] for v in toolkit.prompt_versions(s, p["id"])] == [2, 1]
    assert toolkit.render_prompt("Hi {{input}}!", "Sam") == "Hi Sam!"
    s.soft_delete("prompts", p["id"])
    assert s.rows("prompts") == []
    s.soft_delete("prompts", p["id"], undo=True)  # Undo brings it back with its versions
    assert len(s.rows("prompts")) == 1 and len(toolkit.prompt_versions(s, p["id"])) == 2


def test_reading_suggestions():
    s = store()
    now = int(time.time())
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (now - 900, now, "active", "chrome.exe", "Chrome", "[2405.01234] Better RAG with Small Models - Google Chrome"))
    sug = toolkit.reading_suggestions(s)
    assert sug and sug[0]["title"] == "[2405.01234] Better RAG with Small Models"


def app():
    from margin.modules_api import ModulesMixin

    class App(ModulesMixin):
        _lead_cache = (0.0, [])

        def changed(self):
            pass

    a = App()
    a.store = store()
    return a


def test_booked_followup_beats_an_undated_task():
    s = store()
    c = s.insert("clients", {"name": "Tom", "stage": "call"})
    undated = s.add_task("Read Tom's brief")
    dated = s.add_task("Call Tom", due_at=int(time.time()) + 86400, remind_at=int(time.time()) + 86400)
    for t in (undated, dated):
        s.x("UPDATE tasks SET client_id=? WHERE id=?", (c["id"], t["id"]))
    assert crm.waiting(s)[0]["booked"]["title"] == "Call Tom"


def test_clients_overview_has_unpaid_invoices_and_waiting_leads():
    a = app()
    won = a.store.insert("clients", {"name": "Hannah", "company": "Northwind", "stage": "won"})
    a.store.insert("clients", {"name": "Lina", "stage": "messaged"})
    for i, (status, due) in enumerate([("sent", 200), ("sent", 100), ("paid", 50), ("draft", 10)]):
        a.store.insert("invoices", {"client_id": won["id"], "number": f"INV-{i}", "issued_at": 1, "due_at": due, "status": status,
                                    "currency": "USD", "lines": "[]", "total": 10, "notes": ""})
    d = a.clients_overview()
    by_name = {c["name"]: c for c in d["clients"]}
    assert by_name["Hannah"]["unpaid"]["n"] == 2 and by_name["Hannah"]["unpaid"]["due_at"] == 100
    assert by_name["Lina"]["unpaid"] is None
    assert [w["name"] for w in d["waiting"]] == ["Lina"]


def test_milestone_and_hour_rule_deletes_can_be_undone():
    a = app()
    c = a.store.insert("clients", {"name": "Omar", "stage": "won", "billing": "fixed"})
    m = a.milestone_add(c["id"], {"title": "Deposit", "amount": 500})
    r = a.store.insert("hour_rules", {"client_id": c["id"], "words": "shopai"})
    a.milestone_delete(m["id"])
    a.hour_rule_delete(r["id"])
    d = a.client_detail(c["id"])
    assert d["billing"]["milestones"] == [] and d["rules"] == []
    a.milestone_delete(m["id"], undo=True)
    a.hour_rule_delete(r["id"], undo=True)
    d = a.client_detail(c["id"])
    assert [x["title"] for x in d["billing"]["milestones"]] == ["Deposit"] and len(d["rules"]) == 1


def test_earnings_never_add_different_currencies():
    s = store()
    now = int(time.time())
    for amount, cur in ((100, "USD"), (50, "usd"), (5000, "PKR")):
        s.insert("payments", {"ts": now, "amount": amount, "fee": 0, "currency": cur, "note": ""})
    e = crm.earnings(s, currency="USD")
    assert e["this_month"] == 150 and e["also"]["this_month"] == {"PKR": 5000}
    assert e["months"][-1]["total"] == 150 and e["last_month"] == 0 and e["also"]["last_month"] == {}


def test_coming_in_has_each_unpaid_invoice_once_and_what_has_no_invoice():
    from margin import billing

    a = app()
    a.profile = lambda: {"currency": "USD", "home_currency": ""}
    a._target_rate = lambda: 0
    fixed = a.store.insert("clients", {"name": "Hannah", "stage": "won", "billing": "fixed", "value": 1000, "currency": "USD"})
    m1 = a.milestone_add(fixed["id"], {"title": "Deposit", "amount": 400})
    m2 = a.milestone_add(fixed["id"], {"title": "Delivery", "amount": 600})
    sent = billing.invoice_milestone(a.store, m1["id"])
    billing.invoice_milestone(a.store, m2["id"])  # stays a draft
    a.store.update("invoices", sent["id"], {"status": "sent"})
    a.store.insert("clients", {"name": "RemoteCo", "stage": "won", "billing": "salary", "monthly_amount": 90000, "currency": "PKR"})
    d = a.desk()
    rows = {(x["client"], x["amount"], x["invoice"]) for x in d["coming_in"]}
    assert rows == {("Hannah", 400, sent["id"]), ("Hannah", 600, None), ("RemoteCo", 90000, None)}
    assert d["coming_by"] == {"USD": 1000, "PKR": 90000}
    assert d["chart"]["currency"] == "USD" and len(d["chart"]["months"]) == 6 and d["home"] is None
