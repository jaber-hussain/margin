"""Client Hunt + Freelance Desk.

One `clients` table holds everyone from a fresh lead to a paying client (stage "won").
  * pipeline stages, a contact log, and follow-up reminders
  * lead spotting: job posts / profiles you spent time on (from the activity timeline)
  * hours per client: timeline entries whose window title matches the client's keywords
  * invoices built from those hours, payments, monthly earnings
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
from datetime import date, datetime, timedelta

from .db import Store, now_ts

STAGES = ["found", "messaged", "replied", "call", "proposal", "won", "lost"]
STAGE_LABEL = {"found": "Found", "messaged": "Messaged", "replied": "Replied", "call": "Call",
               "proposal": "Proposal", "won": "Client", "lost": "Lost"}
SOURCES = ["upwork", "linkedin", "fiverr", "referral", "email", "other"]
# Days of silence before a lead in that stage needs a nudge.
FOLLOW_AFTER = {"messaged": 3, "replied": 2, "call": 2, "proposal": 4}
CONTACT_KINDS = ("message", "call", "proposal", "reply")


# ================================================================ pipeline
def client_view(store: Store, c: dict, now: int) -> dict:
    last = store.one(
        "SELECT MAX(ts) AS t FROM client_events WHERE client_id=? AND kind IN ('message','call','proposal','reply','stage')",
        (c["id"],),
    )
    last_ts = (last or {}).get("t") or c["created_at"]
    open_followup = store.one(
        "SELECT id, title, remind_at FROM tasks WHERE client_id=? AND done_at IS NULL AND deleted_at IS NULL "
        "ORDER BY remind_at IS NULL, remind_at LIMIT 1",
        (c["id"],),
    )
    days = FOLLOW_AFTER.get(c["stage"])
    needs = bool(days and now - last_ts > days * 86400 and not open_followup)
    return {**c, "last_contact": last_ts, "needs_followup": needs, "next_task": open_followup,
            "stage_label": STAGE_LABEL.get(c["stage"], c["stage"])}


def list_clients(store: Store) -> list[dict]:
    now = now_ts()
    rows = store.rows("clients", order="updated_at DESC")
    return [client_view(store, c, now) for c in rows]


def followups(store: Store) -> list[dict]:
    return [c for c in list_clients(store) if c["needs_followup"]]


LAST_KIND = {"message": "Messaged", "call": "Called", "proposal": "Proposal sent", "reply": "Replied"}


def waiting(store: Store) -> list[dict]:
    """Everyone waiting on a reply (stages with a follow-up rule), oldest contact first.
    Each says what happened last, whether a follow-up is booked, and when a nudge is due."""
    out = []
    for c in list_clients(store):
        days = FOLLOW_AFTER.get(c["stage"])
        if not days:
            continue
        last = store.one("SELECT kind FROM client_events WHERE client_id=? AND kind IN ('message','call','proposal','reply') "
                         "ORDER BY ts DESC, id DESC LIMIT 1", (c["id"],))
        out.append({
            "id": c["id"], "name": c["name"], "company": c["company"], "stage": c["stage_label"],
            "last_contact": c["last_contact"], "last_kind": LAST_KIND.get((last or {}).get("kind"), c["stage_label"]),
            "follow_days": days, "nudge_at": c["last_contact"] + days * 86400,
            "needs_followup": c["needs_followup"], "booked": c["next_task"],
        })
    return sorted(out, key=lambda x: x["last_contact"])


def add_event(store: Store, cid: int, kind: str, text: str = "", ts: int | None = None) -> dict:
    eid = store.x("INSERT INTO client_events(client_id,ts,kind,text) VALUES(?,?,?,?)", (cid, ts or now_ts(), kind, text))
    store.x("UPDATE clients SET updated_at=? WHERE id=?", (now_ts(), cid))
    return store.one("SELECT * FROM client_events WHERE id=?", (eid,))


def events(store: Store, cid: int) -> list[dict]:
    return store.q("SELECT * FROM client_events WHERE client_id=? ORDER BY ts DESC, id DESC", (cid,))


def set_stage(store: Store, cid: int, stage: str) -> dict:
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage}")
    c = store.get("clients", cid)
    if c and c["stage"] != stage:
        store.update("clients", cid, {"stage": stage})
        add_event(store, cid, "stage", f"{STAGE_LABEL[c['stage']]} → {STAGE_LABEL[stage]}")
    return store.get("clients", cid)


def log_contact(store: Store, cid: int, kind: str, text: str, follow_days: int | None) -> dict:
    """Log a message/call/proposal/reply; move the stage forward; optionally schedule a follow-up."""
    c = store.get("clients", cid)
    if not c:
        raise ValueError("no such client")
    add_event(store, cid, kind, text)
    nxt = {"message": "messaged", "proposal": "proposal", "call": "call", "reply": "replied"}.get(kind)
    if nxt and STAGES.index(nxt) > STAGES.index(c["stage"]) and c["stage"] not in ("won", "lost"):
        set_stage(store, cid, nxt)
    task = None
    if follow_days:
        # Replace any older open follow-up for this client.
        store.x("UPDATE tasks SET deleted_at=? WHERE client_id=? AND done_at IS NULL AND deleted_at IS NULL AND title LIKE 'Follow up%'",
                (now_ts(), cid))
        when = datetime.combine(date.today() + timedelta(days=follow_days), datetime.min.time()).replace(hour=10).astimezone()
        task = store.add_task(f"Follow up with {c['name']}" + (f" ({c['company']})" if c["company"] else ""),
                              due_at=int(when.timestamp()), remind_at=int(when.timestamp()), client_id=cid)
    return {"client": store.get("clients", cid), "task": task}


# ============================================================ lead spotting
_LEAD_PATTERNS = [
    ("upwork", re.compile(r"^(?P<t>.+?)\s+[-–|]\s+Upwork\b", re.I),
     {"find work", "upwork", "messages", "my jobs", "proposals", "best matches", "job feed", "saved jobs", "most recent",
      "my stats", "reports", "contracts", "notifications", "talent", "freelancer plus"}),
    ("linkedin", re.compile(r"^(?:\(\d+\)\s*)?(?P<t>.+?)\s*\|\s*LinkedIn\b", re.I),
     {"feed", "messaging", "jobs", "my network", "notifications", "search", "linkedin", "home", "sales navigator",
      "people you may know", "invitations"}),
    ("fiverr", re.compile(r"^(?P<t>.+?)\s+[-–|]\s+Fiverr\b", re.I), {"fiverr", "inbox", "dashboard", "orders"}),
    ("other", re.compile(r"^(?P<t>.+?)\s+[-–|]\s+(?:Freelancer|Contra|Toptal|Wellfound|Indeed)\b", re.I), set()),
]
LEAD_MIN_SECS = 90


def lead_key(source: str, title: str) -> str:
    return hashlib.sha1(f"{source}:{title.lower()}".encode()).hexdigest()[:12]


def lead_suggestions(store: Store, days: int = 3) -> list[dict]:
    since = now_ts() - days * 86400
    rows = store.q("SELECT title, start_ts, end_ts FROM activity WHERE kind='active' AND end_ts>? AND title<>''", (since,))
    seen: dict[str, dict] = {}
    for r in rows:
        title = r["title"].replace("​", "")
        for source, rx, generic in _LEAD_PATTERNS:
            m = rx.search(title)
            if not m:
                continue
            t = re.sub(r"\s+and \d+ more pages?$", "", m.group("t")).strip(" -|")
            if not t or t.lower() in generic or len(t) < 4:
                break
            k = lead_key(source, t)
            d = seen.setdefault(k, {"key": k, "source": source, "title": t, "secs": 0, "last_seen": 0})
            d["secs"] += r["end_ts"] - r["start_ts"]
            d["last_seen"] = max(d["last_seen"], r["end_ts"])
            break
    dismissed = set(json.loads(store.get_kv("lead_dismissed", "[]") or "[]"))
    taken = {r["source_ref"] for r in store.q("SELECT source_ref FROM clients WHERE source_ref IS NOT NULL")}
    out = [d for d in seen.values() if d["secs"] >= LEAD_MIN_SECS and d["key"] not in dismissed and d["key"] not in taken]
    return sorted(out, key=lambda d: -d["last_seen"])[:12]


def dismiss_lead(store: Store, key: str) -> None:
    keys = json.loads(store.get_kv("lead_dismissed", "[]") or "[]")
    if key not in keys:
        keys.append(key)
    store.set_kv("lead_dismissed", json.dumps(keys[-500:]))


def lead_from_suggestion(store: Store, key: str, source: str, title: str) -> dict:
    name = title
    company = ""
    if source == "linkedin" and " - " in title:  # "Jane Doe - Head of Ops - Acme"
        parts = [p.strip() for p in title.split(" - ")]
        name, company = parts[0], parts[-1] if len(parts) > 1 else ""
    c = store.insert("clients", {"name": name[:120], "company": company[:120], "source": source, "source_ref": key,
                                 "stage": "found", "notes": f"Spotted on {source}: {title}"})
    add_event(store, c["id"], "note", f"Added from what you were viewing on {source}")
    return c


# ========================================================== hours / desk
def keywords(c: dict) -> list[str]:
    raw = c.get("match") or c.get("company") or ""
    return [k.strip().lower() for k in raw.split(",") if len(k.strip()) >= 3]


EDITORS = {"code.exe", "cursor.exe", "windsurf.exe", "code - insiders.exe", "zed.exe", "pycharm64.exe", "idea64.exe",
           "webstorm64.exe", "sublime_text.exe", "devenv.exe"}
TERMINALS = {"windowsterminal.exe", "wt.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "mintty.exe", "bash.exe",
             "conhost.exe", "alacritty.exe", "wezterm-gui.exe", "warp.exe", "tabby.exe", "hyper.exe"}
if sys.platform == "darwin":
    EDITORS = EDITORS | {"code", "visual studio code", "cursor", "windsurf", "zed", "pycharm", "intellij idea",
                         "webstorm", "sublime text", "xcode"}
    TERMINALS = TERMINALS | {"terminal", "iterm2", "alacritty", "wezterm", "warp", "tabby", "hyper", "kitty", "ghostty"}
_PATH = re.compile(r"(?:[A-Za-z]:\\|/[a-z]/|~/)[^\s:>\]\[\"']*")
_SEP = re.compile(r"\s+[-—–]\s+")


def workspace_of(exe: str, title: str) -> str:
    """The project or repo folder a code editor or terminal window is in, from its title ('' if none)."""
    exe = (exe or "").lower()
    if exe in EDITORS:
        parts = [p.strip() for p in _SEP.split(title or "") if p.strip()]
        if len(parts) >= 3:
            ws = parts[-2]
        elif len(parts) == 2:
            ws = parts[0]
        else:
            return ""
        ws = re.sub(r"\s*\[.*?\]\s*$", "", ws.lstrip("● ").strip())  # "margin [WSL: Ubuntu]" -> "margin"
        ws = re.sub(r"\s*\(Workspace\)$", "", ws)
        return ws if 2 <= len(ws) <= 60 and "." not in ws[-5:] else ""
    if exe in TERMINALS:
        m = _PATH.findall(title or "")
        if m:
            name = re.split(r"[\\/]", m[-1].rstrip("\\/"))[-1]
            return name if len(name) >= 2 and name.lower() not in ("users", "system32", "~") else ""
    return ""


def _words(raw: str) -> list[str]:
    return [w.strip().lower() for w in (raw or "").split(",") if w.strip()]


class Attribution:
    """Decides whose time an activity row is: a correction for that stretch, then a learned rule, then the
    client's keywords. client_id None means "not client work"."""

    def __init__(self, store: Store, start: int, end: int, clients: list[dict]):
        self.clients = {c["id"] for c in clients}
        self.matchers = [(c["id"], kws) for c in clients if (kws := keywords(c))]
        self.rules = [(r["client_id"], (r["exe"] or "").lower(), _words(r["words"]))
                      for r in store.q("SELECT * FROM hour_rules WHERE deleted_at IS NULL ORDER BY id DESC")]
        self.overrides = store.q("""SELECT * FROM hour_overrides WHERE deleted_at IS NULL AND end_ts>? AND start_ts<?
                                    ORDER BY id DESC""", (start, end))
        # meetings are usually named after the client ("Pumpkindeal weekly sync"), so their company and
        # person names count too, as whole words
        self.names = [(c["id"], [re.compile(rf"\b{re.escape(n.strip().lower())}\b") for n in (c.get("company"), c.get("name"))
                                 if n and len(n.strip()) >= 3]) for c in clients]
        # meetings whose title (or calendar name) belongs to a client count for that client
        self.meetings = []
        for m in store.q("SELECT * FROM calendar_events WHERE end_ts>? AND start_ts<? ORDER BY start_ts", (start, end)):
            cid = self.meeting_owner(f"{m['title']} {m['calendar']}")
            if cid is not None:
                self.meetings.append((cid, max(m["start_ts"], start), min(m["end_ts"], end), m["title"]))

    def meeting_owner(self, text: str) -> int | None:
        text = text.lower()
        decided, cid = self.by_text("", text)
        if decided:
            return cid
        for cid, pats in self.names:
            if any(p.search(text) for p in pats):
                return cid
        return None

    def by_text(self, exe: str, text: str) -> tuple[bool, int | None]:
        """(decided, client_id) from rules, then keywords."""
        exe = (exe or "").lower()
        for cid, rexe, words in self.rules:
            if words and (not rexe or rexe == exe) and all(w in text for w in words):
                return True, cid
        for cid, kws in self.matchers:
            if any(k in text for k in kws):
                return True, cid
        return False, None

    def split(self, r: dict, start: int, end: int) -> list[tuple[int | None, int, int]]:
        """[(client_id, s, e)] pieces of one row: corrected parts first, the rest by rule or keyword."""
        s, e = max(r["start_ts"], start), min(r["end_ts"], end)
        if e <= s:
            return []
        pieces, free = [], [(s, e)]
        for o in self.overrides:  # newest correction wins
            nxt = []
            for a, b in free:
                lo, hi = max(a, o["start_ts"]), min(b, o["end_ts"])
                if lo < hi:
                    pieces.append((o["client_id"], lo, hi))
                    if a < lo:
                        nxt.append((a, lo))
                    if hi < b:
                        nxt.append((hi, b))
                else:
                    nxt.append((a, b))
            free = nxt
        if free:
            text = f"{r['app']} {r['title']}".lower()
            decided, cid = self.by_text(r.get("exe", ""), text)
            if decided:
                pieces += [(cid, a, b) for a, b in free]
        return pieces


