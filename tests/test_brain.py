import json
from datetime import datetime, timedelta, timezone

from margin import brain

TZ = timezone(timedelta(hours=5))
NOW = datetime(2026, 12, 15, 10, 0, tzinfo=TZ)


class FakeAI:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def chat_json(self, system, user, schema, **kw):
        self.calls.append(user)
        return self.reply if isinstance(self.reply, dict) else json.loads(self.reply)

    def chat(self, system, user, **kw):
        self.calls.append(user)
        return str(self.reply)


def test_ai_capture_reminder():
    ai = FakeAI({"kind": "reminder", "title": "ping Bilal about invoice", "when": "2026-12-17T14:00", "repeat": "none"})
    r = brain.ai_capture(ai, "thursday after lunch ping Bilal about the invoice", NOW)
    assert r["kind"] == "reminder" and r["title"] == "ping Bilal about invoice"
    assert datetime.fromtimestamp(r["when"], TZ) == datetime(2026, 12, 17, 14, 0, tzinfo=TZ)
    assert "Tuesday 15 December 2026, 10:00" in ai.calls[0]


def test_ai_capture_rejects_past_and_garbage():
    assert brain.ai_capture(FakeAI({"kind": "reminder", "title": "x", "when": "2026-12-14T09:00", "repeat": "none"}), "x", NOW) is None
    assert brain.ai_capture(FakeAI({"kind": "reminder", "title": "x", "when": "soon", "repeat": "none"}), "x", NOW) is None
    assert brain.ai_capture(FakeAI({"kind": "banana", "title": "x", "when": "", "repeat": "none"}), "x", NOW) is None


def test_ai_capture_weekly_repeat():
    ai = FakeAI({"kind": "reminder", "title": "send report", "when": "2026-12-21T10:00", "repeat": "weekly"})
    r = brain.ai_capture(ai, "har monday 10 baje report bhejna", NOW)
    assert r["repeat"] == "weekly:0" and r["repeat_label"] == "every Monday"


def summary_fixture():
    t = int(datetime(2026, 12, 15, 9, 0, tzinfo=TZ).timestamp())
    return {
        "active_secs": 3600, "away_secs": 0, "apps": [{"app": "Visual Studio Code", "secs": 3600}],
        "blocks": [
            {"kind": "active", "app": "Visual Studio Code", "start": t, "end": t + 3000, "secs": 3000,
             "titles": ["app.py - margin"], "also": ["Google Chrome"]},
            {"kind": "away", "app": "", "start": t + 3000, "end": t + 3600, "secs": 600, "titles": ["Away"], "also": []},
        ],
    }


def test_explain_day_validates_sessions():
    ai = FakeAI({
        "sessions": [
            {"label": "Building Margin pad", "start": "09:00", "end": "09:50", "category": "coding"},
            {"label": "bad", "start": "10:00", "end": "09:00", "category": "coding"},
            {"label": "Weird", "start": "nope", "end": "10:00", "category": "coding"},
        ],
        "summary": "Focused morning on Margin.",
        "standup": ["Built the pad"],
    })
    r = brain.explain_day(ai, summary_fixture(), "Tuesday")
    assert [s["label"] for s in r["sessions"]] == ["Building Margin pad"]
    assert r["sessions"][0]["minutes"] == 50
    assert r["by_category"] == [["coding", 50]]
    assert "app.py - margin" in ai.calls[0] and "quick looks: Google Chrome" in ai.calls[0]


def test_brief_and_ask_context():
    ai = FakeAI({"headline": "Big client day.", "bullets": ["Call Ahmed at 4 PM", "Resume Margin pad"]})
    tasks = [{"title": "Call Ahmed", "due_at": int(NOW.timestamp()) + 6 * 3600, "done_at": None}]
    b = brain.morning_brief(ai, NOW, tasks, [], summary_fixture(), None, [])
    assert b["headline"] == "Big client day." and len(b["bullets"]) == 2
    assert "Call Ahmed" in ai.calls[0]

    notes = [{"body": "Ahmed wants a WhatsApp chatbot, budget $800", "pinned": 0, "updated_at": 1},
             {"body": "grocery list", "pinned": 0, "updated_at": 2}]
    ctx = brain.build_ask_context("what budget did Ahmed mention?", NOW, notes, tasks, [("TODAY", summary_fixture(), None)])
    assert "budget $800" in ctx and "ACTIVITY TODAY" in ctx
    assert brain.ask(FakeAI("About $800."), "budget?", ctx) == "About $800."
