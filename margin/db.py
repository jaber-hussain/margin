"""SQLite storage. One file, one connection guarded by a lock, WAL mode.

Times are stored as Unix epoch seconds (int).
A "reminder" is a task that has `remind_at` set.
When a reminder goes off, a row is written to `alerts`; unacknowledged alerts
are what the pad shows as "Ringing now" / "While you were away".
"""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4
from typing import Any

MIGRATIONS: list[str] = [
    # 1: core tables
    """
    CREATE TABLE notes (
        id          INTEGER PRIMARY KEY,
        body        TEXT    NOT NULL DEFAULT '',
        color       TEXT    NOT NULL DEFAULT 'yellow',
        pinned      INTEGER NOT NULL DEFAULT 0,
        source      TEXT,
        created_at  INTEGER NOT NULL,
        updated_at  INTEGER NOT NULL,
        deleted_at  INTEGER
    );
    CREATE TABLE tasks (
        id            INTEGER PRIMARY KEY,
        title         TEXT    NOT NULL,
        notes         TEXT    NOT NULL DEFAULT '',
        due_at        INTEGER,
        remind_at     INTEGER,
        repeat        TEXT,
        remind_state  TEXT    NOT NULL DEFAULT 'none',  -- none | pending | fired
        priority      INTEGER NOT NULL DEFAULT 0,
        phone_seq     TEXT,        -- ntfy sequence id of the scheduled phone push
        phone_for     INTEGER,     -- remind_at value that push was scheduled for
        created_at    INTEGER NOT NULL,
        updated_at    INTEGER NOT NULL,
        done_at       INTEGER,
        deleted_at    INTEGER
    );
    CREATE INDEX tasks_remind ON tasks(remind_state, remind_at);
    CREATE TABLE alerts (
        id        INTEGER PRIMARY KEY,
        task_id   INTEGER NOT NULL REFERENCES tasks(id),
        title     TEXT    NOT NULL,
        due_at    INTEGER NOT NULL,
        fired_at  INTEGER NOT NULL,
        missed    INTEGER NOT NULL DEFAULT 0,
        acked_at  INTEGER
    );
    CREATE TABLE kv (
        key   TEXT PRIMARY KEY,
        value TEXT
    );
    """,
    # 2: activity trail. One row per stretch of time in one window (or away).
    """
    CREATE TABLE activity (
        id        INTEGER PRIMARY KEY,
        start_ts  INTEGER NOT NULL,
        end_ts    INTEGER NOT NULL,
        kind      TEXT    NOT NULL,          -- active | away
        exe       TEXT    NOT NULL DEFAULT '',
        app       TEXT    NOT NULL DEFAULT '',
        title     TEXT    NOT NULL DEFAULT ''
    );
    CREATE INDEX activity_start ON activity(start_ts);
    """,
    # 3: client hunt, freelance desk, AI toolkit, search index
    """
    ALTER TABLE tasks ADD COLUMN client_id INTEGER;
    CREATE TABLE clients (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        company TEXT NOT NULL DEFAULT '',
        contact TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'other',
        source_ref TEXT,
        stage TEXT NOT NULL DEFAULT 'found',
        value REAL NOT NULL DEFAULT 0,
        currency TEXT NOT NULL DEFAULT 'USD',
        rate REAL NOT NULL DEFAULT 0,
        match TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE client_events (
        id INTEGER PRIMARY KEY,
        client_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        kind TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX client_events_c ON client_events(client_id, ts);
    CREATE TABLE invoices (
        id INTEGER PRIMARY KEY,
        client_id INTEGER NOT NULL,
        number TEXT NOT NULL,
        issued_at INTEGER NOT NULL,
        due_at INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft',
        currency TEXT NOT NULL DEFAULT 'USD',
        lines TEXT NOT NULL DEFAULT '[]',
        total REAL NOT NULL DEFAULT 0,
        notes TEXT NOT NULL DEFAULT '',
        paid_at INTEGER,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY,
        client_id INTEGER,
        invoice_id INTEGER,
        ts INTEGER NOT NULL,
        amount REAL NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        note TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE prompts (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        tags TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE prompt_versions (
        id INTEGER PRIMARY KEY,
        prompt_id INTEGER NOT NULL,
        version INTEGER NOT NULL,
        body TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL
    );
    CREATE TABLE snippets (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        lang TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        tags TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE experiments (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'planned',
        model TEXT NOT NULL DEFAULT '',
        params TEXT NOT NULL DEFAULT '',
        dataset TEXT NOT NULL DEFAULT '',
        metrics TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE reading (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        link TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'manual',
        status TEXT NOT NULL DEFAULT 'to-read',
        minutes INTEGER NOT NULL DEFAULT 0,
        notes TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE embeddings (
        kind TEXT NOT NULL,
        ref TEXT NOT NULL,
        hash TEXT NOT NULL,
        label TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '',
        vec BLOB NOT NULL,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (kind, ref)
    );
    """,
    # 4: how each client pays (billing types), milestones, platform fees
    """
    ALTER TABLE clients ADD COLUMN billing TEXT NOT NULL DEFAULT 'hourly';
    ALTER TABLE clients ADD COLUMN monthly_amount REAL NOT NULL DEFAULT 0;
    ALTER TABLE clients ADD COLUMN billing_day INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE clients ADD COLUMN included_hours REAL NOT NULL DEFAULT 0;
    ALTER TABLE clients ADD COLUMN weekly_limit REAL NOT NULL DEFAULT 0;
    ALTER TABLE clients ADD COLUMN fee_pct REAL NOT NULL DEFAULT 0;
    ALTER TABLE payments ADD COLUMN fee REAL NOT NULL DEFAULT 0;
    ALTER TABLE payments ADD COLUMN milestone_id INTEGER;
    CREATE TABLE milestones (
        id INTEGER PRIMARY KEY,
        client_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        amount REAL NOT NULL DEFAULT 0,
        due_at INTEGER,
        status TEXT NOT NULL DEFAULT 'planned',
        submitted_at INTEGER,
        paid_at INTEGER,
        invoice_id INTEGER,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE INDEX milestones_client ON milestones(client_id);
    """,
    # 5: corrections to whose time a stretch was, and the rules learned from them
    """
    CREATE TABLE hour_rules (
        id INTEGER PRIMARY KEY,
        client_id INTEGER,            -- NULL: not client work
        exe TEXT NOT NULL DEFAULT '', -- '' = any app
        words TEXT NOT NULL,          -- all of these (comma separated) must be in the window title
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE TABLE hour_overrides (
        id INTEGER PRIMARY KEY,
        client_id INTEGER,            -- NULL: not client work
        start_ts INTEGER NOT NULL,
        end_ts INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE INDEX hour_overrides_span ON hour_overrides(start_ts);
    """,
    # 6: exchange rates, kept with their date (1 `base` = `rate` `quote`)
    """
    CREATE TABLE fx_rates (
        id INTEGER PRIMARY KEY,
        day TEXT NOT NULL,
        base TEXT NOT NULL,
        quote TEXT NOT NULL,
        rate REAL NOT NULL,
        source TEXT NOT NULL DEFAULT 'manual',
        created_at INTEGER NOT NULL
    );
    CREATE UNIQUE INDEX fx_rates_key ON fx_rates(day, base, quote);
    """,
    # 7: day planner and board
    """
    ALTER TABLE tasks ADD COLUMN planned_day TEXT;            -- YYYY-MM-DD the task is planned for
    ALTER TABLE tasks ADD COLUMN plan_order INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE tasks ADD COLUMN estimate_min INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE tasks ADD COLUMN doing INTEGER NOT NULL DEFAULT 0;  -- board: in progress
    CREATE INDEX tasks_planned ON tasks(planned_day);
    """,
    # 8: focus blocks
    """
    CREATE TABLE focus_sessions (
        id INTEGER PRIMARY KEY,
        task_id INTEGER,
        title TEXT NOT NULL DEFAULT '',
        start_ts INTEGER NOT NULL,
        planned_end INTEGER NOT NULL,
        minutes INTEGER NOT NULL,
        end_ts INTEGER,
        focused_secs INTEGER NOT NULL DEFAULT 0,
        drifted_secs INTEGER NOT NULL DEFAULT 0,
        away_secs INTEGER NOT NULL DEFAULT 0,
        nudges INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    """,
    # 9: meetings from calendars (read-only copies)
    """
    CREATE TABLE calendar_events (
        id INTEGER PRIMARY KEY,
        feed TEXT NOT NULL,
        uid TEXT NOT NULL,
        start_ts INTEGER NOT NULL,
        end_ts INTEGER NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        calendar TEXT NOT NULL DEFAULT '',
        synced_at INTEGER NOT NULL
    );
    CREATE INDEX calendar_events_span ON calendar_events(start_ts);
    """,
    # 10: meeting notes (transcript + summary + action items)
    """
    CREATE TABLE meeting_notes (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '',
        start_ts INTEGER NOT NULL,
        end_ts INTEGER NOT NULL,
        client_id INTEGER,
        status TEXT NOT NULL DEFAULT 'transcribing',  -- transcribing | summarizing | done | failed
        transcript TEXT NOT NULL DEFAULT '[]',
        summary TEXT NOT NULL DEFAULT '',
        decisions TEXT NOT NULL DEFAULT '[]',
        actions TEXT NOT NULL DEFAULT '[]',
        error TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        deleted_at INTEGER
    );
    CREATE INDEX meeting_notes_start ON meeting_notes(start_ts);
    """,
]