def hours_by_client(store: Store, start: int, end: int, clients: list[dict] | None = None) -> dict[int, dict]:
    """{client_id: {"secs": total, "days": {"YYYY-MM-DD": secs}}} for active time that belongs to each client."""
    clients = clients if clients is not None else [c for c in store.rows("clients") if c["stage"] == "won"]
    out: dict[int, dict] = {}
    if not clients:
        return out
    att = Attribution(store, start, end, clients)

    def add(cid: int, a: int, b: int) -> None:
        d = out.setdefault(cid, {"secs": 0, "days": {}})
        d["secs"] += b - a
        day = datetime.fromtimestamp(a).date().isoformat()
        d["days"][day] = d["days"].get(day, 0) + (b - a)

    busy = _merge([(a, b) for cid, a, b, _ in att.meetings if cid in att.clients])
    for r in store.activity_between(start, end):
        if r["kind"] != "active":
            continue
        for cid, a, b in att.split(r, start, end):
            if cid is None or cid not in att.clients:
                continue
            for x, y in _minus((a, b), busy):  # PC time during a client meeting is counted by the meeting
                add(cid, x, y)
    counted: list[tuple[int, int]] = []
    for cid, a, b, _ in att.meetings:  # the whole meeting counts, even if the PC was idle (a phone call)
        if cid in att.clients:
            for x, y in _minus((a, b), _merge(counted)):  # two meetings at once count once
                add(cid, x, y)
            counted.append((a, b))
    return out


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _minus(span: tuple[int, int], holes: list[tuple[int, int]]) -> list[tuple[int, int]]:
    a, b = span
    out = []
    for x, y in holes:
        if y <= a or x >= b:
            continue
        if x > a:
            out.append((a, x))
        a = max(a, y)
    if a < b:
        out.append((a, b))
    return out


BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "arc.exe", "vivaldi.exe", "zen.exe"}


def suggest_words(exe: str, title: str) -> str:
    """Words to remember a window by: the project folder for editors and terminals, the site name (the last
    part of a browser title) for browsers, otherwise the first part of the title."""
    if not title:
        return ""
    ws = workspace_of(exe, title + " - x")
    if ws:
        return ws
    parts = [p.strip() for p in _SEP.split(title) if p.strip()]
    pick = parts[-1] if (exe or "").lower() in BROWSERS and len(parts) > 1 else parts[0]
    return pick[:40]


def label_blocks(store: Store, blocks: list[dict], start: int, end: int) -> None:
    """Mark each active timeline block with the client most of its time counts for (or none),
    plus a suggested rule (folder or main title words) for correcting it."""
    won = [c for c in store.rows("clients") if c["stage"] == "won"]
    names = {c["id"]: c["company"] or c["name"] for c in won}
    att = Attribution(store, start, end, won)
    meets = [(cid, a, b) for cid, a, b, _ in att.meetings if cid in att.clients]
    busy = _merge([(a, b) for _, a, b in meets])
    pieces = list(meets)  # a client's meeting counts for them whatever window was in front, as in the hours
    for r in store.activity_between(start, end):
        if r["kind"] == "active":
            pieces += [(cid, x, y) for cid, a, b in att.split(r, start, end) for x, y in _minus((a, b), busy)]
    for b in blocks:
        if b["kind"] != "active":
            continue
        tally: dict = {}
        for cid, a, z in pieces:
            lo, hi = max(a, b["start"]), min(z, b["end"])
            if lo < hi:
                tally[cid] = tally.get(cid, 0) + (hi - lo)
        best = max(tally.items(), key=lambda kv: kv[1]) if tally else (None, 0)
        b["client_id"] = best[0] if best[1] * 2 >= b["secs"] else None
        b["client"] = names.get(b["client_id"], "") if b["client_id"] else ""
        b["suggest"] = suggest_words(b.get("exe", ""), b["titles"][0] if b["titles"] else "")


