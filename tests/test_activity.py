from margin.activity import Tracker, clean_title, scrub_title, summarize
from margin.db import Store


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make(samples):
    store = Store(":memory:")
    clock = Clock(1_800_000_000)
    it = iter(samples)
    idle = {"v": 0}
    tr = Tracker(store, enabled=lambda: True, own_pid=0, sampler=lambda: next(it), clock=clock, idle=lambda: idle["v"])
    return store, clock, tr, idle


def s(app, title="t"):
    return {"kind": "active", "exe": app.lower() + ".exe", "app": app, "title": title}


def test_tracker_merges_and_splits():
    samples = [s("Code", "a.py")] * 3 + [s("Chrome", "Upwork")] * 2 + [s("Code", "a.py")]
    store, clock, tr, idle = make(samples)
    for _ in samples:
        tr.step()
        clock.t += 2
    tr.close()
    rows = store.activity_between(0, 2_000_000_000)
    assert [(r["app"], r["end_ts"] - r["start_ts"]) for r in rows] == [("Code", 6), ("Chrome", 4), ("Code", 2)]


def test_tracker_idle_and_sleep_gap():
    samples = [s("Code")] * 10
    store, clock, tr, idle = make(samples)
    tr.step(); clock.t += 2
    idle["v"] = 999
    tr.step(); clock.t += 2
    tr.step()
    idle["v"] = 0
    clock.t += 3600  # laptop slept
    tr.step(); clock.t += 2
    tr.step()
    tr.close()
    rows = store.activity_between(0, 2_000_000_000)
    assert [r["kind"] for r in rows] == ["active", "away", "active"]
    assert rows[1]["end_ts"] - rows[1]["start_ts"] == 4  # sleep gap is not counted as away


def test_pause_stops_recording():
    store, clock, tr, idle = make([s("Code")] * 5)
    store.set_kv("activity_paused_until", str(int(clock.t) + 60))
    tr.step()
    assert store.activity_between(0, 2_000_000_000) == []


def test_forget():
    store, clock, tr, idle = make([s("Code")] * 50)
    for _ in range(20):
        tr.step(); clock.t += 60
    tr.forget(15)
    rows = store.activity_between(0, 2_000_000_000)
    assert max(r["end_ts"] for r in rows) <= clock.t - 15 * 60


def row(i, start, end, app, kind="active", title="x"):
    return {"id": i, "start_ts": start, "end_ts": end, "kind": kind, "exe": "", "app": app, "title": title}


def test_summarize_blocks():
    t = 1000
    rows = [
        row(1, t, t + 600, "Code", title="app.py - margin - Visual Studio Code"),
        row(2, t + 600, t + 620, "Chrome", title="Slack - Google Chrome"),      # quick switch
        row(3, t + 620, t + 1200, "Code", title="db.py - margin - Visual Studio Code"),
        row(4, t + 1200, t + 1500, "", kind="away", title="Away from keyboard"),
        row(5, t + 5000, t + 5600, "Chrome", title="Upwork - Google Chrome"),   # after PC off
    ]
    d = summarize(rows, 0, 10_000, 10_000)
    kinds = [(b["kind"], b["app"]) for b in d["blocks"]]
    assert kinds == [("active", "Code"), ("away", ""), ("off", ""), ("active", "Chrome")]
    code = d["blocks"][0]
    assert code["secs"] == 1200 and code["also"] == ["Chrome"]
    assert code["titles"][:2] == ["app.py - margin", "db.py - margin"]
    assert d["active_secs"] == 600 + 20 + 580 + 600
    assert d["apps"][0]["app"] == "Code"


def test_titles():
    assert clean_title("Upwork | Jobs and 3 more pages - Personal - Microsoft​ Edge", "Microsoft Edge") == "Upwork | Jobs"
    assert clean_title("Inbox - Gmail - Google Chrome", "Google Chrome") == "Inbox - Gmail"
    assert scrub_title("chrome.exe", "Something - Incognito") == "(private window)"
    assert scrub_title("keepassxc.exe", "Passwords.kdbx") == "(hidden)"