# Tables the generic CRUD helpers may touch, with the columns callers may set.
EDITABLE: dict[str, tuple[str, ...]] = {
    "clients": ("name", "company", "contact", "source", "source_ref", "stage", "value", "currency", "rate", "match", "notes",
                "billing", "monthly_amount", "billing_day", "included_hours", "weekly_limit", "fee_pct"),
    "milestones": ("client_id", "title", "amount", "due_at", "status", "submitted_at", "paid_at", "invoice_id"),
    "hour_rules": ("client_id", "exe", "words"),
    "hour_overrides": ("client_id", "start_ts", "end_ts"),
    "meeting_notes": ("title", "start_ts", "end_ts", "client_id", "status", "transcript", "summary", "decisions",
                      "actions", "error"),
    "focus_sessions": ("task_id", "title", "start_ts", "planned_end", "minutes", "end_ts", "focused_secs",
                       "drifted_secs", "away_secs", "nudges"),
    "invoices": ("client_id", "number", "issued_at", "due_at", "status", "currency", "lines", "total", "notes", "paid_at"),
    "payments": ("client_id", "invoice_id", "ts", "amount", "currency", "note", "fee", "milestone_id"),
    "prompts": ("name", "tags"),
    "snippets": ("title", "lang", "body", "tags"),
    "experiments": ("title", "status", "model", "params", "dataset", "metrics", "notes"),
    "reading": ("title", "link", "source", "status", "minutes", "notes"),
}