def assign_span(store: Store, start: int, end: int, client_id: int | None, words: str = "", exe: str = "") -> dict:
    """'This stretch was <client>' (or not client work). With words, also learn a rule for next time."""
    if end <= start:
        raise ValueError("That stretch has no length")
    o = store.insert("hour_overrides", {"client_id": client_id, "start_ts": int(start), "end_ts": int(end)})
    rule = None
    words = ", ".join(_words(words))
    if words:
        rule = store.insert("hour_rules", {"client_id": client_id, "exe": (exe or "").lower(), "words": words})
    return {"override": o, "rule": rule}


def recent_workspaces(store: Store, days: int = 14) -> list[dict]:
    """Project folders seen in editor and terminal titles lately, with time and the client they count for."""
    end = now_ts()
    start = end - days * 86400
    won = [c for c in store.rows("clients") if c["stage"] == "won"]
    att = Attribution(store, start, end, won)
    seen: dict[str, dict] = {}
    for r in store.activity_between(start, end):
        if r["kind"] != "active":
            continue
        ws = workspace_of(r["exe"], r["title"])
        if not ws:
            continue
        w = seen.setdefault(ws.lower(), {"name": ws, "secs": 0, "client_id": None})
        w["secs"] += max(0, min(r["end_ts"], end) - max(r["start_ts"], start))
        if w["client_id"] is None:
            w["client_id"] = att.by_text(r["exe"], f"{r['app']} {r['title']}".lower())[1]
    return sorted((w for w in seen.values() if w["secs"] >= 300), key=lambda w: -w["secs"])


