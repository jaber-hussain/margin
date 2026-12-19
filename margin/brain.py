"""What Margin asks the local AI to do: read captures, explain your day, brief you, answer questions.

Every function takes a LocalAI-like object (anything with chat()/chat_json()),
so tests can pass a fake. Results are always checked; if the AI fails or says
something unusable, callers fall back to the rule-based behaviour.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta

from .timeparse import describe_repeat

CATEGORIES = ["coding", "client work", "job hunting", "communication", "learning", "admin", "break", "entertainment", "other"]


def _now_line(now: datetime) -> str:
    return now.strftime("%A %d %B %Y, %H:%M") + f" (UTC{now.strftime('%z')[:3]}:{now.strftime('%z')[3:]})"


# ================================================================ capture
CAPTURE_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["note", "task", "reminder"]},
        "title": {"type": "string"},
        "when": {"type": "string", "description": "YYYY-MM-DDTHH:MM local time, or empty"},
        "repeat": {"type": "string", "enum": ["none", "daily", "weekdays", "weekly", "monthly"]},
    },
    "required": ["kind", "title", "when", "repeat"],
}

CAPTURE_SYSTEM = """You turn one line typed into a personal to-do pad into structured data.
The user is a freelance AI engineer. They may write in English, Urdu or Roman Urdu, with typos.

kind:
- "reminder": ANY day or time is mentioned (today, tomorrow, kal, parso, a weekday like thursday, a date,
  5pm, after lunch, tonight, in 20 min, next week…) or they say "remind me". A day/time word ALWAYS means reminder.
- "task": something to do with no time mentioned.
- "note": an idea, fact, link, snippet, or anything that isn't an action to do.
title: short and clean, in the user's language. Drop the time words and filler like "remind me to".
when: for reminders, the local date-time as YYYY-MM-DDTHH:MM. Resolve relative words against NOW.
  No time of day given: morning=09:00, afternoon=14:00, after lunch=14:00, evening=18:00, tonight=20:00, else 09:00.
  Never pick a time in the past; if a time today already passed and no day was given, use tomorrow.
  Empty string for notes and tasks.
repeat: "weekly" if they say every <weekday>, "daily" for every day, "weekdays" for workdays, else "none".
Reply with JSON only."""


def ai_capture(ai, text: str, now: datetime) -> dict | None:
    """Returns {kind,title,when(epoch|None),repeat} or None when the answer is unusable."""
    user = f"NOW: {_now_line(now)}\nTEXT: {text.strip()}"
    try:
        r = ai.chat_json(CAPTURE_SYSTEM, user, CAPTURE_SCHEMA, temperature=0.0, max_tokens=200, timeout=60)
    except Exception:
        return None
    kind = r.get("kind")
    title = (r.get("title") or "").strip()
    if kind not in ("note", "task", "reminder") or not title:
        return None
    when_ts = None
    if kind == "reminder":
        try:
            dt = datetime.strptime(r.get("when", "").strip()[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=now.tzinfo)
        except ValueError:
            return None
        if dt < now - timedelta(minutes=1) or dt > now + timedelta(days=400):
            return None
        when_ts = int(dt.timestamp())
    repeat = r.get("repeat") or "none"
    rule = None
    if kind == "reminder" and repeat != "none":
        dt = datetime.fromtimestamp(when_ts)
        rule = f"weekly:{dt.weekday()}" if repeat == "weekly" else repeat if repeat in ("daily", "weekdays", "monthly") else None
    return {"kind": kind, "title": title[:300], "when": when_ts, "repeat": rule,
            "repeat_label": describe_repeat(rule)}


# ============================================================ explain day
DAY_SCHEMA = {
    "type": "object",
    "properties": {
        "sessions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "start": {"type": "string"},
                    "end": {"type": "string"},
                    "category": {"type": "string", "enum": CATEGORIES},
                },
                "required": ["label", "start", "end", "category"],
            },
        },
        "summary": {"type": "string"},
        "standup": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["sessions", "summary", "standup"],
}

DAY_SYSTEM = f"""You read a log of which apps and windows someone used during a day and explain it as WORK.
The person is a freelance AI engineer who is also looking for clients.

