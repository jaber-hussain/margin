"""Meeting notes: from two recorded sides of a call to a labelled transcript, a summary and tasks.

The microphone is "You" and what the PC played is "Them", transcribed separately and merged by time, so the
transcript knows who said what without guessing voices. The audio files are deleted after transcribing.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from . import crm
from .db import Store, now_ts

log = logging.getLogger("margin.meetings")


def merge(you: list[dict], them: list[dict]) -> list[dict]:
    """[{t, who, text}] in time order. Whisper on loopback audio sometimes repeats the mic (echo through the
    speakers); a 'Them' line identical to a 'You' line within 3 seconds is dropped."""
    lines = [{"t": s["start"], "who": "You", "text": s["text"]} for s in you]
    mine = {(round(s["start"] / 3), s["text"].lower()) for s in you}
    for s in them:
        if (round(s["start"] / 3), s["text"].lower()) in mine:
            continue
        lines.append({"t": s["start"], "who": "Them", "text": s["text"]})
    return sorted(lines, key=lambda x: x["t"])


def as_text(lines: list[dict]) -> str:
    return "\n".join(f"[{int(x['t'] // 60):02d}:{int(x['t'] % 60):02d}] {x['who']}: {x['text']}" for x in lines)


def owner(store: Store, start: int, end: int, text: str) -> int | None:
    """The client of a call: the calendar meeting it overlaps, else names/keywords in the title or transcript."""
    won = [c for c in store.rows("clients") if c["stage"] == "won" or c["stage"] in ("call", "proposal", "replied")]
    att = crm.Attribution(store, start, end, won)
    for cid, a, b, _ in att.meetings:
        if a < end and b > start:
            return cid
    for m in store.q("SELECT * FROM calendar_events WHERE end_ts>? AND start_ts<?", (start, end)):
        cid = att.meeting_owner(f"{m['title']} {m['calendar']}")
        if cid is not None:
            return cid
    return att.meeting_owner(text[:4000])


def calendar_title(store: Store, start: int, end: int) -> str:
    m = store.one("SELECT title FROM calendar_events WHERE end_ts>? AND start_ts<? ORDER BY ABS(start_ts-?) LIMIT 1",
                  (start, end, start))
    return m["title"] if m else ""


def process(store: Store, voice, ai, note_id: int, mic_wav: Path | None, sys_wav: Path | None, language: str = "auto",
            ai_ready: bool = True, prompt: str = "", rewrite=None) -> dict:
    """Transcribe, summarise and create tasks for one recorded meeting. Updates the row as it goes."""
    note = store.get("meeting_notes", note_id)
    try:
        kw = {"prompt": prompt} if prompt else {}

        def side(wav):
            if not (wav and wav.exists()):
                return []
            segs = voice.transcribe(wav, language, **kw)
            lang = getattr(voice, "last_language", "")
            # spoken Urdu comes back in Hindi letters: rewrite it (Roman Urdu by default)
            if rewrite and segs and (language == "hi" or (lang or "").lower() in ("hi", "hindi", "ur", "urdu")):
                texts = rewrite([x["text"] for x in segs])
                segs = [dict(x, text=t) for x, t in zip(segs, texts)]
            return segs

        you = side(mic_wav)
        them = side(sys_wav)
    except Exception as e:  # noqa: BLE001 - shown on the note
        store.update("meeting_notes", note_id, {"status": "failed", "error": f"Transcribing failed: {e}"})
        raise
    finally:
        for p in (mic_wav, sys_wav):
            try:
                if p:
                    p.unlink()
            except OSError:
                pass
    lines = merge(you, them)
    text = as_text(lines)
    cid = note["client_id"] or owner(store, note["start_ts"], note["end_ts"], f"{note['title']} {text}")
    store.update("meeting_notes", note_id, {"transcript": json.dumps(lines), "client_id": cid,
                                            "status": "summarizing" if (lines and ai_ready) else "done",
                                            "error": "" if lines else "Nothing was heard in this recording"})
    if not lines or not ai_ready:
        return store.get("meeting_notes", note_id)
    from . import brain  # the model is optional; the transcript alone is still useful

    try:
        notes = brain.meeting_notes(ai, text, note["title"])
    except Exception as e:  # noqa: BLE001
        store.update("meeting_notes", note_id, {"status": "done", "error": f"No summary: {e}"})
        return store.get("meeting_notes", note_id)
    when = datetime.fromtimestamp(note["start_ts"]).strftime("%d %b")
    for a in notes["actions"]:
        if a["owner"] != "me":
            continue
        t = store.add_task(a["title"], notes=f"From the call on {when}" + (f" ({note['title']})" if note["title"] else "")
                           + (f". Said: {a['due']}" if a["due"] else ""), client_id=cid)
        a["task_id"] = t["id"]
    store.update("meeting_notes", note_id, {"summary": notes["summary"], "decisions": json.dumps(notes["decisions"]),
                                            "actions": json.dumps(notes["actions"]), "status": "done"})
    return store.get("meeting_notes", note_id)


def view(row: dict, names: dict) -> dict:
    out = dict(row)
    for k in ("transcript", "decisions", "actions"):
        try:
            out[k] = json.loads(row[k] or "[]")
        except ValueError:
            out[k] = []
    out["client"] = names.get(row["client_id"], "")
    out["minutes"] = max(1, round((row["end_ts"] - row["start_ts"]) / 60))
    return out


def start_row(store: Store, title: str) -> dict:
    t = now_ts()
    return store.insert("meeting_notes", {"title": title[:200], "start_ts": t, "end_ts": t, "status": "recording"})