def period_bounds(period: str, today: date | None = None) -> tuple[int, int]:
    today = today or date.today()
    if period == "week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=7)
    elif period == "last_month":
        first = today.replace(day=1)
        end = first
        start = (first - timedelta(days=1)).replace(day=1)
    else:  # month
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    ts = lambda d: int(datetime.combine(d, datetime.min.time()).astimezone().timestamp())  # noqa: E731
    return ts(start), ts(end)


def next_invoice_number(store: Store) -> str:
    year = date.today().year
    rows = store.q("SELECT number FROM invoices WHERE number LIKE ?", (f"INV-{year}-%",))
    n = max([int(r["number"].rsplit("-", 1)[1]) for r in rows if r["number"].rsplit("-", 1)[1].isdigit()] or [0])
    return f"INV-{year}-{n + 1:03d}"


def build_invoice(store: Store, cid: int, start: int, end: int, rate: float | None = None,
                  extra_lines: list[dict] | None = None, due_days: int = 14) -> dict:
    c = store.get("clients", cid)
    if not c:
        raise ValueError("no such client")
    if c["billing"] == "salary":
        raise ValueError(f"{c['company'] or c['name']} is a salaried job, so it isn't invoiced")
    rate = float(rate if rate is not None else c["rate"] or 0)
    hrs = hours_by_client(store, start, end, [c]).get(cid, {"days": {}})
    lines = []
    for day, secs in sorted(hrs["days"].items()):
        h = round(secs / 3600 * 4) / 4  # quarter hours
        if h > 0:
            lines.append({"desc": f"Work on {datetime.fromisoformat(day).strftime('%a %d %b')}", "qty": h, "rate": rate})
    lines += extra_lines or []
    total = round(sum(float(l["qty"]) * float(l["rate"]) for l in lines), 2)
    now = now_ts()
    return store.insert("invoices", {
        "client_id": cid, "number": next_invoice_number(store), "issued_at": now, "due_at": now + due_days * 86400,
        "status": "draft", "currency": c["currency"] or "USD", "lines": json.dumps(lines), "total": total,
        "notes": f"Period: {datetime.fromtimestamp(start):%d %b %Y} – {datetime.fromtimestamp(end - 1):%d %b %Y}",
    })


