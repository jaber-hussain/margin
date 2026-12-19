"""Focus blocks: 25 or 50 minutes on one task, checked against what was really on screen.

While a block runs, the window in front is compared with your distraction words (sites and apps you
named); staying on one for over a minute brings a gentle nudge. When the block ends, the timeline for its
span is split into focused and drifted minutes, saved with the block and noted on the task.
"""

from __future__ import annotations

from datetime import datetime

from .db import Store, now_ts

DEFAULT_DISTRACTIONS = "youtube, facebook, instagram, twitter, x.com, reddit, tiktok, netflix, whatsapp, linkedin feed"
NUDGE_AFTER = 60      # seconds on a distraction before the first nudge
NUDGE_EVERY = 300     # at most one nudge per 5 minutes


def words(raw: str) -> list[str]:
    return [w.strip().lower() for w in (raw or "").split(",") if w.strip()]


def is_distraction(text: str, distractions: list[str]) -> bool:
    t = (text or "").lower()
    return any(w in t for w in distractions)


def split_minutes(store: Store, start: int, end: int, distractions: list[str]) -> dict:
    """{focused, drifted, away} seconds between start and end, from the activity timeline."""
    out = {"focused": 0, "drifted": 0, "away": 0}
    for r in store.activity_between(start, end):
        secs = max(0, min(r["end_ts"], end) - max(r["start_ts"], start))
        if r["kind"] != "active":
            out["away"] += secs
        elif is_distraction(f"{r['app']} {r['title']}", distractions):
            out["drifted"] += secs
        else:
            out["focused"] += secs
    return out


def start(store: Store, task_id: int | None, title: str, minutes: int) -> dict:
    t = now_ts()
    return store.insert("focus_sessions", {"task_id": task_id, "title": title[:200], "start_ts": t,
                                           "planned_end": t + minutes * 60, "minutes": minutes})


def active(store: Store) -> dict | None:
    return store.one("SELECT * FROM focus_sessions WHERE end_ts IS NULL AND deleted_at IS NULL ORDER BY id DESC LIMIT 1")


def finish(store: Store, fs: dict, distractions: list[str], end: int | None = None) -> dict:
    end = min(end or now_ts(), fs["planned_end"])
    m = split_minutes(store, fs["start_ts"], end, distractions)
    store.update("focus_sessions", fs["id"], {"end_ts": end, "focused_secs": m["focused"], "drifted_secs": m["drifted"],
                                              "away_secs": m["away"]})
    if fs["task_id"]:
        task = store.get_task(fs["task_id"])
        if task:
            line = (f"Focus {datetime.fromtimestamp(fs['start_ts']):%d %b %H:%M}: {round(m['focused'] / 60)}m focused, "
                    f"{round(m['drifted'] / 60)}m drifted" + (f", {round(m['away'] / 60)}m away" if m["away"] >= 60 else ""))
            store.update_task(fs["task_id"], notes=(task["notes"] + "\n" if task["notes"] else "") + line)
    return {**store.get("focus_sessions", fs["id"]), **m}
