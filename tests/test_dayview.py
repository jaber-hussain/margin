from datetime import datetime

from margin import crm, dayview
from margin.db import Store

T0 = int(datetime(2026, 12, 17).astimezone().timestamp())
H = 3600


def row(s, hour, minutes, exe, title, app="App", kind="active"):
    a = int(T0 + hour * H)
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)", (a, a + minutes * 60, kind, exe, app, title))


def store():
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    return s, aj


def view(s):
    return dayview.day_view(s, T0, T0 + 24 * H, T0 + 24 * H)


def test_categories():
    c = dayview.category
    assert c("code.exe", "api.py - tellajob - Visual Studio Code", 1) == "client"
    assert c("zoom.exe", "Pumpkindeal weekly sync", 1) == "calls"
    assert c("chrome.exe", "Meet - abc-defg-hij - Google Chrome", None) == "calls"
    assert c("WindowsTerminal.exe", "pytest", None) == "coding"
    assert c("chrome.exe", "redirect_uri mismatch - Stack Overflow - Google Chrome", None) == "coding"
    assert c("chrome.exe", "Upwork - Find Work - Google Chrome", None) == "job"
    assert c("chrome.exe", "Gmail - Inbox", None) == "admin"


def test_day_shape_totals_and_time_without_a_client():
    s, aj = store()
    row(s, 9, 60, "code.exe", "api.py - tellajob - Visual Studio Code", "VS Code")
    row(s, 10, 30, "", "Away from keyboard", "", "away")
    row(s, 10.5, 30, "chrome.exe", "AI jobs - Upwork - Google Chrome", "Google Chrome")
    row(s, 11, 1, "notepad.exe", "todo", "Notepad")
    v = view(s)
    assert [(x["kind"], (x["end"] - x["start"]) // 60) for x in v["segments"]][:3] == [("client", 60), ("away", 30), ("job", 30)]
    assert v["categories"]["client"] == H and v["categories"]["job"] == 1800
    assert v["clients"] == [{"id": aj["id"], "name": "Pumpkindeal", "secs": H}] and v["client_secs"] == H
    assert [(g["words"], g["secs"]) for g in v["unsorted"]] == [("Upwork", 1800)]
    assert v["unsorted_rest"]["count"] == 1 and v["unsorted_secs"] == 1860


def test_sorting_time_clears_it_for_a_client_and_for_not_client_work():
    s, aj = store()
    row(s, 9, 30, "chrome.exe", "Orders - Shop admin - Google Chrome", "Google Chrome")
    row(s, 10, 30, "chrome.exe", "Cats - YouTube - Google Chrome", "Google Chrome")
    groups = {g["words"]: g for g in view(s)["unsorted"]}
    for a, b in groups["Shop admin"]["spans"]:
        crm.assign_span(s, a, b, aj["id"])
    for a, b in groups["YouTube"]["spans"]:
        crm.assign_span(s, a, b, None)
    v = view(s)
    assert v["unsorted"] == [] and v["unsorted_secs"] == 0 and v["client_secs"] == 1800


def test_client_meeting_is_never_time_without_a_client():
    s, aj = store()
    row(s, 9, 60, "chrome.exe", "Meet - abc-defg-hij - Google Chrome", "Google Chrome")
    s.x("INSERT INTO calendar_events(feed, uid, start_ts, end_ts, title, calendar, synced_at) VALUES('f','1',?,?,?,?,0)",
        (T0 + 9 * H, T0 + 9 * H + 1800, "Pumpkindeal sync", "Work"))
    v = view(s)
    assert v["client_secs"] == 1800 and v["unsorted_secs"] == 1800 and v["categories"]["calls"] == H


def test_margins_own_window_is_not_asked_about():
    s, _ = store()
    row(s, 9, 30, "margin", "Margin pad", "Margin")
    assert view(s)["unsorted_secs"] == 0


def test_assign_many_stretches_at_once_and_undo():
    from margin.modules_api import ModulesMixin

    class App(ModulesMixin):
        def changed(self):
            pass

    app = App()
    app.store, aj = store()
    row(app.store, 9, 30, "chrome.exe", "Orders - Shop admin - Google Chrome", "Google Chrome")
    row(app.store, 11, 30, "chrome.exe", "Items - Shop admin - Google Chrome", "Google Chrome")
    g = view(app.store)["unsorted"][0]
    res = app.activity_assign({"spans": g["spans"], "client_id": aj["id"], "words": g["words"], "exe": g["exe"]})
    assert len(res["overrides"]) == 2 and res["rule"] and view(app.store)["client_secs"] == H
    app.activity_unassign(res)
    assert view(app.store)["unsorted_secs"] == H and view(app.store)["client_secs"] == 0
