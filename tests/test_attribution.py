from margin import crm
from margin.db import Store


def row(s, start, hours, exe, title, app="App"):
    s.x("INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
        (start, start + int(hours * 3600), "active", exe, app, title))


def test_workspace_from_editor_and_terminal_titles():
    assert crm.workspace_of("Code.exe", "api.py - tellajob - Visual Studio Code") == "tellajob"
    assert crm.workspace_of("Cursor.exe", "● main.ts - shop-ai [WSL: Ubuntu] - Cursor") == "shop-ai"
    assert crm.workspace_of("code.exe", "tellajob - Visual Studio Code") == "tellajob"
    assert crm.workspace_of("code.exe", "Welcome - Visual Studio Code") == "Welcome"
    assert crm.workspace_of("code.exe", "main.py - Visual Studio Code") == ""
    assert crm.workspace_of("WindowsTerminal.exe", r"PS D:\workplace\margin>") == "margin"
    assert crm.workspace_of("mintty.exe", "MINGW64:/d/workplace/tellajob") == "tellajob"
    assert crm.workspace_of("chrome.exe", "Orders - Pumpkindeal admin") == ""


def test_correction_beats_keywords_and_rule_applies_later():
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    sara = s.insert("clients", {"name": "Sara", "company": "ClinicCo", "stage": "won", "match": "clinic-bot"})
    day1, day2 = 1_800_000_000, 1_800_000_000 + 86400
    row(s, day1, 1, "chrome.exe", "Orders - Pumpkindeal Admin - Google Chrome")   # no keyword: not counted
    row(s, day1 + 3600, 2, "code.exe", "api.py - tellajob - Visual Studio Code")    # keyword: AJ
    assert {k: v["secs"] for k, v in crm.hours_by_client(s, day1, day1 + 86400).items()} == {aj["id"]: 7200}

    # "those 40 minutes in Chrome were Pumpkindeal", learned as a rule (which then also covers the rest of that
    # Chrome window); half an hour of the VS Code time was really Sara's
    crm.assign_span(s, day1, day1 + 2400, aj["id"], words="pumpkindeal admin", exe="chrome.exe")
    crm.assign_span(s, day1 + 3600, day1 + 5400, sara["id"])
    h = crm.hours_by_client(s, day1, day1 + 86400)
    assert h[aj["id"]]["secs"] == 3600 + 5400 and h[sara["id"]]["secs"] == 1800

    # the next day, the same kind of Chrome window counts for Pumpkindeal by itself
    row(s, day2, 0.5, "chrome.exe", "Customers - Pumpkindeal Admin - Google Chrome")
    row(s, day2 + 3600, 0.5, "firefox.exe", "Pumpkindeal Admin")  # other app: the rule is for Chrome only
    assert crm.hours_by_client(s, day2, day2 + 86400)[aj["id"]]["secs"] == 1800


def test_not_client_work_takes_time_away():
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    t = 1_800_000_000
    row(s, t, 2, "code.exe", "notes.md - tellajob - Visual Studio Code")
    crm.assign_span(s, t, t + 3600, None)
    assert crm.hours_by_client(s, t, t + 86400)[aj["id"]]["secs"] == 3600


def test_block_labels_and_folder_suggestions():
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    t = crm.now_ts() - 3 * 3600
    row(s, t, 1, "code.exe", "api.py - tellajob - Visual Studio Code", app="VS Code")
    row(s, t + 3600, 1, "code.exe", "train.py - shop-ai - Visual Studio Code", app="VS Code")
    blocks = [{"kind": "active", "start": t, "end": t + 3600, "secs": 3600, "titles": ["api.py - tellajob"], "exe": "code.exe"},
              {"kind": "active", "start": t + 3600, "end": t + 7200, "secs": 3600, "titles": ["train.py - shop-ai"], "exe": "code.exe"}]
    crm.label_blocks(s, blocks, t, t + 7200)
    assert (blocks[0]["client"], blocks[0]["suggest"]) == ("Pumpkindeal", "tellajob")
    assert (blocks[1]["client"], blocks[1]["suggest"]) == ("", "shop-ai")
    folders = crm.recent_workspaces(s)
    assert {(f["name"], f["client_id"]) for f in folders} == {("tellajob", aj["id"]), ("shop-ai", None)}


def test_suggested_words():
    assert crm.suggest_words("chrome.exe", "Orders - Pumpkindeal Admin") == "Pumpkindeal Admin"
    assert crm.suggest_words("code.exe", "api.py - tellajob") == "tellajob"
    assert crm.suggest_words("slack.exe", "general - Tellajob team") == "general"