NOTE_COLORS = ("yellow", "green", "blue", "pink", "purple", "gray")


def now_ts() -> int:
    return int(time.time())


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=5000")
        try:
            self._migrate()
            # Connection-local counters follow commits and rollbacks without
            # changing the database schema or the contents of backups.
            self._session = uuid4().hex
            self.conn.execute("CREATE TEMP TABLE list_revision AS SELECT 0 AS revision")
            for table in ("notes", "tasks"):
                for op in ("INSERT", "UPDATE", "DELETE"):
                    self.conn.execute(
                        f"CREATE TEMP TRIGGER watch_{table}_{op} AFTER {op} ON main.{table} "
                        "BEGIN UPDATE list_revision SET revision=revision+1; END"
                    )
        except Exception:
            self.conn.close()
            raise

    # ------------------------------------------------------------------ basics
    def _migrate(self) -> None:
        with self.lock:
            version = self.conn.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError("This database needs a newer version of Margin.")
            if version == len(MIGRATIONS):
                return
            if str(self.path) != ":memory:" and (version or self.conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()):
                # SQLite backup includes committed data still in the WAL. Keep
                # upgrade snapshots outside daily backup rotation.
                folder = self.path.parent / "backups" / "upgrades"
                dest = folder / f"margin-v{version}-{now_ts()}-{uuid4().hex[:8]}.db"
                temp = dest.with_suffix(".tmp")
                try:
                    self.backup_to(temp)
                    with closing(sqlite3.connect(str(temp))) as copy:
                        if (copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                                or copy.execute("PRAGMA user_version").fetchone()[0] != version):
                            raise RuntimeError("Could not verify the pre-upgrade backup.")
                    temp.replace(dest)
                finally:
                    temp.unlink(missing_ok=True)
            self.conn.execute("BEGIN")
            try:
                for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
                    for statement in _split(sql):
                        self.conn.execute(statement)
                    self.conn.execute(f"PRAGMA user_version={i}")
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def q(self, sql: str, args: tuple | list = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list = ()) -> dict[str, Any] | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: tuple | list = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid if cur.lastrowid else cur.rowcount

    def get_kv(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return row["value"] if row else default

    def set_kv(self, key: str, value: str) -> None:
        self.x("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def backup_to(self, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            target = sqlite3.connect(str(dest))
            try:
                self.conn.backup(target)
            finally:
                target.close()

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    def list_version(self, since: int) -> str:
        with self.lock:
            # data_version covers other connections. Completed tasks also
            # leave the rolling 24-hour list without any database write.
            external = self.conn.execute("PRAGMA main.data_version").fetchone()[0]
            revision, recent = self.conn.execute(
                "SELECT revision, (SELECT count(*) FROM tasks "
                "WHERE deleted_at IS NULL AND done_at >= ?) FROM list_revision", (since,)
            ).fetchone()
            return f"{self._session}-{external}-{revision}-{recent}"

    # ------------------------------------------------------------------- notes
    def list_notes(self) -> list[dict]:
        return self.q("SELECT * FROM notes WHERE deleted_at IS NULL ORDER BY pinned DESC, updated_at DESC")

    def add_note(self, body: str, color: str = "yellow", source: str | None = None, ts: int | None = None) -> dict:
        ts = ts or now_ts()
        color = color if color in NOTE_COLORS else "yellow"
        nid = self.x(
            "INSERT INTO notes(body,color,source,created_at,updated_at) VALUES(?,?,?,?,?)",
            (body, color, source, ts, ts),
        )
        return self.one("SELECT * FROM notes WHERE id=?", (nid,))

    def update_note(self, nid: int, **fields) -> dict | None:
        allowed = {k: v for k, v in fields.items() if k in ("body", "color", "pinned")}
        if "color" in allowed and allowed["color"] not in NOTE_COLORS:
            allowed.pop("color")
        if allowed:
            sets = ", ".join(f"{k}=?" for k in allowed)
            self.x(f"UPDATE notes SET {sets}, updated_at=? WHERE id=?", (*allowed.values(), now_ts(), nid))
        return self.one("SELECT * FROM notes WHERE id=?", (nid,))

    def delete_note(self, nid: int) -> None:
        self.x("UPDATE notes SET deleted_at=? WHERE id=?", (now_ts(), nid))

    def restore_note(self, nid: int) -> None:
        self.x("UPDATE notes SET deleted_at=NULL WHERE id=?", (nid,))

    # ------------------------------------------------------------------- tasks
    def list_tasks(self, include_done_since: int | None = None) -> list[dict]:
        since = include_done_since if include_done_since is not None else now_ts() - 86400
        return self.q(
            """SELECT * FROM tasks WHERE deleted_at IS NULL AND (done_at IS NULL OR done_at >= ?)
               ORDER BY done_at IS NOT NULL, COALESCE(due_at, 9e18), priority DESC, created_at DESC""",
            (since,),
        )

    def get_task(self, tid: int) -> dict | None:
        return self.one("SELECT * FROM tasks WHERE id=?", (tid,))

    def add_task(
        self,
        title: str,
        due_at: int | None = None,
        remind_at: int | None = None,
        repeat: str | None = None,
        notes: str = "",
        client_id: int | None = None,
    ) -> dict:
        ts = now_ts()
        tid = self.x(
            """INSERT INTO tasks(title,notes,due_at,remind_at,repeat,remind_state,created_at,updated_at,client_id)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (title, notes, due_at, remind_at, repeat, "pending" if remind_at else "none", ts, ts, client_id),
        )
        return self.get_task(tid)

    def update_task(self, tid: int, **fields) -> dict | None:
        allowed = {k: v for k, v in fields.items() if k in ("title", "notes", "due_at", "remind_at", "repeat", "priority",
                                                            "planned_day", "plan_order", "estimate_min", "doing", "client_id")}
        if "remind_at" in allowed:
            allowed["remind_state"] = "pending" if allowed["remind_at"] else "none"
            allowed.setdefault("due_at", allowed["remind_at"])
        if allowed:
            sets = ", ".join(f"{k}=?" for k in allowed)
            self.x(f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?", (*allowed.values(), now_ts(), tid))
        return self.get_task(tid)

    def set_done(self, tid: int, done: bool) -> dict | None:
        task = self.get_task(tid)
        if not task:
            return None
        self.ack_alerts_for_task(tid)
        if task["repeat"] and done:
            # A routine is "done for this time": it stays and waits for its next occurrence.
            self.x("UPDATE tasks SET updated_at=? WHERE id=?", (now_ts(), tid))
        else:
            self.x("UPDATE tasks SET done_at=?, updated_at=? WHERE id=?", (now_ts() if done else None, now_ts(), tid))
        return self.get_task(tid)

    def delete_task(self, tid: int) -> None:
        self.ack_alerts_for_task(tid)
        self.x("UPDATE tasks SET deleted_at=? WHERE id=?", (now_ts(), tid))

    def restore_task(self, tid: int) -> None:
        self.x("UPDATE tasks SET deleted_at=NULL WHERE id=?", (tid,))

    def set_phone(self, tid: int, seq: str | None, for_ts: int | None) -> None:
        self.x("UPDATE tasks SET phone_seq=?, phone_for=? WHERE id=?", (seq, for_ts, tid))

    # ----------------------------------------------------------- reminders
    def due_reminders(self, now: int) -> list[dict]:
        return self.q(
            """SELECT * FROM tasks WHERE remind_state='pending' AND remind_at IS NOT NULL AND remind_at<=?
               AND done_at IS NULL AND deleted_at IS NULL ORDER BY remind_at""",
            (now,),
        )

    def upcoming_reminders(self, until: int) -> list[dict]:
        return self.q(
            """SELECT * FROM tasks WHERE remind_state='pending' AND remind_at IS NOT NULL AND remind_at<=?
               AND done_at IS NULL AND deleted_at IS NULL ORDER BY remind_at""",
            (until,),
        )

    def tasks_with_phone_push(self) -> list[dict]:
        return self.q("SELECT * FROM tasks WHERE phone_seq IS NOT NULL")

    def add_alert(self, task: dict, fired_at: int, missed: bool) -> dict:
        aid = self.x(
            "INSERT INTO alerts(task_id,title,due_at,fired_at,missed) VALUES(?,?,?,?,?)",
            (task["id"], task["title"], task["remind_at"], fired_at, int(missed)),
        )
        return self.one("SELECT * FROM alerts WHERE id=?", (aid,))

    def open_alerts(self) -> list[dict]:
        return self.q(
            """SELECT a.*, t.repeat FROM alerts a JOIN tasks t ON t.id=a.task_id
               WHERE a.acked_at IS NULL ORDER BY a.due_at"""
        )

    def ack_alert(self, aid: int) -> None:
        self.x("UPDATE alerts SET acked_at=? WHERE id=? AND acked_at IS NULL", (now_ts(), aid))

    def ack_alerts_for_task(self, tid: int) -> None:
        self.x("UPDATE alerts SET acked_at=? WHERE task_id=? AND acked_at IS NULL", (now_ts(), tid))

    def ack_all_alerts(self) -> None:
        self.x("UPDATE alerts SET acked_at=? WHERE acked_at IS NULL", (now_ts(),))

    # ------------------------------------------------------------ generic CRUD
    def insert(self, table: str, fields: dict) -> dict:
        cols = {k: v for k, v in fields.items() if k in EDITABLE[table]}
        ts = now_ts()
        cols.update(created_at=ts, updated_at=ts)
        rid = self.x(
            f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values())
        )
        return self.get(table, rid)

    def get(self, table: str, rid: int) -> dict | None:
        assert table in EDITABLE
        return self.one(f"SELECT * FROM {table} WHERE id=?", (rid,))

    def update(self, table: str, rid: int, fields: dict) -> dict | None:
        cols = {k: v for k, v in fields.items() if k in EDITABLE[table]}
        if cols:
            sets = ", ".join(f"{k}=?" for k in cols)
            self.x(f"UPDATE {table} SET {sets}, updated_at=? WHERE id=?", (*cols.values(), now_ts(), rid))
        return self.get(table, rid)

    def soft_delete(self, table: str, rid: int, undo: bool = False) -> None:
        assert table in EDITABLE
        self.x(f"UPDATE {table} SET deleted_at=? WHERE id=?", (None if undo else now_ts(), rid))

    def rows(self, table: str, order: str = "updated_at DESC") -> list[dict]:
        assert table in EDITABLE
        return self.q(f"SELECT * FROM {table} WHERE deleted_at IS NULL ORDER BY {order}")

    # ---------------------------------------------------------- activity trail
    def open_activity(self, start: int, kind: str, exe: str, app: str, title: str) -> int:
        return self.x(
            "INSERT INTO activity(start_ts,end_ts,kind,exe,app,title) VALUES(?,?,?,?,?,?)",
            (start, start, kind, exe, app, title),
        )

    def extend_activity(self, aid: int, end: int) -> None:
        self.x("UPDATE activity SET end_ts=? WHERE id=? AND end_ts<?", (end, aid, end))

    def activity_between(self, start: int, end: int) -> list[dict]:
        return self.q("SELECT * FROM activity WHERE end_ts>? AND start_ts<? ORDER BY start_ts, id", (start, end))

    def active_seconds(self, start: int, end: int, now: int, cur: dict | None) -> int:
        # Keep the same overlap boundaries as activity_between, including
        # the tracker's live end time for the currently open segment.
        row = self.one(
            """SELECT COALESCE(SUM(MAX(0,
                   MIN(CASE WHEN id=? THEN ? ELSE end_ts END, ?) - MAX(start_ts, ?)
               )), 0) AS seconds
               FROM activity WHERE kind='active' AND end_ts>? AND start_ts<?""",
            (cur["id"] if cur else None, int(cur["last"]) if cur else None,
             min(end, now), start, start, end),
        )
        return row["seconds"]

    def forget_activity_since(self, cutoff: int) -> int:
        n = self.x("DELETE FROM activity WHERE start_ts>=?", (cutoff,))
        self.x("UPDATE activity SET end_ts=? WHERE end_ts>?", (cutoff, cutoff))
        return n

    def prune_activity(self, before: int) -> int:
        return self.x("DELETE FROM activity WHERE end_ts<?", (before,))



def _split(sql: str) -> list[str]:
    return [s.strip() for s in sql.split(";") if s.strip()]
