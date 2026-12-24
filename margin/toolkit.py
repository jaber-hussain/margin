"""AI Engineer Toolkit: prompt library (with versions), snippets, experiment log, reading list, GPU monitor."""

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime

from .ai import AIError
from .db import Store, now_ts

EXPERIMENT_STATUSES = ["planned", "running", "done", "dropped"]


# ================================================================ prompts
def list_prompts(store: Store) -> list[dict]:
    out = []
    for p in store.rows("prompts"):
        v = store.one("SELECT * FROM prompt_versions WHERE prompt_id=? ORDER BY version DESC LIMIT 1", (p["id"],))
        out.append({**p, "body": v["body"] if v else "", "version": v["version"] if v else 0})
    return out


def create_prompt(store: Store, name: str, body: str, tags: str = "") -> dict:
    p = store.insert("prompts", {"name": name.strip() or "Untitled prompt", "tags": tags})
    store.x("INSERT INTO prompt_versions(prompt_id,version,body,note,created_at) VALUES(?,?,?,?,?)",
            (p["id"], 1, body, "first version", now_ts()))
    return {**p, "body": body, "version": 1}


def save_prompt(store: Store, pid: int, name: str | None, body: str | None, tags: str | None, note: str = "") -> dict:
    fields = {k: v for k, v in (("name", name), ("tags", tags)) if v is not None}
    if fields:
        store.update("prompts", pid, fields)
    cur = store.one("SELECT * FROM prompt_versions WHERE prompt_id=? ORDER BY version DESC LIMIT 1", (pid,))
    version = cur["version"] if cur else 0
    if body is not None and (not cur or cur["body"] != body):
        version += 1
        store.x("INSERT INTO prompt_versions(prompt_id,version,body,note,created_at) VALUES(?,?,?,?,?)",
                (pid, version, body, note, now_ts()))
        store.update("prompts", pid, {})
    p = store.get("prompts", pid)
    latest = store.one("SELECT body FROM prompt_versions WHERE prompt_id=? ORDER BY version DESC LIMIT 1", (pid,))
    return {**p, "body": latest["body"] if latest else "", "version": version}


def prompt_versions(store: Store, pid: int) -> list[dict]:
    return store.q("SELECT * FROM prompt_versions WHERE prompt_id=? ORDER BY version DESC", (pid,))


def render_prompt(body: str, test_input: str) -> str:
    if "{{input}}" in body:
        return body.replace("{{input}}", test_input)
    return body + ("\n\n" + test_input if test_input.strip() else "")


def run_prompt(ai, body: str, test_input: str, temperature: float = 0.7) -> dict:
    text = render_prompt(body, test_input)
    # The prompt and the answer share the model's window, so the answer gets whatever the prompt leaves free.
    # A long prompt gets a window twice the size (the model reloads for it, a few seconds).
    used = len(text.encode()) // 3 + 100  # a safe guess at the tokens
    window = ai.num_ctx if used <= ai.num_ctx // 2 else ai.num_ctx * 2
    room = window - used
    if room < 1000:
        raise AIError("That's too long for the local model. Shorten the prompt or the test input.")
    out = ai.chat("You are a helpful assistant.", text, temperature=temperature, max_tokens=room, num_ctx=window, timeout=600)
    return {"output": out, "ms": ai.last_ms, "model": ai.model, "cut": ai.last_cut}


# =========================================================== reading list
_READING = [
    re.compile(r"\[\d{4}\.\d{4,5}\]"),                           # arXiv tab titles: "[2401.12345] Title"
    re.compile(r"\barxiv\b", re.I),
    re.compile(r"\.pdf\b", re.I),
    re.compile(r"papers? with code|hugging ?face.*papers|openreview|semantic scholar|acl anthology", re.I),
    re.compile(r"\b(medium|towards data science|towardsdatascience|substack|the batch|distill)\b", re.I),
]
_BROWSER_TAIL = re.compile(r"\s+[-—–]\s+(Google Chrome|Microsoft​? Edge|Mozilla Firefox|Brave|Opera|Arc|Personal|Work).*$", re.I)


def reading_suggestions(store: Store, days: int = 14, min_secs: int = 120) -> list[dict]:
    since = now_ts() - days * 86400
    rows = store.q("SELECT title, start_ts, end_ts FROM activity WHERE kind='active' AND end_ts>?", (since,))
    agg: dict[str, dict] = {}
    for r in rows:
        t = r["title"]
        if not any(rx.search(t) for rx in _READING):
            continue
        t = _BROWSER_TAIL.sub("", t.replace("​", "")).strip()
        t = re.sub(r"\s+and \d+ more pages?$", "", t)
        if len(t) < 6:
            continue
        a = agg.setdefault(t.lower(), {"title": t, "secs": 0, "last": 0})
        a["secs"] += r["end_ts"] - r["start_ts"]
        a["last"] = max(a["last"], r["end_ts"])
    have = {r["title"].lower() for r in store.q("SELECT title FROM reading")}
    out = [a for k, a in agg.items() if a["secs"] >= min_secs and k not in have]
    return sorted(out, key=lambda a: -a["last"])[:15]


# ================================================================== GPU
_gpu_fields = ["name", "utilization.gpu", "memory.used", "memory.total", "temperature.gpu", "power.draw", "power.limit"]


def gpu_stats() -> dict:
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--query-gpu={','.join(_gpu_fields)}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=flags,
        ).stdout.strip().splitlines()[0]
    except (OSError, IndexError, subprocess.TimeoutExpired):
        return {"available": False}
    vals = [v.strip() for v in out.split(",")]

    def num(i):
        try:
            return float(vals[i])
        except (ValueError, IndexError):
            return None

    return {
        "available": True, "name": vals[0], "util": num(1), "mem_used": num(2), "mem_total": num(3),
        "temp": num(4), "power": num(5), "power_limit": num(6), "at": datetime.now().strftime("%H:%M:%S"),
    }
