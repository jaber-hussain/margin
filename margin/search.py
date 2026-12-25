"""Search by meaning across everything in Margin, using a small embedding model on the GPU.

"that clinic chatbot thing" finds the note about Ahmed's WhatsApp bot even without matching words.
Everything is embedded locally through Ollama (nomic-embed-text) and stored in the `embeddings` table.
The index updates itself in the background every minute or so; only new or changed items are embedded.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

from .db import Store, now_ts

log = logging.getLogger("margin.search")

EMBED_MODEL = "nomic-embed-text"
KIND_LABEL = {"note": "Note", "task": "Task", "client": "Client", "prompt": "Prompt", "snippet": "Snippet",
              "experiment": "Experiment", "reading": "Reading", "session": "Work session", "activity": "Window"}


def _h(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def collect(store: Store, activity_days: int = 45) -> list[dict]:
    """Every searchable thing: {kind, ref, label, text}."""
    items: list[dict] = []
    add = lambda kind, ref, label, text: items.append(  # noqa: E731
        {"kind": kind, "ref": str(ref), "label": label[:140], "text": text[:2000]}) if text.strip() else None
    for n in store.list_notes():
        add("note", n["id"], n["body"].split("\n", 1)[0], n["body"])
    for t in store.q("SELECT * FROM tasks WHERE deleted_at IS NULL"):
        add("task", t["id"], t["title"], f"{t['title']}\n{t['notes']}")
    for c in store.rows("clients"):
        ev = store.q("SELECT text FROM client_events WHERE client_id=? AND text<>'' ORDER BY ts DESC LIMIT 15", (c["id"],))
        add("client", c["id"], f"{c['name']}{' · ' + c['company'] if c['company'] else ''}",
            f"{c['name']} {c['company']} {c['source']} {c['stage']}\n{c['notes']}\n" + "\n".join(e["text"] for e in ev))
    for p in store.rows("prompts"):
        v = store.one("SELECT body FROM prompt_versions WHERE prompt_id=? ORDER BY version DESC LIMIT 1", (p["id"],))
        add("prompt", p["id"], p["name"], f"{p['name']} {p['tags']}\n{(v or {}).get('body', '')}")
    for s in store.rows("snippets"):
        add("snippet", s["id"], s["title"], f"{s['title']} {s['lang']} {s['tags']}\n{s['body']}")
    for e in store.rows("experiments"):
        add("experiment", e["id"], e["title"], " ".join(str(e[k]) for k in ("title", "model", "params", "dataset", "metrics", "notes")))
    for r in store.rows("reading"):
        add("reading", r["id"], r["title"], f"{r['title']}\n{r['notes']}")
    for row in store.q("SELECT key, value FROM kv WHERE key LIKE 'explain:%'"):
        day = row["key"].split(":", 1)[1]
        try:
            res = json.loads(row["value"])["result"]
        except (ValueError, KeyError):
            continue
        for i, s in enumerate(res.get("sessions", [])):
            add("session", f"{day}#{i}", f"{s['label']} ({day} {s['start']}–{s['end']})", f"{s['label']} {s['category']} on {day}")
    since = now_ts() - activity_days * 86400
    seen = set()
    for r in store.q("SELECT app, title, MIN(start_ts) AS s, SUM(end_ts-start_ts) AS secs FROM activity "
                     "WHERE kind='active' AND start_ts>? AND title<>'' GROUP BY app, title HAVING secs>=60", (since,)):
        day = datetime.fromtimestamp(r["s"]).date().isoformat()
        key = _h(f"{r['app']}|{r['title']}")
        if key in seen:
            continue
        seen.add(key)
        add("activity", key, f"{r['title'][:100]} · {r['app']} · {day}", f"{r['app']}: {r['title']}")
    return items


class Index:
    def __init__(self, store: Store, ai):
        self.store = store
        self.ai = ai
        self.lock = threading.Lock()
        self._matrix: np.ndarray | None = None
        self._meta: list[dict] = []
        self.last_run: int | None = None
        self.count = 0
        self.error: str | None = None

    def ready(self) -> bool:
        try:
            return EMBED_MODEL in {n.split(":")[0] for n in self.ai.installed_models()}
        except Exception:
            return False

    def _embed(self, texts: list[str], query: bool = False) -> np.ndarray:
        from ._numeric import np

        prefix = "search_query: " if query else "search_document: "
        vecs = self.ai.embed([prefix + t for t in texts], model=EMBED_MODEL)
        m = np.asarray(vecs, dtype=np.float32)
        m /= np.linalg.norm(m, axis=1, keepdims=True) + 1e-9
        return m

    def update(self, max_new: int = 256) -> int:
        """Embed new/changed items, drop removed ones. Returns how many were (re)embedded."""
        with self.lock:
            items = collect(self.store)
            have = {(r["kind"], r["ref"]): r["hash"] for r in self.store.q("SELECT kind, ref, hash FROM embeddings")}
            want = {(i["kind"], i["ref"]) for i in items}
            todo = [i for i in items if have.get((i["kind"], i["ref"])) != _h(i["text"])][:max_new]
            for i in range(0, len(todo), 16):
                batch = todo[i: i + 16]
                vecs = self._embed([b["text"] for b in batch])
                for b, v in zip(batch, vecs):
                    self.store.x(
                        "INSERT OR REPLACE INTO embeddings(kind,ref,hash,label,text,vec,updated_at) VALUES(?,?,?,?,?,?,?)",
                        (b["kind"], b["ref"], _h(b["text"]), b["label"], b["text"][:500], v.tobytes(), now_ts()))
            for kind, ref in set(have) - want:
                self.store.x("DELETE FROM embeddings WHERE kind=? AND ref=?", (kind, ref))
            if todo or self._matrix is None or set(have) - want:
                self._load()
            self.last_run = now_ts()
            self.error = None
            return len(todo)

    def _load(self) -> None:
        rows = self.store.q("SELECT kind, ref, label, text, vec FROM embeddings")
        self._meta = [{k: r[k] for k in ("kind", "ref", "label", "text")} for r in rows]
        if rows:
            from ._numeric import np

            self._matrix = np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
        else:
            self._matrix = None
        self.count = len(rows)

    def search(self, query: str, k: int = 12, kinds: set[str] | None = None) -> list[dict]:
        query = query.strip()
        if not query:
            return []
        if self._matrix is None:
            with self.lock:
                self._load()
        if self._matrix is None:
            return []
        from ._numeric import np

        q = self._embed([query], query=True)[0]
        scores = self._matrix @ q
        words = {w for w in query.lower().split() if len(w) > 2}
        out = []
        for idx in np.argsort(-scores)[: k * 4]:
            m = self._meta[int(idx)]
            if kinds and m["kind"] not in kinds:
                continue
            bonus = 0.05 * sum(1 for w in words if w in m["text"].lower())
            out.append({**m, "score": round(float(scores[idx]) + bonus, 4), "kind_label": KIND_LABEL.get(m["kind"], m["kind"]),
                        "snippet": m["text"][:180]})
        out.sort(key=lambda r: -r["score"])
        return [r for r in out if r["score"] > 0.35][:k]