Group the log into "sessions": stretches of time spent on ONE piece of work, even across several apps
(for example: VS Code on margin + Chrome on pywebview docs + terminal running pytest = one session "Building Margin's pad").
- label: what they were actually doing, specific (project, client, site, file names help). 3-8 words. No app names unless that's the point.
- start/end: HH:MM from the log. Sessions are in time order and don't overlap.
- category: one of {", ".join(CATEGORIES)}.
- Skip away/off periods unless long breaks are useful context (then category "break").
summary: 2-3 sentences in plain words: what the day was about and how focused it was.
standup: 2-5 short bullet points a freelancer could paste into a client update or standup ("Did X", "Started Y").
If COMMITS or GITHUB sections are given, the standup is built from them first: name the concrete change and keep
issue and PR numbers exactly as written (e.g. "Fixed #142 login redirect"). When a line shows a client or job in
[brackets], start that bullet with it ("[Pumpkindeal] Fixed #142 login redirect") and keep one client's bullets together.
Use only facts from the log. Reply with JSON only."""


def _hm(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def day_log_lines(summary: dict, limit: int = 160) -> list[str]:
    lines = []
    for b in summary["blocks"]:
        mins = max(1, round(b["secs"] / 60))
        if b["kind"] == "off":
            lines.append(f"{_hm(b['start'])}-{_hm(b['end'])} ({mins}m) PC off/asleep")
        elif b["kind"] == "away":
            lines.append(f"{_hm(b['start'])}-{_hm(b['end'])} ({mins}m) away")
        else:
            titles = "; ".join(t[:90] for t in b["titles"][:4])
            also = f" | quick looks: {', '.join(b['also'])}" if b["also"] else ""
            lines.append(f"{_hm(b['start'])}-{_hm(b['end'])} ({mins}m) {b['app']}: {titles}{also}")
    if len(lines) > limit:  # keep the longest stretches, in time order
        keep = sorted(range(len(lines)), key=lambda i: -summary["blocks"][i]["secs"])[:limit]
        lines = [lines[i] for i in sorted(keep)]
    return lines


def day_fingerprint(lines: list[str]) -> str:
    return hashlib.sha1("\n".join(lines).encode()).hexdigest()[:16]


def explain_day(ai, summary: dict, day_label: str, shipped: list[str] | None = None) -> dict:
    lines = day_log_lines(summary)
    if not lines and not shipped:
        return {"sessions": [], "summary": "Nothing recorded for this day.", "standup": []}
    user = f"DAY: {day_label}\nACTIVITY LOG (start-end, minutes, app: window titles):\n" + "\n".join(lines)
    if shipped:
        user += "\n\n" + "\n".join(shipped)
    r = ai.chat_json(DAY_SYSTEM, user, DAY_SCHEMA, temperature=0.2, max_tokens=1500, timeout=240)
    sessions = []
    for s in r.get("sessions", []):
        try:
            a = datetime.strptime(s["start"].strip()[:5], "%H:%M")
            b = datetime.strptime(s["end"].strip()[:5], "%H:%M")
        except (ValueError, KeyError, AttributeError):
            continue
        mins = int((b - a).total_seconds() // 60)
        if mins <= 0 or not str(s.get("label", "")).strip():
            continue
        cat = s.get("category") if s.get("category") in CATEGORIES else "other"
        sessions.append({"label": s["label"].strip()[:80], "start": s["start"][:5], "end": s["end"][:5],
                         "minutes": mins, "category": cat})
    by_cat: dict[str, int] = {}
    for s in sessions:
        by_cat[s["category"]] = by_cat.get(s["category"], 0) + s["minutes"]
    return {
        "sessions": sessions,
        "by_category": sorted(([k, v] for k, v in by_cat.items()), key=lambda kv: -kv[1]),
        "summary": str(r.get("summary", "")).strip()[:800],
        "standup": [str(x).strip()[:200] for x in r.get("standup", []) if str(x).strip()][:8],
    }


# ========================================================== morning brief
BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "bullets": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "bullets"],
}

BRIEF_SYSTEM = """You write a short morning brief for a freelance AI engineer who is hunting for clients.
Use ONLY the facts given. Be warm but brief, like a sharp assistant.
headline: one sentence (max 14 words) that sets up the day.
Write times in 12-hour format like 4:30 PM.
bullets: 3-5 short items, most important first: what's due today (with times), anything overdue or missed,
where yesterday's work left off (so they can resume), and one nudge about client hunting if nothing client-related is planned.
Reply with JSON only."""


def morning_brief(ai, now: datetime, tasks: list[dict], missed: list[dict], yesterday: dict | None,
                  yesterday_ai: dict | None, pinned_notes: list[dict]) -> dict:
    end_today = datetime.combine(now.date() + timedelta(days=1), datetime.min.time()).astimezone().timestamp()
    due = [t for t in tasks if t.get("due_at") and t["due_at"] < end_today and not t.get("done_at")]
    anytime = [t for t in tasks if not t.get("due_at") and not t.get("done_at")][:8]
    parts = [f"NOW: {_now_line(now)}"]
    parts.append("DUE TODAY / OVERDUE:\n" + ("\n".join(
        f"- {t['title']} at {datetime.fromtimestamp(t['due_at']).strftime('%a %H:%M')}"
        + (" (overdue)" if t["due_at"] < now.timestamp() else "") for t in due) or "- nothing"))
    parts.append("OPEN TASKS WITHOUT A TIME:\n" + ("\n".join(f"- {t['title']}" for t in anytime) or "- none"))
    if missed:
        parts.append("MISSED REMINDERS:\n" + "\n".join(f"- {a['title']}" for a in missed))
    if yesterday_ai and yesterday_ai.get("sessions"):
        parts.append("YESTERDAY (sessions):\n" + "\n".join(
            f"- {s['start']}-{s['end']} {s['label']} ({s['category']})" for s in yesterday_ai["sessions"][-8:]))
    elif yesterday and yesterday.get("apps"):
        parts.append("YESTERDAY (apps): " + ", ".join(f"{a['app']} {round(a['secs'] / 60)}m" for a in yesterday["apps"][:6]))
        last_titles = [t for b in yesterday["blocks"][-6:] if b["kind"] == "active" for t in b["titles"][:1]]
        if last_titles:
            parts.append("YESTERDAY ENDED WITH: " + "; ".join(last_titles[-4:]))
    if pinned_notes:
        parts.append("PINNED NOTES:\n" + "\n".join(f"- {n['body'][:120]}" for n in pinned_notes[:5]))
    r = ai.chat_json(BRIEF_SYSTEM, "\n\n".join(parts), BRIEF_SCHEMA, temperature=0.4, max_tokens=500, timeout=180)
    return {
        "headline": str(r.get("headline", "")).strip()[:160] or "Good morning.",
        "bullets": [str(b).strip()[:220] for b in r.get("bullets", []) if str(b).strip()][:6],
    }


# ==================================================================== ask
ASK_SYSTEM = """You are Margin, a private assistant living on the user's PC. The user is a freelance AI engineer.
Answer their question using ONLY the context below (their business facts, notes, tasks and activity timeline).
Numbers: copy amounts, hours and rates exactly as they appear in the context. Never add, subtract, multiply or
convert anything yourself; if the question needs a figure that isn't in the context, say you don't have it.
If the context doesn't contain the answer, say so plainly and suggest where they might look.
Be short and specific: lead with the answer, then at most a few bullet points ("- "). Times in 12-hour format.
Plain text, no markdown (no asterisks, no headings)."""

_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "what", "when", "did", "for", "with", "that", "this", "have", "was", "about", "from", "how",
         "where", "which", "who", "are", "you", "your", "my", "me", "kya", "ka", "ki", "ke", "hai", "tha"}


def _words(s: str) -> set[str]:
    return {w for w in _WORD.findall(s.lower()) if w not in _STOP}


def build_ask_context(question: str, now: datetime, notes: list[dict], tasks: list[dict],
                      days: list[tuple[str, dict, dict | None]]) -> str:
    """days: [(label, summary, ai_explanation_or_None)] newest first."""
    q = _words(question)
    parts = [f"NOW: {_now_line(now)}"]

    scored = sorted(notes, key=lambda n: (-(len(q & _words(n["body"])) + 2 * n.get("pinned", 0)), -n["updated_at"]))
    rel = [n for n in scored if q & _words(n["body"]) or n.get("pinned")][:12] or scored[:6]
    if rel:
        parts.append("NOTES:\n" + "\n".join(
            f"- ({datetime.fromtimestamp(n['updated_at']).strftime('%d %b')}) {n['body'][:400]}" for n in rel))

    open_t = [t for t in tasks if not t.get("done_at")]
    done_t = [t for t in tasks if t.get("done_at")]
    if open_t:
        parts.append("OPEN TASKS:\n" + "\n".join(
            f"- {t['title']}" + (f" (due {datetime.fromtimestamp(t['due_at']).strftime('%a %d %b %H:%M')})" if t.get("due_at") else "")
            for t in open_t[:30]))
    if done_t:
        parts.append("RECENTLY DONE:\n" + "\n".join(
            f"- {t['title']} (done {datetime.fromtimestamp(t['done_at']).strftime('%a %H:%M')})" for t in done_t[:15]))

    for i, (label, summ, explained) in enumerate(days):
        if not summ or not summ.get("blocks"):
            continue
        head = f"ACTIVITY {label}: active {round(summ['active_secs'] / 60)} min"
        if explained and explained.get("sessions"):
            body = "\n".join(f"- {s['start']}-{s['end']} {s['label']}" for s in explained["sessions"])
        elif i < 2:
            body = "\n".join("- " + ln for ln in day_log_lines(summ, limit=70))
        else:
            body = "- apps: " + ", ".join(f"{a['app']} {round(a['secs'] / 60)}m" for a in summ["apps"][:6])
        parts.append(head + "\n" + body)
    ctx = "\n\n".join(parts)
    return ctx[:24000]


def ask(ai, question: str, context: str) -> str:
    return ai.chat(ASK_SYSTEM, f"CONTEXT:\n{context}\n\nQUESTION: {question.strip()}", temperature=0.3,
                   max_tokens=600, timeout=240).strip()


WEEKLY_SYSTEM = """You write the opening of a weekly report for a freelance AI engineer, from figures Margin worked out.
Write 3 to 5 plain sentences: what went well, where the time went, and what needs attention next week
(for example a client below the target rate, an overdue invoice, or a lead waiting for a follow-up).
Copy every number exactly as written in the report; never add, compare or calculate figures yourself.
The report is about the week that just ended: call it "last week", never "this week".
Don't claim one thing caused another. No greeting, no headings, no lists, no markdown. Speak to the user as "you"."""


