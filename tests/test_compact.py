from contextlib import closing
from datetime import datetime
from types import SimpleNamespace

from margin import activity
from margin.app import Margin
from margin.config import Config
from margin.db import Store, now_ts


def test_island_follows_pending_reminders_and_alerts_without_full_state(monkeypatch):
    with closing(Store(":memory:")) as store:
        app = Margin(Config(), store, headless=True)

        def unexpected_read(*args):
            raise AssertionError("The island should not load full lists or activity")

        for method in ("list_notes", "list_tasks", "activity_between"):
            monkeypatch.setattr(store, method, unexpected_read)
        now = now_ts()
        done = store.add_task("done", remind_at=now + 10)
        store.set_done(done["id"], True)
        gone = store.add_task("deleted", remind_at=now + 15)
        store.delete_task(gone["id"])
        later = store.add_task("later", remind_at=now + 3600, notes="private")
        first = store.add_task("first", remind_at=now + 60)
        assert app.compact_state()["next"] == {"title": "first", "remind_at": now + 60}
        store.update_task(first["id"], remind_at=None)
        alert = store.add_alert(first, now, missed=False)
        assert app.compact_state() == {
            "alert_count": 1, "alert_title": "first",
            "next": {"title": "later", "remind_at": later["remind_at"]},
        }
        store.ack_alert(alert["id"])
        store.set_done(later["id"], True)
        assert app.compact_state() == {"alert_count": 0, "alert_title": "", "next": None}


def test_strip_includes_overdue_tasks_and_live_activity():
    with closing(Store(":memory:")) as store:
        app = Margin(Config(placement="left"), store, headless=True)
        start, end = activity.day_bounds(datetime.now().date())
        store.add_task("overdue", due_at=start - 60)
        store.add_task("today", due_at=end - 1)
        store.add_task("tomorrow", due_at=end)
        store.add_task("unscheduled")
        store.set_done(store.add_task("done", due_at=start)["id"], True)
        aid = store.open_activity(start - 10, "active", "", "", "")
        app.tracker = SimpleNamespace(cur={"id": aid, "last": start + 10})
        store.extend_activity(aid, start + 1)
        summary = app.compact_state()
        assert summary["today"] == 2
        assert summary["active_today"] == app.state()["activity"]["active_today"]
        app.cfg.placement = "right"
        assert app.compact_state() == summary
