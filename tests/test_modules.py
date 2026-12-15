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


def test_reading_suggestions():
    s = store()
    now = int(time.time())
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (now - 900, now, "active", "chrome.exe", "Chrome", "[2405.01234] Better RAG with Small Models - Google Chrome"))
    sug = toolkit.reading_suggestions(s)
    assert sug and sug[0]["title"] == "[2405.01234] Better RAG with Small Models"
