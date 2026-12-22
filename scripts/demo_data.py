"""Sample data for screenshots and design reviews: an invented week of a freelance AI engineer.

Never touches real data: it writes into the data folder of the process that calls it (scripts/demo_server.py
uses data-demo/). Call seed(app) once, inside a process whose clock is set to the demo "now".
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from margin import billing, brain, crm, insights, toolkit


def _ts(d: datetime) -> int:
    return int(d.timestamp())


def seed(app) -> None:
    s = app.store
    if s.get_kv("demo_seeded"):
        return
    now = datetime.now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    at = lambda days, h, m=0: _ts(day + timedelta(days=days, hours=h, minutes=m))  # noqa: E731

    app.profile_save({"name": "Jaber Hussain", "currency": "USD", "home_currency": "PKR", "target_rate": "25",
                      "about": "AI engineer: LLM apps, RAG, agents and WhatsApp bots for small businesses."})
    app.cfg.phone_enabled = False
    app.cfg.theme = "light"
    from margin import fx
    for back in (0, 30, 60, 90, 120, 150):
        fx.set_rate(s, "USD", "PKR", 279 + back / 30, day=(day - timedelta(days=back)).date().isoformat())

    # ------------------------------------------------------------ clients
    def client(**kw):
        c = s.insert("clients", {"currency": "USD", **kw})
        s.x("UPDATE clients SET created_at=? WHERE id=?", (at(-40, 10), c["id"]))
        return c

    pk = client(name="AJ", company="Pumpkindeal", source="referral", stage="won", billing="monthly", monthly_amount=750,
                billing_day=1, included_hours=40, rate=25, match="tellajob, pumpkindeal", contact="aj@pumpkindeal.example",
                notes="Backend and AI features for the Tellajob marketplace.")
    cc = client(name="Sara", company="ClinicCo", source="upwork", stage="won", billing="upwork_hourly", rate=30, fee_pct=10,
                weekly_limit=20, match="clinic-bot, clinicco", notes="WhatsApp booking bot for three dental clinics.")
    sa = client(name="Omar", company="ShopAI", source="upwork", stage="won", billing="upwork_fixed", value=1200, fee_pct=10,
                match="shop-ai, shopai", notes="Product search with RAG over 40k items.")
    rc = client(name="Bilal", company="RemoteCo", source="linkedin", stage="won", billing="salary", monthly_amount=1500,
                billing_day=28, fee_pct=1, match="remoteco", notes="Part-time ML engineer, 20 h/week.")
    nw = client(name="Hannah", company="Northwind Legal", source="email", stage="won", billing="fixed", value=2000,
                match="northwind", notes="Contract review assistant.")
    leads = [("Lina Park", "Voxa", "linkedin", "messaged", 4, 2500, "Voice agent for a call centre."),
             ("Daniel", "Brightpath", "upwork", "proposal", 6, 1800, "RAG chatbot over policy documents."),
             ("Real estate agent bot", "", "upwork", "found", 1, 900, "LangChain agent that answers listing questions."),
             ("Mei", "Studio Nine", "referral", "replied", 1, 1200, "Image tagging pipeline."),
             ("Tom", "Ledgerly", "upwork", "call", 2, 3000, "Invoice extraction with an LLM.")]
    lead_ids = {}
    for name, company, source, stage, ago_days, value, need in leads:
        c = client(name=name, company=company, source=source, stage=stage, value=value, notes=need)
        crm.add_event(s, c["id"], {"messaged": "message", "proposal": "proposal", "replied": "reply", "call": "call"}.get(stage, "note"),
                      need, ts=at(-ago_days, 11))
        lead_ids[name] = c["id"]
    client(name="Kevin", company="Quickcart", source="upwork", stage="lost", value=600, notes="Went with a cheaper offer.")

    # milestones, invoices, payments
    m1 = billing.add_milestone(s, sa["id"], "RAG prototype", 500)
    for st in ("funded", "submitted", "paid"):
        billing.set_milestone_status(s, m1["id"], st)
    m2 = billing.add_milestone(s, sa["id"], "Production launch", 700)
    billing.set_milestone_status(s, m2["id"], "funded")
    billing.set_milestone_status(s, m2["id"], "submitted")
    d1 = billing.add_milestone(s, nw["id"], "50% deposit", 1000)
    inv = billing.invoice_milestone(s, d1["id"])
    s.update("invoices", inv["id"], {"status": "sent", "issued_at": at(-24, 10), "due_at": at(-10, 10)})
    billing.add_milestone(s, nw["id"], "50% on delivery", 1000)
    rinv = billing.retainer_invoice(s, pk["id"])
    s.update("invoices", rinv["id"], {"status": "sent"})
    for months_back, amount, who, note in ((5, 1450, pk, "Retainer"), (4, 1980, pk, "Retainer + extra hours"),
                                           (3, 2350, rc, "Salary"), (2, 2900, cc, "Upwork, 4 weeks"), (1, 3100, rc, "Salary")):
        p = s.insert("payments", {"client_id": who["id"], "ts": at(-30 * months_back, 12), "amount": amount, "currency": "USD", "note": note})
    billing.log_platform_payment(s, cc["id"], 540, "Upwork, week of 7 Dec", ts=at(-2, 14))
    s.x("UPDATE payments SET ts=? WHERE note LIKE 'Milestone: RAG%'", (at(-5, 16),))

    # ------------------------------------------------------------ tasks
    def task(title, **kw):
        t = s.add_task(title, due_at=kw.get("due"), remind_at=kw.get("remind"), repeat=kw.get("repeat"),
                       notes=kw.get("notes", ""), client_id=kw.get("client"))
        extra = {k: kw[k] for k in ("planned_day", "plan_order", "estimate_min", "doing") if k in kw}
        if extra:
            s.update_task(t["id"], **extra)
        if kw.get("done"):
            s.x("UPDATE tasks SET done_at=? WHERE id=?", (kw["done"], t["id"]))
        return t

    today_iso = day.date().isoformat()
    task("Send the revised quote to Northwind", due=at(-1, 17), client=nw["id"])
    task("Review Sara's booking flow changes", due=at(0, 17, 30), remind=at(0, 17, 30), client=cc["id"],
         planned_day=today_iso, plan_order=1, estimate_min=60)
    task("Fix the Tellajob login redirect", planned_day=today_iso, plan_order=0, estimate_min=90, doing=1, client=pk["id"])
    task("Write the ShopAI launch checklist", planned_day=today_iso, plan_order=2, estimate_min=45, client=sa["id"])
    task("Call Daniel about the Brightpath proposal", due=at(1, 11), remind=at(1, 11), client=lead_ids["Daniel"])
    task("Update portfolio with the ShopAI case study", due=at(2, 10))
    task("Renew the domain for jaber.dev", due=at(5, 12))
    task("Read the new embeddings paper")
    task("Clean up the agent eval scripts")
    task("Weekly standup notes", due=at(4, 10), remind=at(4, 10), repeat="weekly:0")
    task("Deploy the clinic bot to staging", done=at(0, 13, 10), client=cc["id"])
    task("Reply to Mei with a rough estimate", done=at(0, 11, 40))

    for body, color, pinned in (
            ("Rates for 2027: hourly 30 USD, retainers from 900/month. Upwork stays at 25 for repeat clients.", "yellow", 1),
            ("Ideas for posts: 1) RAG over messy PDFs 2) WhatsApp bots that book appointments 3) evals that matter", "purple", 1),
            ("Northwind wants citations in every answer, with page numbers.", "blue", 0),
            ("pgvector: HNSW index made search 6x faster on 40k rows", "green", 0),
            ("Ask AJ about the January scope before the retainer renews", "pink", 0),
            ("Groceries: rice, daal, tea", "yellow", 0)):
        n = s.add_note(body, color=color)
        s.x("UPDATE notes SET pinned=?, updated_at=? WHERE id=?", (pinned, at(-1, 9), n["id"]))

    # ------------------------------------------------------------ timeline (this week)
    def act(start, minutes, exe, app_name, title, kind="active"):
        s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
            (start, start + minutes * 60, kind, exe, app_name, title))

    plan = [(9, 5, 40, "code.exe", "VS Code", "auth.py - tellajob - Visual Studio Code"),
            (9, 45, 25, "chrome.exe", "Chrome", "OAuth redirect_uri mismatch - Stack Overflow - Google Chrome"),
            (10, 10, 45, "code.exe", "VS Code", "auth.py - tellajob - Visual Studio Code"),
            (10, 55, 5, "", "", "Away from keyboard", "away"),
            (11, 0, 30, "zoom.exe", "Zoom", "Pumpkindeal weekly sync"),
            (11, 30, 15, "slack.exe", "Slack", "pumpkindeal - Slack"),
            (11, 45, 50, "", "", "Lunch", "away"),
            (12, 35, 55, "code.exe", "VS Code", "bot.py - clinic-bot - Visual Studio Code"),
            (13, 30, 20, "WindowsTerminal.exe", "Terminal", r"PS D:\work\clinic-bot> pytest"),
            (13, 50, 40, "chrome.exe", "Chrome", "Upwork - Find Work - AI chatbot developer - Google Chrome"),
            (14, 30, 30, "code.exe", "VS Code", "search.py - shop-ai - Visual Studio Code"),
            (15, 0, 25, "zoom.exe", "Zoom", "Intro call - Ledgerly"),
            (15, 25, 40, "notion.exe", "Notion", "ShopAI launch checklist"),
            (16, 5, 15, "chrome.exe", "Chrome", "Gmail - Inbox - Google Chrome")]
    for back in (3, 2, 1, 0):
        for h, mi, mins, exe, a, title, *kind in plan:
            st = at(-back, h, mi)
            if st + mins * 60 > _ts(now):
                mins = max(1, (_ts(now) - st) // 60)
            if st < _ts(now):
                act(st, mins, exe, a, title, *kind)
    for back in range(7, 12):  # last week, for the weekly report
        for h, mi, mins, exe, a, title, *kind in plan[:9]:
            act(at(-back, h, mi), mins, exe, a, title, *kind)

    for back, h, mi, mins, title in ((0, 11, 0, 30, "Pumpkindeal weekly sync"), (0, 15, 0, 25, "Intro call - Ledgerly"),
                                     (1, 16, 0, 45, "ClinicCo demo"), (-1, 11, 0, 30, "Brightpath follow-up")):
        s.x("INSERT INTO calendar_events(feed, uid, start_ts, end_ts, title, calendar, synced_at) VALUES(?,?,?,?,?,?,?)",
            ("feed0:demo", f"{title}@{back}", at(-back, h, mi), at(-back, h, mi + mins), title, "Work", _ts(now)))

    # the day explained (as the local AI would)
    summary = app.activity_day(today_iso)
    result = {
        "sessions": [
            {"label": "Fixing Tellajob OAuth redirect", "start": "09:05", "end": "10:55", "minutes": 110, "category": "client work"},
            {"label": "Pumpkindeal weekly sync", "start": "11:00", "end": "11:45", "minutes": 45, "category": "communication"},
            {"label": "Clinic bot tests and deploy", "start": "12:35", "end": "13:50", "minutes": 75, "category": "coding"},
            {"label": "Looking for AI chatbot jobs on Upwork", "start": "13:50", "end": "14:30", "minutes": 40, "category": "job hunting"},
            {"label": "ShopAI search tuning", "start": "14:30", "end": "15:00", "minutes": 30, "category": "client work"},
            {"label": "Intro call with Ledgerly", "start": "15:00", "end": "15:25", "minutes": 25, "category": "communication"},
            {"label": "ShopAI launch checklist", "start": "15:25", "end": "16:05", "minutes": 40, "category": "admin"}],
        "summary": "A client-heavy day: most of the morning went into the Tellajob login redirect, the afternoon into the "
                   "clinic bot and ShopAI, with two calls and 40 minutes of job hunting. Focused, with one long lunch break.",
        "standup": ["[Pumpkindeal] Fixed the OAuth redirect mismatch on Tellajob login (#142)",
                    "[ClinicCo] Booking bot tests pass; deployed to staging",
                    "[ShopAI] Tuned search ranking; started the launch checklist",
                    "Intro call with Ledgerly about invoice extraction"],
        "shipped": [{"client": "Pumpkindeal", "items": ["Fix OAuth redirect_uri on login (#142)", "Add tests for token refresh"]},
                    {"client": "ClinicCo", "items": ["Retry failed WhatsApp sends", "Deploy script for staging"]}],
        "commits": 4, "github": 0,
    }
    by_cat: dict = {}
    for x in result["sessions"]:
        by_cat[x["category"]] = by_cat.get(x["category"], 0) + x["minutes"]
    result["by_category"] = sorted(([k, v] for k, v in by_cat.items()), key=lambda kv: -kv[1])
    fp_lines = brain.day_log_lines(summary)
    s.set_kv(f"explain:{today_iso}", json.dumps({"fp": brain.day_fingerprint(fp_lines), "at": _ts(now), "result": result}))
    result.pop("commits")  # older explanation keeps today's fingerprint simple

    s.set_kv("brief:" + today_iso, json.dumps({
        "headline": "Two client calls and the Tellajob fix: keep the afternoon for ShopAI.",
        "bullets": ["Northwind's quote was due yesterday: send it first", "Review Sara's booking flow before 5:30 PM",
                    "Daniel hasn't replied to the Brightpath proposal in 6 days: a short follow-up"],
        "at": at(0, 9, 2), "dismissed": False}))

    # last week's report
    monday = insights.week_start(day.date()) - timedelta(days=7)
    rep = insights.week_report(s, monday, target_rate=25)
    rep.update(summary="Last week was solid: 31 hours of client work, mostly Pumpkindeal and the clinic bot, and USD 540 "
                       "came in from Upwork. ClinicCo pays below your 25 USD/h target after fees. Northwind's deposit "
                       "invoice is overdue, and two leads are waiting for a follow-up.", at=_ts(now), seen=False)
    s.set_kv("weekly:" + rep["week"], json.dumps(rep))

    # meeting notes from this morning's call
    lines = [{"t": 2, "who": "You", "text": "Morning AJ, the login redirect fix is ready for review."},
             {"t": 9, "who": "Them", "text": "Great. Can we also get the job alerts email out before the holidays?"},
             {"t": 17, "who": "You", "text": "Yes, I can have a first version by Tuesday."},
             {"t": 24, "who": "Them", "text": "Perfect. And send me the hours for December when you can."}]
    s.insert("meeting_notes", {
        "title": "Pumpkindeal weekly sync", "start_ts": at(0, 11), "end_ts": at(0, 11, 30), "client_id": pk["id"], "status": "done",
        "transcript": json.dumps(lines), "summary": "Login fix is ready for review. AJ wants the job alerts email before the "
                                                     "holidays and the December hours.",
        "decisions": json.dumps(["Job alerts email ships before the holidays"]),
        "actions": json.dumps([{"title": "First version of the job alerts email", "owner": "me", "due": "Tuesday"},
                               {"title": "Send AJ the December hours", "owner": "me", "due": ""},
                               {"title": "Review the login fix", "owner": "them", "due": ""}])})

    # ------------------------------------------------------------ tools
    toolkit.create_prompt(s, "Proposal opener", "You are writing the first two lines of an Upwork proposal for {job}...",
                          "upwork, writing")
    toolkit.create_prompt(s, "RAG answer with citations", "Answer only from the context. Cite page numbers like [p. 4]...",
                          "rag, northwind")
    toolkit.create_prompt(s, "Standup from commits", "Turn these commit messages into three standup bullets...", "standup")
    for title, lang, body, tags in (("pgvector HNSW index", "sql", "CREATE INDEX ON items USING hnsw (embedding vector_cosine_ops);", "postgres"),
                                    ("Retry with backoff", "python", "for i in range(5):\n    try: return send()\n    except Timeout: sleep(2 ** i)", "python"),
                                    ("Ollama chat call", "python", "requests.post('http://localhost:11434/api/chat', json=...)", "llm")):
        s.insert("snippets", {"title": title, "lang": lang, "body": body, "tags": tags})
    for title, status, model, metrics in (("Chunk size for policy PDFs", "done", "nomic-embed-text", "recall@5: 0.81 (512) vs 0.74 (1024)"),
                                          ("Reranker on ShopAI search", "running", "bge-reranker", "nDCG@10: 0.62 -> 0.71 so far"),
                                          ("Gemma vs Llama for booking intents", "planned", "gemma4:12b", "")):
        s.insert("experiments", {"title": title, "status": status, "model": model, "metrics": metrics})
    for title, status, minutes in (("Lost in the Middle: how LLMs use long contexts", "reading", 35),
                                   ("Evaluating RAG pipelines in practice", "to-read", 20),
                                   ("Matryoshka embeddings explained", "done", 15),
                                   ("Building reliable WhatsApp bots", "to-read", 12)):
        s.insert("reading", {"title": title, "status": status, "minutes": minutes, "link": "https://example.com"})

    app.cfg.save()
    s.set_kv("demo_seeded", "1")
