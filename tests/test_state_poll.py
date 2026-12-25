from contextlib import closing
from datetime import datetime
from types import SimpleNamespace

from margin import activity
from margin.app import Margin
from margin.config import Config
from margin.db import Store, now_ts
from margin.server import build_routes


def test_poll_skips_only_unchanged_lists(monkeypatch):
    with closing(Store(":memory:")) as store:
        app = Margin(Config(), store, headless=True)
        route = next(fn for m, p, fn in build_routes(app) if m == "GET" and p.match("/api/state"))
        note = store.add_note("before")
        task = store.add_task("task")
        full = route({})
        token = full["list_version"]
        store.open_activity(now_ts(), "active", "", "", "")
        with monkeypatch.context() as patch:
            def unexpected(*args):
                raise AssertionError("Unchanged lists were loaded")

            patch.setattr(store, "list_notes", unexpected)
            patch.setattr(store, "list_tasks", unexpected)
            poll = route({"lists": token})
            assert full.keys() - poll.keys() == {"notes", "tasks"}
            assert poll["list_version"] == token
        for change in (
            lambda: store.update_note(note["id"], body="after"),
            lambda: store.update_note(note["id"], body="again"),
            lambda: store.delete_note(note["id"]),
            lambda: store.restore_note(note["id"]),
            lambda: store.set_done(task["id"], True),
            lambda: store.delete_task(task["id"]),
            lambda: store.restore_task(task["id"]),
        ):
            change()
            changed = route({"lists": token})
            assert changed["list_version"] != token
            assert changed["notes"] == store.list_notes()
            assert changed["tasks"] == route({})["tasks"]
            token = changed["list_version"]


def test_completed_task_expires_without_write(monkeypatch):
    with closing(Store(":memory:")) as store:
        app = Margin(Config(), store, headless=True)
        store.set_done(store.add_task("task")["id"], True)
        cutoff = store.list_tasks()[0]["done_at"] + 86400
        monkeypatch.setattr("margin.app.now_ts", lambda: cutoff)
        full = app.state()
        assert len(full["tasks"]) == 1
        monkeypatch.setattr("margin.app.now_ts", lambda: cutoff + 1)
        assert app.state(full["list_version"])["tasks"] == []


def test_external_edit_restart_and_backup(tmp_path):
    path = tmp_path / "test.db"
    backup = tmp_path / "backup.db"
    with closing(Store(path)) as store:
        store.set_kv("example", "saved")
        store.add_task("keep")
        token = store.list_version(0)
        with closing(Store(path)) as other:
            other.add_note("external")
        assert store.list_version(0) != token
        token = store.list_version(0)
        store.backup_to(backup)
    for file in (path, backup):
        with closing(Store(file)) as reopened:
            assert reopened.list_version(0) != token
            assert reopened.get_kv("example") == "saved"
            assert reopened.list_notes()[0]["body"] == "external"
            assert reopened.list_tasks()[0]["title"] == "keep"
            assert not reopened.q("SELECT name FROM main.sqlite_master WHERE name='list_revision' OR name LIKE 'watch_%'")


def test_active_seconds_clips_to_day_and_live_time(monkeypatch):
    with closing(Store(":memory:")) as store:
        app = Margin(Config(), store, headless=True)
        start, end = activity.day_bounds(datetime.now().date())
        monkeypatch.setattr("margin.app.now_ts", lambda: start + 100)
        assert app._activity_status()["active_today"] == 0
        for kind, left, right in (("active", -50, 10), ("idle", 10, 40), ("active", 40, 50),
                                  ("active", 110, 120)):
            aid = store.open_activity(start + left, kind, "", "", "")
            store.extend_activity(aid, start + right)
        aid = store.open_activity(start + 60, "active", "", "", "")
        store.extend_activity(aid, start + 65)
        app.tracker = SimpleNamespace(cur={"id": aid, "last": start + 105})
        assert app._activity_status()["active_today"] == 60
        assert len(store.activity_between(start, end)) == 5