def weekly_summary(ai, report_text: str) -> str:
    text = ai.chat(WEEKLY_SYSTEM, report_text[:9000], temperature=0.3, max_tokens=350, timeout=240).strip()
    return re.sub(r"[*#]+", "", text).strip()


def cache_key(*parts: str) -> str:
    return hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:16]


# ============================================================ client hunt
LEAD_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "company": {"type": "string"},
        "source": {"type": "string", "enum": ["upwork", "linkedin", "fiverr", "referral", "email", "other"]},
        "need": {"type": "string"},
        "value": {"type": "number"},
        "contact": {"type": "string"},
    },
    "required": ["name", "company", "source", "need", "value", "contact"],
}

LEAD_SYSTEM = """Extract a sales lead from a short note a freelance AI engineer typed.
name: the person (or the job title if no person). company: their company or "" if unknown.
source: where it came from. need: what they want built, one short sentence.
value: budget in USD as a number, 0 if unknown. contact: email/phone/handle if given, else "".
Reply with JSON only."""


def extract_lead(ai, text: str) -> dict:
    r = ai.chat_json(LEAD_SYSTEM, text, LEAD_SCHEMA, temperature=0.0, max_tokens=300, timeout=60)
    return {
        "name": str(r.get("name", "")).strip()[:120] or text[:60],
        "company": str(r.get("company", "")).strip()[:120],
        "source": r.get("source") if r.get("source") in LEAD_SCHEMA["properties"]["source"]["enum"] else "other",
        "notes": str(r.get("need", "")).strip()[:500],
        "value": float(r.get("value") or 0),
        "contact": str(r.get("contact", "")).strip()[:200],
    }


