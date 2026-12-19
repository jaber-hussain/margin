import json

from margin import app as app_mod
from margin.config import Config
from margin.db import Store
from margin.phone import Phone


def test_poll_reads_messages_in_order(monkeypatch):
    p = Phone("https://ntfy.sh", "push-topic")
    lines = [{"id": "b2", "time": 200, "event": "message", "message": "buy milk"},
             {"id": "k1", "time": 150, "event": "keepalive"},
             {"id": "a1", "time": 100, "event": "message", "title": "", "message": "call Ahmed friday 4pm"}]
    seen = {}

    def fake(method, url, body=None, headers=None):
        seen["url"] = url
        return "\n".join(json.dumps(x) for x in lines).encode()

    monkeypatch.setattr(p, "_request", fake)
    msgs = p.poll("margin-in-abc", "1700000000")
    assert seen["url"] == "https://ntfy.sh/margin-in-abc/json?poll=1&since=1700000000"
    assert [m["id"] for m in msgs] == ["a1", "b2"]


def test_phone_messages_become_the_right_items(monkeypatch, tmp_path):
    cfg = Config()
    cfg.ai_enabled = False
    cfg.phone_enabled = False
    cfg.inbox_enabled, cfg.inbox_topic = True, "margin-in-test"
    cfg.save = lambda: None
    m = app_mod.Margin(cfg, Store(":memory:"), headless=True)
    monkeypatch.setattr(app_mod, "toast", lambda *a, **k: None)
    batches = [[{"id": "1", "time": 1, "title": "", "message": "call Ahmed friday 4pm"},
                {"id": "2", "time": 2, "title": "", "message": "note: vector db idea, try pgvector"},
                {"id": "3", "time": 3, "title": "", "message": "remind me to send the invoice"},
                {"id": "4", "time": 4, "title": "", "message": "lead: Sara, needs a support bot, upwork, $1500"}], []]
    polled = []

    class FakePhone:
        def poll(self, topic, since):
            polled.append(since)
            return batches[len(polled) - 1]

    monkeypatch.setattr(m, "_phone", lambda: FakePhone())
    assert m._inbox_tick(force=True) == 4
    tasks = {t["title"]: t for t in m.store.list_tasks()}
    assert any(t["remind_at"] for name, t in tasks.items() if "Ahmed" in name)   # a reminder with a time
    assert any("invoice" in name and not t["remind_at"] for name, t in tasks.items())  # no time: a task, not refused
    assert any("pgvector" in n["body"] for n in m.store.list_notes())
    assert m.store.q("SELECT name FROM clients")[0]["name"].startswith("Sara")
    assert m._inbox_tick(force=True) == 0 and polled[-1] == "4"  # the next poll starts after the last message


def test_rule_time_wins_when_the_model_counts_days_wrong(monkeypatch):
    from datetime import datetime, timedelta
    cfg = Config()
    cfg.save = lambda: None
    m = app_mod.Margin(cfg, Store(":memory:"), headless=True)
    m.ai_status = {"available": True}
    monkeypatch.setattr(m, "_ai_ready", lambda background=False: True)
    wrong = int((datetime.now() + timedelta(days=9)).timestamp())
    monkeypatch.setattr(app_mod.brain, "ai_capture", lambda ai, text, now: {
        "kind": "reminder", "title": "Call Ahmed", "when": wrong, "repeat": None, "repeat_label": ""})
    r = m.capture_ai("call Ahmed tuesday 4pm")
    when = datetime.fromtimestamp(r["when"])
    assert r["title"] == "Call Ahmed" and when.strftime("%a %H:%M") == "Tue 16:00" and r["when"] != wrong