def recompute_total(store: Store, inv_id: int, lines: list[dict]) -> dict:
    total = round(sum(float(l.get("qty") or 0) * float(l.get("rate") or 0) for l in lines), 2)
    return store.update("invoices", inv_id, {"lines": json.dumps(lines), "total": total})


def mark_paid(store: Store, inv_id: int) -> dict:
    inv = store.get("invoices", inv_id)
    if inv["status"] == "paid":
        return inv  # pressing Paid twice must not record the money twice
    store.update("invoices", inv_id, {"status": "paid", "paid_at": now_ts()})
    store.x("UPDATE milestones SET status='paid', paid_at=?, updated_at=? WHERE invoice_id=? AND status<>'paid'",
            (now_ts(), now_ts(), inv_id))
    if (inv["total"] or 0) > 0:  # an empty invoice is not money received
        store.insert("payments", {"client_id": inv["client_id"], "invoice_id": inv_id, "ts": now_ts(),
                                  "amount": inv["total"], "currency": inv["currency"], "note": f"Invoice {inv['number']}"})
        add_event(store, inv["client_id"], "payment", f"Paid {inv['currency']} {inv['total']:.2f} ({inv['number']})")
    return store.get("invoices", inv_id)


def unmark_paid(store: Store, inv_id: int) -> None:
    """Invoice moved back from Paid (to Draft or Sent): its payment is taken back out of earnings."""
    # the payment was created by marking it paid, so it goes for good (marking it paid again makes a new one)
    store.x("DELETE FROM payments WHERE invoice_id=?", (inv_id,))
    store.x("UPDATE milestones SET status='invoiced', paid_at=NULL, updated_at=? WHERE invoice_id=? AND status='paid'",
            (now_ts(), inv_id))
    store.update("invoices", inv_id, {"paid_at": None})


def delete_invoice(store: Store, inv_id: int, undo: bool = False) -> None:
    """Deleting an invoice also removes the payment recorded for it; undo brings both back."""
    inv = store.get("invoices", inv_id)
    if not inv:
        return
    stamp = inv["deleted_at"] if undo else now_ts()
    store.soft_delete("invoices", inv_id, undo)
    if undo:
        store.x("UPDATE payments SET deleted_at=NULL WHERE invoice_id=? AND deleted_at=?", (inv_id, stamp))
    else:
        store.x("UPDATE payments SET deleted_at=? WHERE invoice_id=? AND deleted_at IS NULL", (stamp, inv_id))