PROPOSAL_SYSTEM = """You write short, specific freelance proposals for an AI engineer.
Rules: 120-220 words. Open with their problem in one sentence (no "Dear Sir", no "I am writing to").
Show you understood the job, propose a concrete approach in 2-4 bullets, mention ONE relevant past project
from the profile if it fits, suggest a quick next step (short call or a small paid first milestone).
Plain text only, no markdown: no asterisks or bold, write bullets as lines starting with "- ".
Friendly and confident, no buzzwords, no made-up facts about the freelancer."""


def draft_proposal(ai, client: dict, history: list[dict], profile: dict, extra: str = "") -> str:
    parts = [
        "ABOUT ME (the freelancer):\n" + (profile.get("about") or "AI engineer (LLMs, RAG, agents, automation)."),
        f"LEAD: {client['name']}" + (f" at {client['company']}" if client.get("company") else "") + f" (via {client.get('source')})",
        "WHAT THEY NEED / JOB POST:\n" + (client.get("notes") or "(not written down)"),
    ]
    if client.get("value"):
        parts.append(f"BUDGET: about {client['value']:.0f} {client.get('currency', 'USD')}")
    if history:
        parts.append("HISTORY:\n" + "\n".join(f"- {datetime.fromtimestamp(h['ts']):%d %b}: {h['kind']} {h['text']}"[:200] for h in history[:10]))
    if extra.strip():
        parts.append("EXTRA INSTRUCTIONS: " + extra.strip())
    return ai.chat(PROPOSAL_SYSTEM, "\n\n".join(parts), temperature=0.6, max_tokens=700, timeout=240).strip()


