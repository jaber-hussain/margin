import json
import sqlite3
from contextlib import closing

import pytest

from margin import backup, config, db
from margin.app import Margin
from margin.server import ApiError, build_routes


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    return config.CONFIG_FILE


def test_fresh_install_is_opt_in(settings, monkeypatch):
    config.load_config()
    cfg = config.load_config()
    assert not any((cfg.phone_enabled, cfg.tracking_enabled, cfg.ai_enabled,
                    cfg.inbox_enabled, cfg.privacy_review_pending))
    with closing(db.Store(":memory:")) as store:
        app = Margin(cfg, store, headless=True)
        monkeypatch.setattr(app, "_phone", lambda: pytest.fail("unexpected phone connection"))
        store.add_task("private", remind_at=db.now_ts() + 3600)
        app.engine.sync_phone(force=True)
        for action in (app.phone_test, app.start_ai_setup, lambda: app.search("notes"),
                       lambda: app.update_settings({"tracking_enabled": "false"})):
            with pytest.raises(ApiError):
                action()
        app.update_settings({"tracking_enabled": True})
        assert config.load_config().tracking_enabled


def test_failed_write_does_not_activate_tracking(settings):
    cfg = config.load_config()
    settings.with_suffix(".tmp").mkdir()
    with closing(db.Store(":memory:")) as store:
        app = Margin(cfg, store, headless=True)
        with pytest.raises(OSError):
            app.update_settings({"tracking_enabled": True})
    assert not cfg.tracking_enabled
    assert not json.loads(settings.read_text(encoding="utf-8"))["tracking_enabled"]


def test_legacy_settings_survive_review_and_restart(settings):
    old = {"phone_enabled": True, "tracking_enabled": False, "ai_enabled": True,
           "ntfy_topic": "existing", "phone_hide_text": True, "offsite_key": "saved",
           "extra": {"custom": 23}, "unknown_preference": ["keep"], "theme": "dark"}
    settings.write_text(json.dumps(old), encoding="utf-8-sig")
    cfg = config.load_config()
    assert cfg.privacy_review_pending and config.load_config().privacy_review_pending
    with closing(db.Store(":memory:")) as store:
        app = Margin(cfg, store, headless=True)
        assert not app.state()["settings"]["onboarding_pending"]
        with pytest.raises(ApiError):
            app.finish_onboarding({"skip": True})
        app.update_settings({"privacy_review_pending": False})
    assert not config.load_config().privacy_review_pending
    saved = json.loads(settings.read_text(encoding="utf-8"))
    assert {k: saved[k] for k in old} == old


@pytest.mark.parametrize("existing", ["margin.db", "restore-pending.db", "backups"])
def test_existing_data_without_config_bypasses_setup(settings, existing):
    path = settings.parent / existing
    if existing == "backups":
        path.mkdir()
    else:
        with closing(db.Store(path)) as store:
            store.add_note("keep this")
    assert not config.load_config().onboarding_pending
    if existing != "backups":
        with closing(db.Store(path)) as store:
            assert store.list_notes()[0]["body"] == "keep this"


def test_practice_examples_are_read_only_on_replay(settings):
    cfg = config.load_config()
    with closing(db.Store(settings.parent / "margin.db")) as store:
        app = Margin(cfg, store, headless=True)
        app.finish_onboarding({"skip": True})
        store.add_note("keep this note")
        store.add_task("keep this task")
        before = settings.read_bytes()
        writes = store.conn.total_changes
        preview = next(fn for method, path, fn in build_routes(app)
                       if method == "POST" and path.fullmatch("/api/capture/preview"))
        assert preview({"text": "My favorite coffee shop"})["kind"] == "note"
        assert preview({"text": "todo: Buy coffee"})["kind"] == "task"
        reminder = preview({"text": "Call Mom tomorrow at 5pm"})
        assert reminder["kind"] == "reminder" and reminder["when"] is not None
        assert store.conn.total_changes == writes
        assert settings.read_bytes() == before
    assert not config.load_config().onboarding_pending


def test_skip_discards_draft_and_survives_restart(settings):
    cfg = config.load_config()
    assert cfg.onboarding_pending
    before = json.loads(settings.read_text(encoding="utf-8"))
    with closing(db.Store(settings.parent / "margin.db")) as store:
        app = Margin(config.load_config(), store, headless=True)
        app.finish_onboarding({"skip": True, "phone_enabled": True, "theme": "dark"})
    assert not config.load_config().onboarding_pending
    assert json.loads(settings.read_text(encoding="utf-8")) == {**before, "onboarding_pending": False}


def test_setup_saves_only_explicit_choices_once(settings):
    cfg = config.load_config()
    choices = dict(theme="dark", placement="left", work_start="08:30", work_end="16:45",
                   tracking_enabled=True, ai_enabled=False, phone_enabled=False, phone_hide_text=False)
    with closing(db.Store(":memory:")) as store:
        app = Margin(cfg, store, headless=True)
        for invalid in ({"work_end": "07:00"}, {"ai_enabled": "true"}, {"placement": "bottom"}):
            with pytest.raises(ApiError):
                app.finish_onboarding({**choices, **invalid})
            assert cfg.onboarding_pending and not cfg.tracking_enabled
        app.finish_onboarding({**choices, "ntfy_topic": "ignored"})
        with pytest.raises(ApiError):
            app.finish_onboarding({**choices, "phone_enabled": True})
    saved = config.load_config()
    assert not saved.onboarding_pending and not saved.privacy_review_pending
    assert saved.ntfy_topic != "ignored"
    assert all(getattr(saved, key) == value for key, value in choices.items())


@pytest.mark.parametrize("raw", ['{"theme":', '[]', '{"phone_enabled":"false"}'])
def test_damaged_preferences_never_get_overwritten(settings, raw):
    settings.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        config.load_config()
    assert settings.read_text(encoding="utf-8") == raw


def test_upgrade_snapshot_restores_committed_wal_and_survives_rotation(tmp_path, monkeypatch):
    path = tmp_path / "margin.db"
    with closing(db.Store(path)) as writer:
        writer.add_note("client details")
        writer.add_task("invoice")
        monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS + ["UPDATE tasks SET title='updated'"])
        with closing(db.Store(path)) as upgraded:
            assert upgraded.list_tasks()[0]["title"] == "updated"
            backup.backup_if_due(upgraded, "", keep=1)
            copies = backup.list_backups(upgraded, config.Config())
            snapshot, = [c for c in copies if c["kind"] == "before upgrade"]
    backup.stage_restore(tmp_path, snapshot["path"])
    backup.apply_pending_restore(tmp_path)
    with closing(sqlite3.connect(path)) as restored:
        assert restored.execute("SELECT title FROM tasks").fetchone()[0] == "invoice"
        assert restored.execute("SELECT body FROM notes").fetchone()[0] == "client details"
        assert restored.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) - 1


@pytest.mark.parametrize("disk_error", [False, True])
def test_failed_upgrade_preserves_database(tmp_path, monkeypatch, disk_error):
    path = tmp_path / "margin.db"
    with closing(db.Store(path)) as store:
        store.add_task("keep")
    version = len(db.MIGRATIONS)
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS + ["DELETE FROM tasks", "INVALID SQL"])
    if disk_error:
        def no_space(*args):
            raise OSError("disk full")
        monkeypatch.setattr(db.Store, "backup_to", no_space)
    with pytest.raises(OSError if disk_error else sqlite3.OperationalError):
        db.Store(path)
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == version
        assert con.execute("SELECT title FROM tasks").fetchone()[0] == "keep"
