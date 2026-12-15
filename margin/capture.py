"""The quick-capture box: decide whether typed text is a note, a task or a reminder.

Rules (no AI yet; the local model will take over this job later):
  note: / n: / idea:            -> note
  todo: / task: / t: / "- "     -> task (a time in it also sets a reminder)
  remind ...                    -> reminder
  text containing a time        -> reminder
  several lines                 -> note
  anything else                 -> note
The pad lets you override the guess with Tab before saving.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .timeparse import describe_repeat, parse

KINDS = ("note", "task", "reminder")

_NOTE_PREFIX = re.compile(r"^\s*(?:note|n|idea)\s*:\s*", re.I)
_TASK_PREFIX = re.compile(r"^\s*(?:todo|task|t)\s*:\s*|^\s*(?:-|\*|\[\s?\])\s+", re.I)
_REMIND_PREFIX = re.compile(r"^\s*remind", re.I)


@dataclass
class Guess:
    kind: str
    title: str
    body: str
    when: datetime | None
    repeat: str | None
    label: str

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "body": self.body,
            "when": int(self.when.timestamp()) if self.when else None,
            "repeat": self.repeat,
            "repeat_label": describe_repeat(self.repeat),
            "label": self.label,
        }


def guess(text: str, now: datetime | None = None, force: str | None = None) -> Guess:
    now = now or datetime.now().astimezone()
    raw = text.strip()
    kind = None
    body = raw

    if _NOTE_PREFIX.match(raw):
        kind, body = "note", _NOTE_PREFIX.sub("", raw, count=1)
    elif _TASK_PREFIX.match(raw):
        kind, body = "task", _TASK_PREFIX.sub("", raw, count=1)

    multiline = "\n" in body.strip()
    parsed = parse(body, now) if not multiline else None

    if kind is None:
        if multiline:
            kind = "note"
        elif parsed and parsed.found:
            kind = "reminder"
        elif _REMIND_PREFIX.match(raw):
            kind = "reminder"
        else:
            kind = "note"

    if force in KINDS:
        kind = force

    if kind == "note":
        return Guess("note", body.split("\n", 1)[0][:80], body, None, None, "Note")

    title = parsed.title if parsed else body
    when = parsed.when if parsed else None
    repeat = parsed.repeat if parsed else None
    if kind == "reminder" and when is None:
        label = "Reminder: add a time, e.g. 'at 5pm' or 'in 20 min'"
        return Guess("reminder", title, body, None, None, label)
    if kind == "task" and when is not None:
        kind = "reminder"  # a task with a time gets a reminder too
    label = "Task" if kind == "task" else "Reminder"
    return Guess(kind, title, body, when, repeat, label)