FOLLOWUP_SYSTEM = """Write a short, polite follow-up message (40-80 words) from a freelance AI engineer to a lead
who hasn't replied. Reference what was discussed, add one small useful idea or question, end with an easy yes/no.
Plain text without markdown, no subject line, no pressure."""


def draft_followup(ai, client: dict, history: list[dict]) -> str:
    ctx = f"LEAD: {client['name']} {client.get('company', '')}\nNEED: {client.get('notes', '')}\nHISTORY:\n" + "\n".join(
        f"- {datetime.fromtimestamp(h['ts']):%d %b}: {h['kind']} {h['text']}"[:200] for h in history[:8])
    return ai.chat(FOLLOWUP_SYSTEM, ctx, temperature=0.6, max_tokens=300, timeout=180).strip()


# ========================================================== meeting notes
MEETING_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "decisions": {"type": "array", "items": {"type": "string"}},
        "actions": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "owner": {"type": "string", "enum": ["me", "them"]},
            "due": {"type": "string"}}, "required": ["title", "owner", "due"]}},
    },
    "required": ["summary", "decisions", "actions"],
}

MEETING_SYSTEM = """You turn a call transcript into meeting notes for a freelance AI engineer.
Lines are labelled "You" (the engineer) and "Them" (the client or other people). The transcript is machine-made
and may have small errors; it may mix English and Urdu.
summary: 2-4 plain sentences: what the call was about and where things stand.
decisions: what was agreed (empty if nothing).
actions: concrete follow-ups. title is a short imperative ("Send the revised quote"). owner "me" if the engineer
said they would do it or was asked to, else "them". due: the time words used ("by Friday", "tomorrow") or "".
Use only what was said. Reply with JSON only."""


def meeting_notes(ai, transcript: str, title: str = "") -> dict:
    text = transcript if len(transcript) < 24000 else transcript[:12000] + "\n[...]\n" + transcript[-12000:]
    r = ai.chat_json(MEETING_SYSTEM, (f"MEETING: {title}\n" if title else "") + "TRANSCRIPT:\n" + text, MEETING_SCHEMA,
                     temperature=0.2, max_tokens=1200, timeout=600)
    acts = [{"title": str(a.get("title", "")).strip()[:160], "owner": "them" if a.get("owner") == "them" else "me",
             "due": str(a.get("due", "")).strip()[:60]} for a in r.get("actions", []) if str(a.get("title", "")).strip()]
    return {"summary": str(r.get("summary", "")).strip()[:1500],
            "decisions": [str(x).strip()[:200] for x in r.get("decisions", []) if str(x).strip()][:10],
            "actions": acts[:15]}


# ========================================================== spoken Urdu
_URDU_BASE = ("The text is a speech-to-text transcript of someone speaking Urdu, often mixed with English words. "
              "It may be written in Hindi (Devanagari) or Urdu letters and may have small recognition errors; fix "
              "obvious ones from context (an English word heard wrongly, for example). Don't add anything that wasn't said. ")
URDU_STYLE = {
    "roman": "Rewrite it in Roman Urdu: Urdu written with English letters, the way people type in chats "
             "(mujhe, kal, karna hai). Keep English words in English. Never use Hindi (Devanagari) letters.",
    "urdu": "Rewrite it in Urdu script, the Arabic-style letters Urdu is written in (like: مجھے کل یاد دلانا). "
            "Never use Hindi (Devanagari) letters. Write English words in Urdu letters as they were said.",
    "english": "Translate it into natural English.",
}


def urdu_rewrite(ai, text: str, style: str = "roman") -> str:
    out = ai.chat(_URDU_BASE + URDU_STYLE.get(style, URDU_STYLE["roman"]) + " Reply with only the text.", text,
                  temperature=0.1, max_tokens=400, timeout=60)
    return re.sub(r"^[\"'“]+|[\"'”]+$", "", out.strip()).strip()


def urdu_rewrite_lines(ai, lines: list[str], style: str = "roman") -> list[str]:
    """The same, for a meeting transcript: one call, same number of lines back (else the originals)."""
    if not lines:
        return lines
    schema = {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}}}, "required": ["lines"]}
    r = ai.chat_json(_URDU_BASE + URDU_STYLE.get(style, URDU_STYLE["roman"]) +
                     ' The input is a JSON list of lines; reply with {"lines": [...]} with exactly one output line per input line.',
                     json.dumps(lines, ensure_ascii=False), schema, temperature=0.1, max_tokens=4000, timeout=600)
    got = [str(x).strip() for x in r.get("lines", [])]
    return got if len(got) == len(lines) else lines