def earnings(store: Store, months: int = 6, currency: str | None = None) -> dict:
    """What came in, month by month, and what is unpaid. With `currency` the figures are that currency only and
    `also` holds the others ({"this_month": {"PKR": 5000}, ...}): different currencies are never added up."""
    today = date.today().replace(day=1)
    cur = (currency or "").upper()

    def split(sql: str, args: tuple = ()) -> tuple[float, dict[str, float]]:
        by = {r["c"]: round(r["t"], 2) for r in store.q(sql + " GROUP BY c", args) if r["t"]}
        if not cur:
            return round(sum(by.values()), 2), {}
        return by.pop(cur, 0), by

    pay_sql = "SELECT UPPER(COALESCE(NULLIF(currency,''),'USD')) AS c, SUM({}) AS t FROM payments WHERE deleted_at IS NULL AND ts>=? AND ts<?"
    buckets, others = [], []
    for i in range(months - 1, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0:
            m += 12
            y -= 1
        start = date(y, m, 1)
        end = (start + timedelta(days=32)).replace(day=1)
        s = int(datetime.combine(start, datetime.min.time()).astimezone().timestamp())
        e = int(datetime.combine(end, datetime.min.time()).astimezone().timestamp())
        total, rest = split(pay_sql.format("amount"), (s, e))
        buckets.append({"month": start.strftime("%b"), "total": total, "start": s, "end": e})
        others.append(rest)
    unpaid, unpaid_rest = split("SELECT UPPER(COALESCE(NULLIF(currency,''),'USD')) AS c, SUM(total) AS t FROM invoices "
                                "WHERE deleted_at IS NULL AND status='sent'")
    count = store.one("SELECT COUNT(*) AS n, COALESCE(SUM(due_at<?),0) AS late FROM invoices WHERE deleted_at IS NULL AND status='sent'",
                      (now_ts(),))
    fees, _ = split(pay_sql.format("fee"), (buckets[-1]["start"], buckets[-1]["end"]))
    return {"currency": cur or None, "fees_month": fees, "months": buckets, "this_month": buckets[-1]["total"],
            "last_month": buckets[-2]["total"] if months > 1 else 0,
            "outstanding": unpaid, "outstanding_count": count["n"], "overdue": count["late"],
            "also": {"this_month": others[-1], "last_month": others[-2] if months > 1 else {}, "outstanding": unpaid_rest}}


def invoice_html(inv: dict, client: dict, profile: dict) -> str:
    e = lambda s: html.escape(str(s or ""))  # noqa: E731
    lines = json.loads(inv["lines"] or "[]")
    cur = e(inv["currency"])
    rows = "".join(
        f"<tr><td>{e(l.get('desc'))}</td><td class=n>{float(l.get('qty') or 0):g}</td>"
        f"<td class=n>{float(l.get('rate') or 0):,.2f}</td><td class=n>{float(l.get('qty') or 0) * float(l.get('rate') or 0):,.2f}</td></tr>"
        for l in lines)
    d = lambda ts: datetime.fromtimestamp(ts).strftime("%d %B %Y")  # noqa: E731
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{e(inv['number'])}</title>
<style>
body{{font:14px/1.5 "Segoe UI",system-ui,sans-serif;color:#1d1d21;max-width:760px;margin:40px auto;padding:0 24px}}
h1{{font-size:28px;margin:0}} .top{{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:32px}}
.muted{{color:#6b6e76}} table{{width:100%;border-collapse:collapse;margin:24px 0}} th,td{{padding:8px 6px;border-bottom:1px solid #e4e4e7;text-align:left}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.5px;color:#6b6e76}} .n{{text-align:right;font-variant-numeric:tabular-nums}}
.total td{{border:0;font-weight:700;font-size:16px}} .box{{background:#f6f6f7;border-radius:8px;padding:12px 14px;white-space:pre-wrap}}
.badge{{display:inline-block;padding:2px 10px;border-radius:12px;background:#ffc43d;font-weight:600;font-size:12px}}
@media print{{.noprint{{display:none}} body{{margin:0 auto}}}}
</style></head><body>
<p class="noprint muted">Press Ctrl+P and choose "Save as PDF" to send this invoice.</p>
<div class="top"><div><h1>Invoice</h1><div class="muted">{e(inv['number'])}</div></div>
<div style="text-align:right"><b>{e(profile.get('name'))}</b><br><span class="muted" style="white-space:pre-wrap">{e(profile.get('address'))}</span><br>{e(profile.get('email'))}</div></div>
<div class="top"><div><div class="muted">Bill to</div><b>{e(client['company'] or client['name'])}</b><br>{e(client['name'] if client['company'] else '')}<br>{e(client['contact'])}</div>
<div style="text-align:right"><div class="muted">Issued</div>{d(inv['issued_at'])}<div class="muted" style="margin-top:6px">Due</div>{d(inv['due_at'])}
<div style="margin-top:6px"><span class="badge">{e(inv['status']).upper()}</span></div></div></div>
<table><thead><tr><th>Description</th><th class=n>Hours / qty</th><th class=n>Rate ({cur})</th><th class=n>Amount ({cur})</th></tr></thead>
<tbody>{rows}</tbody><tfoot><tr class="total"><td colspan=3 class=n>Total</td><td class=n>{cur} {inv['total']:,.2f}</td></tr></tfoot></table>
{f'<p class="muted">{e(inv["notes"])}</p>' if inv['notes'] else ''}
{f'<div class="muted">Payment details</div><div class="box">{e(profile.get("payment"))}</div>' if profile.get('payment') else ''}
</body></html>"""
