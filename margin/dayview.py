"""The Time screen's facts for one day: a colour-coded shape of the day, hours per client, and the time that
still has no client. All worked out here with plain rules, so it works at once and without the local model.
"""

from __future__ import annotations

import re

from . import crm
from .activity import clean_title
from .db import Store

CATEGORIES = ["client", "coding", "calls", "job", "admin"]
BUCKET = 150        # seconds per slice when drawing the bar: short app switches don't turn it into noise
MIN_GROUP = 120     # stretches without a client shorter than this in total are gathered into one line

_CALL_EXES = {"zoom.exe", "ms-teams.exe", "teams.exe", "webex.exe", "webexmta.exe", "ciscocollabhost.exe", "skype.exe"}
_CALL_TITLE = re.compile(r"\bgoogle meet\b|^meet\s+[-–]\s|\bzoom (?:meeting|workplace)\b|\bmicrosoft teams (?:meeting|call)\b", re.I)
_JOB_TITLE = re.compile(r"\b(?:upwork|linkedin|fiverr|freelancer\.com|toptal|wellfound|contra|indeed|glassdoor)\b", re.I)
_CODE_TITLE = re.compile(r"\b(?:github|gitlab|bitbucket|stack overflow|localhost|hugging ?face|pypi|npm)\b|127\.0\.0\.1", re.I)
_OWN_EXES = {"margin", "margin.exe"}


def category(exe: str, title: str, client_id: int | None) -> str:
    """What kind of time a window is. A call is a call even with a client; otherwise the client comes first."""
    exe = (exe or "").lower()
    if exe in _CALL_EXES or _CALL_TITLE.search(title or ""):
        return "calls"
    if client_id is not None:
        return "client"
    if exe in crm.EDITORS or exe in crm.TERMINALS or _CODE_TITLE.search(title or ""):
        return "coding"
    if _JOB_TITLE.search(title or ""):
        return "job"
    return "admin"


def _pieces(att: crm.Attribution, row: dict, busy: list, start: int, end: int) -> list[tuple[bool, int | None, int, int]]:
    """One active row as [(decided, client_id, s, e)]. Client meetings win over the window, as in the hours."""
    s, e = max(row["start_ts"], start), min(row["end_ts"], end)
    if e <= s:
        return []
    out = []
    for cid, a, b in busy:
        lo, hi = max(a, s), min(b, e)
        if lo < hi:
            out.append((True, cid, lo, hi))
    free = crm._minus((s, e), crm._merge([(a, b) for _, a, b in busy]))
    given = []
    for cid, a, b in att.split(row, start, end):
        for lo, hi in crm._minus((a, b), crm._merge([(x, y) for _, x, y in busy])):
            out.append((True, cid, lo, hi))
            given.append((lo, hi))
    given = crm._merge(given)
    for f in free:
        out += [(False, None, lo, hi) for lo, hi in crm._minus(f, given)]
    return out


def day_view(store: Store, start: int, end: int, now: int) -> dict:
    end = min(end, now)
    won = [c for c in store.rows("clients") if c["stage"] == "won"]
    att = crm.Attribution(store, start, end, won)
    busy = []
    for cid, a, b, _ in att.meetings:  # two meetings at once count once
        for x, y in crm._minus((a, b), crm._merge([(p, q) for _, p, q in busy])):
            if cid in att.clients:
                busy.append((cid, x, y))

    cats = dict.fromkeys(CATEGORIES, 0)
    buckets: dict[int, dict[str, int]] = {}
    groups: dict[tuple[str, str], dict] = {}

    def paint(kind: str, a: int, b: int) -> None:
        while a < b:
            i = (a - start) // BUCKET
            stop = min(b, start + (i + 1) * BUCKET)
            slot = buckets.setdefault(i, {})
            slot[kind] = slot.get(kind, 0) + (stop - a)
            a = stop

    for r in store.activity_between(start, end):
        s, e = max(r["start_ts"], start), min(r["end_ts"], end)
        if e <= s:
            continue
        if r["kind"] != "active":
            paint("away", s, e)
            continue
        for decided, cid, a, b in _pieces(att, r, busy, start, end):
            cat = category(r["exe"], r["title"], cid)
            cats[cat] += b - a
            paint(cat, a, b)
            if decided or (r["exe"] or "").lower() in _OWN_EXES:
                continue
            words = crm.suggest_words(r["exe"], clean_title(r["title"], r["app"]))
            g = groups.setdefault(((r["exe"] or "").lower(), words.lower()),
                                  {"exe": r["exe"], "app": r["app"], "words": words, "secs": 0, "spans": []})
            g["secs"] += b - a
            g["spans"].append((a, b))

    segments: list[dict] = []
    for i in sorted(buckets):
        slot = buckets[i]
        if sum(slot.values()) * 4 < BUCKET and i != max(buckets):
            continue  # hardly anything recorded in this slice
        kind = max(slot, key=lambda k: slot[k])
        a, b = start + i * BUCKET, min(start + (i + 1) * BUCKET, end)
        if segments and segments[-1]["kind"] == kind and segments[-1]["end"] == a:
            segments[-1]["end"] = b
        else:
            segments.append({"kind": kind, "start": a, "end": b})

    unsorted = sorted(groups.values(), key=lambda g: -g["secs"])
    for g in unsorted:
        g["spans"] = [list(x) for x in crm._merge(g["spans"])]
    big = [g for g in unsorted if g["secs"] >= MIN_GROUP]
    small = [g for g in unsorted if g["secs"] < MIN_GROUP]
    names = {c["id"]: c["company"] or c["name"] for c in won}
    hours = crm.hours_by_client(store, start, end, won)
    clients = sorted(({"id": cid, "name": names[cid], "secs": h["secs"]} for cid, h in hours.items() if h["secs"] >= 60),
                     key=lambda c: -c["secs"])
    return {
        "segments": segments,
        "categories": cats,
        "has_clients": bool(won),
        "clients": clients,
        "client_secs": sum(h["secs"] for h in hours.values()),
        "unsorted": big,
        "unsorted_rest": {"count": len(small), "secs": sum(g["secs"] for g in small),
                          "spans": [list(x) for x in crm._merge([tuple(s) for g in small for s in g["spans"]])]},
        "unsorted_secs": sum(g["secs"] for g in unsorted),
    }
