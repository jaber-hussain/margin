from margin import app as app_mod
from margin import focus
from margin.config import Config
from margin.db import Store, now_ts


def make():
    cfg = Config()
    cfg.save = lambda: None
    return app_mod.Margin(cfg, Store(":memory:"), headless=True)


def act(s, start, secs, title, kind="active", app="Chrome"):
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (start, start + secs, kind, "chrome.exe", app, title))


def test_block_reports_focused_and_drifted_minutes(monkeypatch):
    m = make()
    monkeypatch.setattr(app_mod, "toast", lambda *a, **k: None)
    tid = m.store.add_task("Write Tellajob API docs")["id"]
    fs = m.focus_start({"task_id": tid, "minutes": 25})
    t0 = fs["start_ts"]
    act(m.store, t0, 15 * 60, "Tellajob API docs - Google Docs")
    act(m.store, t0 + 15 * 60, 4 * 60, "Funny cats - YouTube")
    act(m.store, t0 + 19 * 60, 2 * 60, "Away from keyboard", kind="away", app="")
    act(m.store, t0 + 21 * 60, 4 * 60, "api.md - tellajob - Visual Studio Code", app="VS Code")
    m.store.x("UPDATE focus_sessions SET planned_end=? WHERE id=?", (now_ts() - 1, fs["id"]))
    m.store.x("UPDATE focus_sessions SET start_ts=?, planned_end=? WHERE id=?", (t0, t0 + 25 * 60, fs["id"]))
    monkeypatch.setattr(app_mod.time, "time", lambda: t0 + 25 * 60 + 5)
    m._focus_tick()  # time is up: finished
    done = m.store.get("focus_sessions", fs["id"])
    assert (done["focused_secs"], done["drifted_secs"], done["away_secs"]) == (19 * 60, 4 * 60, 2 * 60)
    assert "19m focused, 4m drifted, 2m away" in m.store.get_task(tid)["notes"]
    assert focus.active(m.store) is None


def test_nudge_after_a_minute_on_a_distraction(monkeypatch):
    m = make()
    shown = []
    monkeypatch.setattr(app_mod, "toast", lambda title, body="", on_click=None: shown.append(title))
    m.focus_start({"title": "Deep work", "minutes": 50})

    class T:
        cur = None

    m.tracker = T()
    now = app_mod.time.time()
    m.tracker.cur = {"key": ("active", "chrome.exe", "Reddit - r/MachineLearning"), "start": now - 30, "last": now}
    m._focus_tick()
    assert shown == []  # only 30 seconds in
    m.tracker.cur["start"] = now - 90
    m._focus_tick()
    m._focus_tick()  # not twice in a row
    assert shown == ["🎯 Back to your focus block?"]
    assert focus.active(m.store)["nudges"] == 1


def test_only_one_block_at_a_time():
    m = make()
    m.focus_start({"minutes": 25})
    try:
        m.focus_start({"minutes": 25})
        raise AssertionError("second block allowed")
    except app_mod.ApiError:
        pass
    assert m.focus_stop()["end_ts"]
