"""Margin main process: wires storage, reminders, phone push, the local API and the pad window."""

from __future__ import annotations

import argparse
import json
from collections import OrderedDict
import logging
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from logging.handlers import RotatingFileHandler

from . import __version__
from . import activity, billing, brain, calendar_sync, crm, dayview, focus, gitlog, insights, meetings, recorder
from .voice import URDU_OUTPUT, Voice, VoiceError, LANGUAGES as VOICE_LANGUAGES, is_urdu, vocabulary
from . import roman
from .modules_api import ModulesMixin
from .search import Index
from .ai import AIError, LocalAI
from .ai_setup import Setup as AISetup
from . import backup as backups
from .backup import BackupError, backup_if_due
from .capture import guess
from .config import DATA_DIR, Config, load_config
from .db import Store, now_ts
from .notify import toast
from .phone import Phone, PhoneError
from .reminders import Engine
from .server import ApiError, Server
from .timeparse import describe_repeat, parse

log = logging.getLogger("margin")

WINDOW_TITLE = "Margin Pad"


def _hotkey_label(spec: str) -> str:
    return "+".join(p if p == "`" else p.capitalize() for p in spec.split("+"))


def setup_logging() -> None:
    logs = DATA_DIR / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(logs / "margin.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr is not None and sys.stderr.isatty():
        root.addHandler(logging.StreamHandler())


# =================================================================== event pad
class EventBus:
    """Fan-out of small JSON events to every open /api/events stream (the pad UI)."""

    def __init__(self):
        self._subs: list = []
        self._lock = threading.Lock()

    def subscribe(self):
        import queue

        q = queue.Queue(maxsize=100)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def publish(self, event: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except Exception:
                pass


class EventPad:
    """Pad stand-in when the window lives in the Tauri shell: requests become events for the UI,
    which asks Tauri to move the window."""

    def __init__(self, margin: "Margin"):
        self.m = margin
        self.hwnd = 0
        self.mode = "strip"
        self.user_hidden = False

    def set_mode(self, mode: str) -> str:
        self.m.events.publish({"type": "mode", "mode": mode})
        return mode

    def open(self) -> None:
        self.m.events.publish({"type": "open"})

    def open_capture(self) -> None:
        self.m.events.publish({"type": "capture"})

    def toggle_hidden(self) -> None:
        self.m.events.publish({"type": "toggle"})

    def push_js(self, code: str) -> None:
        self.m.events.publish({"type": "refresh"})

    def detach(self) -> None:
        pass


# ========================================================================= margin
class Margin(ModulesMixin):
    def __init__(self, cfg: Config, store: Store, token: str | None = None, headless: bool = False):
        self.cfg = cfg
        self.store = store
        self.token = token or secrets.token_urlsafe(24)
        self.headless = headless
        self.events = EventBus()
        self.shell_hotkey = os.environ.get("MARGIN_HOTKEY", "")
        self.stopping = threading.Event()
        self.wake = threading.Event()
        self.started_at = now_ts()
        self.pad = EventPad(self)
        self.tracker: activity.Tracker | None = None
        self.ai = LocalAI(cfg.ai_url, cfg.ai_model, keep_alive=cfg.ai_keep_alive)
        self.ai_status: dict = {"available": False, "reason": "Checking…"}
        self._ai_cache: OrderedDict[str, dict | None] = OrderedDict()
        self._ai_jobs: set[str] = set()
        self._last_warm = 0.0
        self.search_index = Index(store, self.ai)
        self.ai_setup = AISetup(cfg.ai_url)
        self.voice = Voice(DATA_DIR)
        self._voice_rec: recorder.Recorder | None = None
        self._meeting: dict | None = None
        self._voice_lock = threading.Lock()

        def phone_factory():
            if self.cfg.phone_enabled and self.cfg.ntfy_topic:
                return self._phone()
            return None

        phone_factory.raw = self._phone
        self.engine = Engine(store, phone_factory, on_alert=self._on_alert)

    def _phone(self) -> Phone:
        return Phone(self.cfg.ntfy_server, self.cfg.ntfy_topic, hide_text=self.cfg.phone_hide_text)

    def changed(self) -> None:
        self.engine.mark_changed()
        self.wake.set()

    # ------------------------------------------------------------ background
    def run_engine(self) -> None:
        last_backup_check = 0.0
        while not self.stopping.is_set():
            try:
                self.engine.tick()
            except Exception:
                log.exception("engine tick failed")
            try:
                self._focus_tick()
            except Exception:
                log.exception("focus check failed")
            if time.time() - last_backup_check > 3600:
                last_backup_check = time.time()
                try:
                    backup_if_due(self.store, self.cfg.backup_dir, self.cfg.backup_keep)
                    backups.offsite_copy(self.store, self.cfg)
                    self.store.prune_activity(now_ts() - self.cfg.activity_keep_days * 86400)
                    if billing.retainer_reminders(self.store):
                        self.changed()
                except Exception:
                    log.exception("backup/prune failed")
            self.wake.wait(5)
            self.wake.clear()

    def _on_alert(self, alerts: list[dict]) -> None:
        missed = [a for a in alerts if a["missed"]]
        live = [a for a in alerts if not a["missed"]]
        for a in live:
            toast("⏰ " + a["title"], _fmt(a["due_at"]), on_click=self.pad.open)
        if missed:
            names = ", ".join(a["title"] for a in missed[:3]) + ("…" if len(missed) > 3 else "")
            toast(f"While you were away: {len(missed)} missed", names, on_click=self.pad.open)
        # The pad doesn't pop open on its own: the notification and the island's badge announce it,
        # and clicking either opens the pad.
        self.pad.push_js("window.margin && margin.refresh(true)")

    # -------------------------------------------------------------- api: read
    def compact_state(self) -> dict:
        """Only the live values displayed on the island or side strip."""
        alerts = self.store.open_alerts()
        result = {
            "alert_count": len(alerts),
            "alert_title": alerts[0]["title"] if alerts else "",
            "next": self.store.one(
                """SELECT title, remind_at FROM tasks
                   WHERE deleted_at IS NULL AND done_at IS NULL
                     AND remind_state='pending' AND remind_at IS NOT NULL AND remind_at<>0
                   ORDER BY remind_at, COALESCE(due_at, 9e18), priority DESC, created_at DESC LIMIT 1"""
            ),
        }
        if self.cfg.placement != "top":
            _, end = activity.day_bounds(datetime.now().date())
            result["today"] = self.store.one(
                """SELECT COUNT(*) AS n FROM tasks WHERE done_at IS NULL AND deleted_at IS NULL
                   AND due_at<>0 AND due_at<?""", (end,)
            )["n"]
            result["active_today"] = self._activity_status()["active_today"]
        return result

    def state(self, known_lists: str | None = None) -> dict:
        now = now_ts()
        since = now - 86400
        with self.store.lock:
            version = self.store.list_version(since)
            lists = {} if known_lists == version else {
                "notes": self.store.list_notes(),
                "tasks": [self._task_view(t) for t in self.store.list_tasks(since)],
            }
        return {
            "version": __version__,
            "now": now,
            "list_version": version,
            **lists,
            "alerts": self.store.open_alerts(),
            "mode": self.pad.mode,
            "hotkey": self.shell_hotkey or _hotkey_label(self.cfg.hotkey),
            "settings": {
                "privacy_review_pending": self.cfg.privacy_review_pending,
                "onboarding_pending": self.cfg.onboarding_pending,
                "phone_enabled": self.cfg.phone_enabled,
                "phone_hide_text": self.cfg.phone_hide_text,
                "ntfy_server": self.cfg.ntfy_server,
                "ntfy_topic": self.cfg.ntfy_topic,
                "backup_dir": self.cfg.backup_dir,
                "tracking_enabled": self.cfg.tracking_enabled,
                "activity_keep_days": self.cfg.activity_keep_days,
                "ai_enabled": self.cfg.ai_enabled,
                "theme": self.cfg.theme,
                "placement": self.cfg.placement,
                "island_autohide": self.cfg.island_autohide,
                "ai_model": self.cfg.ai_model,
                "distractions": self.cfg.distractions or focus.DEFAULT_DISTRACTIONS,
                "glass": self.cfg.glass,
                "glass_intensity": self.cfg.glass_intensity,
                "work_start": self.cfg.work_start,
                "work_end": self.cfg.work_end,
                "inbox_enabled": self.cfg.inbox_enabled,
                "inbox_topic": self.cfg.inbox_topic,
                "calendar_count": len(self.cfg.calendar_urls),
                "calendar_synced": int(self.store.get_kv("calendar_synced") or 0),
                "calendar_error": self.store.get_kv("calendar_error") or "",
                "git_roots": self.cfg.git_roots,
                "git_available": bool(gitlog.git_exe()),
                "github_enabled": self.cfg.github_enabled,
                "github_token_set": bool(self.cfg.github_token),
                "gh_available": bool(gitlog._gh()),
            },
            "phone_status": self.engine.phone_status,
            "backup": {
                "last_day": self.store.get_kv("last_backup_day"),
                "offsite_dir": self.cfg.offsite_dir if self.cfg.offsite_key else "",
                "offsite_last": self.store.get_kv("last_offsite_day"),
                "offsite_error": self.store.get_kv("last_offsite_error") or "",
                "restore_pending": (DATA_DIR / backups.PENDING).exists(),
                "last_path": self.store.get_kv("last_backup_path"),
            },
            "data_dir": str(DATA_DIR),
            "activity": self._activity_status(),
            "ai": {**self.ai_status, "enabled": self.cfg.ai_enabled, "busy": sorted(self._ai_jobs)},
            "ai_setup": self.ai_setup.status(),
            "brief": self._brief_today(),
            "voice": self.voice_state(),
            "focus": focus.active(self.store),
            "focus_last": self.store.one("SELECT * FROM focus_sessions WHERE end_ts IS NOT NULL AND end_ts > ? "
                                         "ORDER BY end_ts DESC LIMIT 1", (now_ts() - 600,)),
            "weekly": self._weekly_latest_unseen(),
            "followups": [{"id": c["id"], "name": c["name"], "company": c["company"], "stage": c["stage_label"],
                           "last_contact": c["last_contact"]} for c in crm.followups(self.store)],
            "waiting": crm.waiting(self.store),
            "client_names": {c["id"]: c["company"] or c["name"] for c in self.store.rows("clients")},
            "lead_suggestions": len(self.lead_suggestions_cached()),
        }

    # ------------------------------------------------------- activity trail
    def start_tracker(self, own_pid: int | None = None) -> None:
        from . import winapi

        self.tracker = activity.Tracker(
            self.store,
            enabled=lambda: self.cfg.tracking_enabled,
            own_pid=own_pid or os.getpid(),
            fullscreen=lambda: winapi.foreground_is_fullscreen(self.pad.hwnd),
        )
        self.tracker.start()

    def _activity_status(self) -> dict:
        start, end = activity.day_bounds(datetime.now().date())
        now = now_ts()
        cur = self.tracker.cur if self.tracker else None
        active = self.store.active_seconds(start, end, now, cur)
        paused = int(self.store.get_kv("activity_paused_until", "0") or 0)
        return {
            "enabled": self.cfg.tracking_enabled,
            "running": self.tracker is not None,
            "paused_until": paused if paused > now else None,
            "active_today": max(0, active),
        }

    def activity_day(self, day: str | None) -> dict:
        d = datetime.strptime(day, "%Y-%m-%d").date() if day else datetime.now().date()
        start, end = activity.day_bounds(d)
        if self.tracker and self.tracker.cur:
            with self.tracker.lock:  # write the open stretch so "now" is included
                cur = self.tracker.cur
                if cur:
                    self.store.extend_activity(cur["id"], int(cur["last"]))
        rows = self.store.activity_between(start, end)
        out = activity.summarize(rows, start, end, now_ts())
        try:
            crm.label_blocks(self.store, out["blocks"], start, end)
        except Exception as e:  # the timeline must show even if a rule is broken
            log.warning("block labels skipped: %s", e)
        try:
            out["view"] = dayview.day_view(self.store, start, end, now_ts())
        except Exception as e:
            log.warning("day view skipped: %s", e)
            out["view"] = None
        out["meetings"] = self._day_meetings(start, end)
        out["notes_meetings"] = self.meetings_on(start, end)
        out["day"] = d.isoformat()
        out["is_today"] = d == datetime.now().date()
        return out

    def activity_pause(self, minutes: int) -> dict:
        until = now_ts() + minutes * 60 if minutes > 0 else 0
        self.store.set_kv("activity_paused_until", str(until))
        if self.tracker and until:
            self.tracker.close()
        return self._activity_status()

    def activity_forget(self, minutes: int) -> dict:
        removed = self.tracker.forget(minutes) if self.tracker else self.store.forget_activity_since(now_ts() - minutes * 60)
        return {"removed": removed}

    @staticmethod
    def _task_view(t: dict) -> dict:
        t = dict(t)
        t["repeat_label"] = describe_repeat(t["repeat"])
        return t

    # ------------------------------------------------------------ api: write
    def preview(self, text: str, force: str | None) -> dict:
        return guess(text, force=force).to_dict()

    def capture(self, text: str, force: str | None) -> dict:
        text = (text or "").strip()
        if not text:
            raise ApiError(400, "Nothing to save")
        if re.match(r"^\s*lead\s*:", text, flags=re.I):
            return {"kind": "lead", "item": self.lead_from_text(text)}
        smart = self._ai_cache.get(text) if self.cfg.ai_enabled else None
        if smart and (force in (None, smart["kind"]) or (force == "task" and smart["kind"] == "reminder")):
            kind = force or smart["kind"]
            if kind == "note":
                item = self.store.add_note(text)
            elif kind == "task" or not smart["when"]:
                item = self.store.add_task(smart["title"])
                kind = "task"
            else:
                item = self.store.add_task(smart["title"], due_at=smart["when"], remind_at=smart["when"], repeat=smart["repeat"])
            self.changed()
            return {"kind": kind, "item": item, "ai": True}
        g = guess(text, force=force)
        if g.kind == "note":
            item = self.store.add_note(g.body)
        elif g.kind == "task":
            item = self.store.add_task(g.title)
        else:
            if g.when is None:
                raise ApiError(400, "Add a time for the reminder, e.g. 'at 5pm', 'tomorrow', 'in 20 min'")
            ts = int(g.when.timestamp())
            if ts < now_ts() - 60 and not g.repeat:
                # Time already passed (e.g. "today 9am" typed at noon): an overdue task, no alarm.
                item = self.store.add_task(g.title, due_at=ts)
            else:
                item = self.store.add_task(g.title, due_at=ts, remind_at=ts, repeat=g.repeat)
        self.changed()
        return {"kind": g.kind, "item": item}

    # -- capture from the phone -----------------------------------------------------
    _inbox_last = 0.0

    def _inbox_tick(self, force: bool = False) -> int:
        """Pick up messages sent from the phone (every minute) and capture each one like typed text."""
        if not (self.cfg.inbox_enabled and self.cfg.inbox_topic):
            return 0
        if not force and time.time() - self._inbox_last < 60:
            return 0
        self._inbox_last = time.time()
        since = self.store.get_kv("inbox_since") or str(int(time.time()) - 600)
        try:
            msgs = self._phone().poll(self.cfg.inbox_topic, since)
        except PhoneError as e:
            log.info("phone inbox: %s", e)
            return 0
        n = 0
        for m in msgs:
            self.store.set_kv("inbox_since", m["id"])  # never capture the same message twice
            text = " ".join(x for x in (m["title"], m["message"]) if x).strip()
            if not text:
                continue
            try:
                res = self.capture_text(text, source="phone")
            except Exception as e:  # one bad message must not stop the rest
                log.warning("phone capture failed for %r: %s", text[:60], e)
                continue
            n += 1
            item = res.get("item") or {}
            toast("📱 From your phone", f"{res['kind'].title()}: {item.get('title') or item.get('name') or text[:80]}",
                  on_click=self.pad.open)
        if n:
            self.pad.push_js("window.margin && margin.refresh(true)")
        return n

    def capture_text(self, text: str, source: str = "") -> dict:
        """Capture text that arrived without the pad's preview (phone): let the AI read it first if it can,
        and save a reminder without a time as a task instead of refusing it."""
        try:
            if self.cfg.ai_enabled and self._ai_ready(background=True):
                self.capture_ai(text)
        except Exception as e:
            log.info("AI read of a %s capture skipped: %s", source or "remote", e)
        try:
            return self.capture(text, None)
        except ApiError:
            return self.capture(text, "task")

    def inbox_settings(self, body: dict) -> dict:
        if body.get("new_topic") or (body.get("enabled") and not self.cfg.inbox_topic):
            self.cfg.inbox_topic = "margin-in-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y").lower()
            self.store.set_kv("inbox_since", str(int(time.time())))
        if "enabled" in body:
            self.cfg.inbox_enabled = bool(body["enabled"])
            if self.cfg.inbox_enabled:
                self.store.set_kv("inbox_since", self.store.get_kv("inbox_since") or str(int(time.time())))
        self.cfg.save()
        return {"enabled": self.cfg.inbox_enabled, "topic": self.cfg.inbox_topic}

    def inbox_check(self) -> dict:
        return {"captured": self._inbox_tick(force=True)}

    # -- voice capture -------------------------------------------------------------------
    def voice_state(self) -> dict:
        st = self.voice.status()
        m = self._meeting
        return {**st, "listening": self._voice_rec is not None,
                "meeting": {"id": m["id"], "start": m["start"], "title": m["title"]} if m else None,
                "language": self.cfg.voice_language, "urdu_output": self._urdu_style(),
                "urdu_outputs": [[k, v] for k, v in URDU_OUTPUT.items()],
                "languages": [[k, v] for k, v in VOICE_LANGUAGES.items()]}

    def _urdu_style(self) -> str:
        if self.cfg.voice_translate and self.cfg.voice_urdu == "roman":
            return "english"  # the old "Write Urdu speech as English text" box was ticked
        return self.cfg.voice_urdu if self.cfg.voice_urdu in URDU_OUTPUT else "roman"

    def _whisper_language(self) -> str:
        # Whisper reads spoken Urdu most accurately as "Hindi" (Urdu mode mangles English words like "remind");
        # Margin then rewrites it in the form you chose
        return "hi" if self.cfg.voice_language == "ur" else self.cfg.voice_language

    def _urdu_text(self, text: str) -> str:
        """Whisper's Hindi-letter reading of Urdu speech -> Roman Urdu (or Urdu script / English)."""
        style = self._urdu_style()
        if self.cfg.ai_enabled and self._ai_ready():
            try:
                out = brain.urdu_rewrite(self.ai, text, style)
                if out and not (style != "english" and roman.has_devanagari(out)):
                    return out
            except AIError as e:
                log.info("Urdu rewrite skipped: %s", e)
        return roman.to_roman(text) if roman.has_devanagari(text) else text  # without the AI: letters only

    def _urdu_lines(self, lines: list[str]) -> list[str]:
        style = self._urdu_style()
        if self.cfg.ai_enabled and self._ai_ready():
            try:
                out = brain.urdu_rewrite_lines(self.ai, lines, style)
                if out is not lines:
                    return out
            except (AIError, ValueError) as e:
                log.info("Urdu rewrite skipped: %s", e)
        return [roman.to_roman(x) if roman.has_devanagari(x) else x for x in lines]

    def _vocabulary(self) -> str:
        names = []
        for c in self.store.rows("clients"):
            names += [c["company"], c["name"]] + [w.strip() for w in (c["match"] or "").split(",")]
        return vocabulary(names)

    def voice_last(self) -> dict:
        import base64
        wav = self.voice.dir / "last.wav"
        if not wav.is_file():
            return {"text": "", "audio": ""}
        peak = float(self.store.get_kv("voice_last_raw_peak") or 0)
        return {"text": self.store.get_kv("voice_last_text") or "", "at": int(wav.stat().st_mtime),
                "mic_level": round(peak, 3), "mic_quiet": 0 < peak < 0.1,
                "audio": "data:audio/wav;base64," + base64.b64encode(wav.read_bytes()).decode()}

    def voice_upgrade(self) -> dict:
        self.voice.upgrade_async()
        return self.voice_state()

    def voice_setup(self, body: dict) -> dict:
        build = "cpu" if body.get("build") == "cpu" else "gpu"
        self.voice.setup_async(build)
        return self.voice_state()

    def voice_start(self) -> dict:
        if not self.voice.status()["ready"]:
            raise ApiError(409, "Set up voice in Settings first")
        with self._voice_lock:
            if self._voice_rec is None:
                if self._meeting:
                    raise ApiError(409, "A meeting is being recorded")
                try:
                    self._voice_rec = recorder.Recorder().start()
                except recorder.RecorderError as e:
                    raise ApiError(502, str(e))
                threading.Thread(target=lambda: self.voice.quick.ensure(wait=False), daemon=True).start()  # load while you talk
        return {"listening": True}

    def voice_stop(self, notify: bool = False) -> dict:
        with self._voice_lock:
            rec, self._voice_rec = self._voice_rec, None
        if rec is None:
            return {"text": "", "kind": None}
        parts = rec.stop()
        audio = parts.get("mic")
        if audio is not None and audio.size:
            # the last clip stays on this PC (overwritten each time) so you can hear what Margin heard
            recorder.write_wav(self.voice.dir / "last.wav", audio)
            self.store.set_kv("voice_last_text", "")
            self.store.set_kv("voice_last_raw_peak", str(rec.raw_peak))
        if audio is None or not recorder.has_speech(audio, 0.3):
            if notify:
                toast("🎙 Didn't hear anything", "Hold Ctrl+Alt+R while you speak, then let go.")
            return {"text": "", "kind": None, "error": "Didn't hear anything"}
        wav = self.voice.dir / "last.wav"
        lang = self._whisper_language()
        try:
            # the English word list only helps English; for Urdu it nudges Whisper towards English words
            text = self.voice.quick_text(wav, lang, False, self._vocabulary() if lang != "hi" else "")
        except VoiceError as e:
            raise ApiError(502, str(e))
        if text and (lang == "hi" or is_urdu(self.voice.last_language) or roman.has_devanagari(text)):
            text = self._urdu_text(text)
        self.store.set_kv("voice_last_text", text)
        if not text:
            return {"text": "", "kind": None, "error": "Couldn't make out any words"}
        res = self.capture_text(text, source="voice")
        item = res.get("item") or {}
        if notify:
            toast("🎙 Saved", f"{res['kind'].title()}: {item.get('title') or item.get('body') or item.get('name') or text}"[:200],
                  on_click=self.pad.open)
        self.pad.push_js("window.margin && margin.refresh(true)")
        return {"text": text, "kind": res["kind"], "item": item}

    # -- meeting notes ---------------------------------------------------------------------
    def meeting_start(self, body: dict) -> dict:
        if not self.voice.status()["ready"]:
            raise ApiError(409, "Set up voice in Settings first")
        with self._voice_lock:
            if self._meeting or self._voice_rec:
                raise ApiError(409, "Already recording")
            now = now_ts()
            title = str(body.get("title") or "").strip() or meetings.calendar_title(self.store, now - 900, now + 900)
            try:
                rec = recorder.Recorder(loopback=True).start()
            except recorder.RecorderError as e:
                raise ApiError(502, str(e))
            row = meetings.start_row(self.store, title)
            self._meeting = {"id": row["id"], "start": row["start_ts"], "title": title, "rec": rec}
        self.changed()
        return self.voice_state()

    def meeting_stop(self) -> dict:
        with self._voice_lock:
            m, self._meeting = self._meeting, None
        if not m:
            raise ApiError(409, "No meeting is being recorded")
        parts = m["rec"].stop()
        folder = DATA_DIR / "meetings"
        # a side with no speech is never sent to Whisper (it invents words from silence)
        mic = (recorder.write_wav(folder / f"meeting-{m['id']}-you.wav", parts["mic"])
               if parts.get("mic") is not None and recorder.has_speech(parts["mic"]) else None)
        sysw = (recorder.write_wav(folder / f"meeting-{m['id']}-them.wav", parts["system"])
                if parts.get("system") is not None and recorder.has_speech(parts["system"]) else None)
        self.store.update("meeting_notes", m["id"], {"end_ts": now_ts(), "status": "transcribing"})

        def work() -> None:
            try:
                ready = self.cfg.ai_enabled and self._ai_ready()
                if ready:
                    self._ai_jobs.add("meeting")
                note = meetings.process(self.store, self.voice, self.ai, m["id"], mic, sysw, self._whisper_language(), ready,
                                        prompt=self._vocabulary() if self._whisper_language() != "hi" else "",
                                        rewrite=self._urdu_lines)
                n = sum(1 for a in json.loads(note["actions"] or "[]") if a.get("task_id"))
                toast("📝 Meeting notes ready", (m["title"] or "Your call") + (f" · {n} task{'s' if n != 1 else ''} added" if n else ""),
                      on_click=self.pad.open)
            except Exception as e:  # noqa: BLE001
                log.warning("meeting notes failed: %s", e)
                toast("📝 Meeting notes failed", str(e)[:150])
            finally:
                self._ai_jobs.discard("meeting")
                self.changed()
                self.pad.push_js("window.margin && margin.refresh(true)")

        threading.Thread(target=work, daemon=True, name="meeting-notes").start()
        self.changed()
        return {"id": m["id"], "status": "transcribing"}

    def _meeting_names(self) -> dict:
        return {c["id"]: c["company"] or c["name"] for c in self.store.rows("clients")}

    def meetings_on(self, start: int, end: int) -> list[dict]:
        names = self._meeting_names()
        rows = self.store.q("""SELECT id, title, start_ts, end_ts, client_id, status, summary, error, actions, decisions,
                               '[]' AS transcript, created_at, updated_at, deleted_at FROM meeting_notes
                               WHERE deleted_at IS NULL AND status<>'recording' AND start_ts>=? AND start_ts<? ORDER BY start_ts""",
                            (start, end))
        return [meetings.view(r, names) for r in rows]

    def meeting_get(self, mid: int) -> dict:
        row = self.store.get("meeting_notes", mid)
        if not row or row["deleted_at"]:
            raise ApiError(404, "No such meeting")
        return meetings.view(row, self._meeting_names())

    def meeting_delete(self, mid: int, undo: bool = False) -> None:
        self.store.soft_delete("meeting_notes", mid, undo)
        self.changed()

    # -- calendars ------------------------------------------------------------------------
    _cal_last = 0.0

    def _day_meetings(self, start: int, end: int) -> list[dict]:
        rows = calendar_sync.meetings_between(self.store, start, end)
        if not rows:
            return []
        won = [c for c in self.store.rows("clients") if c["stage"] == "won"]
        names = {c["id"]: c["company"] or c["name"] for c in won}
        att = crm.Attribution(self.store, start, end, won)
        out = []
        for m in rows:
            cid = att.meeting_owner(f"{m['title']} {m['calendar']}")
            out.append({"start": m["start_ts"], "end": m["end_ts"], "title": m["title"], "calendar": m["calendar"],
                        "client": names.get(cid, "")})
        return out

    def calendar_sync_now(self, force: bool = True) -> dict:
        if not self.cfg.calendar_urls:
            raise ApiError(400, "Add a calendar address first")
        self._cal_last = time.time()
        res = calendar_sync.sync(self.store, self.cfg.calendar_urls)
        self.store.set_kv("calendar_synced", str(now_ts()))
        self.store.set_kv("calendar_error", "; ".join(res["errors"]))
        self.changed()
        return res

    def _calendar_tick(self) -> None:
        if self.cfg.calendar_urls and time.time() - self._cal_last > 15 * 60:
            try:
                self.calendar_sync_now()
            except ApiError:
                pass

    # -- focus blocks -----------------------------------------------------------------
    _focus_nudged = 0.0

    def _distractions(self) -> list[str]:
        return focus.words(self.cfg.distractions or focus.DEFAULT_DISTRACTIONS)

    def focus_start(self, body: dict) -> dict:
        if focus.active(self.store):
            raise ApiError(409, "A focus block is already running")
        minutes = int(body.get("minutes") or 25)
        if minutes not in (25, 50):
            minutes = max(5, min(120, minutes))
        tid = int(body["task_id"]) if body.get("task_id") else None
        task = self.store.get_task(tid) if tid else None
        title = (task or {}).get("title") or str(body.get("title") or "Focus")
        fs = focus.start(self.store, tid, title, minutes)
        self._focus_nudged = 0.0
        self.changed()
        return fs

    def focus_stop(self) -> dict | None:
        fs = focus.active(self.store)
        if not fs:
            return None
        res = focus.finish(self.store, fs, self._distractions())
        self.changed()
        return res

    def _focus_tick(self) -> None:
        """Every few seconds: end a block whose time is up, and nudge if you've drifted for a while."""
        fs = focus.active(self.store)
        if not fs:
            return
        now = time.time()
        if now >= fs["planned_end"]:
            res = focus.finish(self.store, fs, self._distractions())
            toast("🎯 Focus block done", f"{fs['title']}: {round(res['focused'] / 60)} min focused, "
                  f"{round(res['drifted'] / 60)} min drifted", on_click=self.pad.open)
            self.pad.push_js("window.margin && margin.refresh(true)")
            return
        cur = self.tracker.cur if self.tracker else None
        if not cur or cur["key"][0] != "active":
            return
        _, exe, title = cur["key"]
        if (focus.is_distraction(f"{exe} {title}", self._distractions()) and now - cur["start"] >= focus.NUDGE_AFTER
                and now - self._focus_nudged >= focus.NUDGE_EVERY):
            self._focus_nudged = now
            self.store.update("focus_sessions", fs["id"], {"nudges": fs["nudges"] + 1})
            left = max(1, round((fs["planned_end"] - now) / 60))
            toast("🎯 Back to your focus block?", f"{fs['title']} · {left} min left", on_click=self.pad.open)

    # -- day planner and board ------------------------------------------------------
    def plan_day(self, body: dict) -> dict:
        """Set the ordered list of tasks planned for a day; tasks taken out of it are unplanned."""
        day = str(body.get("day", ""))
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            raise ApiError(400, "Bad day")
        ids = [int(i) for i in body.get("ids", [])]
        for old in self.store.q("SELECT id FROM tasks WHERE planned_day=? AND deleted_at IS NULL", (day,)):
            if old["id"] not in ids:
                self.store.update_task(old["id"], planned_day=None, plan_order=0)
        for n, tid in enumerate(ids):
            self.store.update_task(tid, planned_day=day, plan_order=n)
        self.changed()
        return {"day": day, "ids": ids}

    def board_move(self, tid: int, column: str) -> dict:
        if column not in ("todo", "doing", "done"):
            raise ApiError(400, "Pick To do, Doing or Done")
        t = self.store.get_task(tid)
        if not t:
            raise ApiError(404, "No such task")
        if column == "done":
            self.store.set_done(tid, True)
            self.store.update_task(tid, doing=0)
        else:
            if t["done_at"]:
                self.store.set_done(tid, False)
            self.store.update_task(tid, doing=1 if column == "doing" else 0)
        self.changed()
        return self.store.get_task(tid)

    def edit_task(self, tid: int, body: dict) -> dict:
        fields = {k: body[k] for k in ("title", "notes", "priority") if k in body}
        if "estimate_min" in body:
            fields["estimate_min"] = max(0, min(24 * 60, int(body["estimate_min"] or 0)))
        if "client_id" in body:
            fields["client_id"] = int(body["client_id"]) if body["client_id"] not in (None, "", 0, "0") else None
        if "planned_day" in body:
            fields["planned_day"] = body["planned_day"] or None
        if body.get("clear_when"):
            fields.update(remind_at=None, due_at=None, repeat=None)
        elif body.get("when_text"):
            p = parse(body["when_text"])
            if not p.when:
                raise ApiError(400, f"Couldn't understand the time '{body['when_text']}'")
            ts = int(p.when.timestamp())
            fields.update(remind_at=ts, due_at=ts, repeat=p.repeat)
        task = self.store.update_task(tid, **fields)
        if "remind_at" in fields:
            self.store.ack_alerts_for_task(tid)  # rescheduled: the old alert is handled
        self.changed()
        return self._task_view(task) if task else None

    def task_done(self, tid: int, done: bool) -> dict | None:
        task = self.store.set_done(tid, done)
        self.changed()
        return self._task_view(task) if task else None

    def snooze(self, tid: int, minutes: int) -> dict | None:
        ts = now_ts() + max(1, minutes) * 60
        task = self.store.get_task(tid)
        if not task:
            raise ApiError(404, "no such task")
        self.store.ack_alerts_for_task(tid)
        if task["repeat"]:
            # Keep the routine's schedule; add a one-off follow-up instead.
            self.store.add_task(task["title"], due_at=ts, remind_at=ts)
        else:
            self.store.update_task(tid, remind_at=ts)
        self.changed()
        return self._task_view(self.store.get_task(tid))

    def delete_task(self, tid: int) -> None:
        self.store.delete_task(tid)
        self.changed()

    def restore_task(self, tid: int) -> None:
        self.store.restore_task(tid)
        self.changed()

    def parse_when(self, text: str) -> dict:
        p = parse(text)
        return {
            "when": int(p.when.timestamp()) if p.when else None,
            "repeat": p.repeat,
            "repeat_label": describe_repeat(p.repeat),
        }

    def finish_onboarding(self, body: dict) -> dict:
        if not self.cfg.onboarding_pending:
            raise ApiError(409, "Setup is already complete.")
        changes = {"onboarding_pending": False}
        if body.get("skip") is not True:
            if body.get("theme") not in ("system", "light", "dark") or body.get("placement") not in ("top", "left", "right"):
                raise ApiError(400, "Choose a theme and a position.")
            for key in ("work_start", "work_end"):
                if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(body.get(key, ""))):
                    raise ApiError(400, "Enter valid work hours.")
            if body["work_start"] >= body["work_end"]:
                raise ApiError(400, "Choose an end time after the start time.")
            for key in ("tracking_enabled", "ai_enabled", "phone_enabled", "phone_hide_text"):
                if not isinstance(body.get(key), bool):
                    raise ApiError(400, "Check your privacy choices.")
                changes[key] = body[key]
            for key in ("theme", "placement", "work_start", "work_end"):
                changes[key] = body[key]
        self.cfg.save(changes=changes)
        self.changed()
        return self.state()["settings"]

    def update_settings(self, body: dict) -> dict:
        privacy = {}
        for key in ("phone_enabled", "phone_hide_text", "tracking_enabled", "ai_enabled", "privacy_review_pending"):
            if key not in body:
                continue
            if not isinstance(body[key], bool):
                raise ApiError(400, f"Expected true or false for {key}")
            if key != "privacy_review_pending" or body[key] is False:
                privacy[key] = body[key]
        if body.get("placement") in ("top", "right", "left"):
            self.cfg.placement = body["placement"]
        if body.get("theme") in ("system", "light", "dark"):
            self.cfg.theme = body["theme"]
        if "ai_model" in body:
            self.cfg.ai_model = str(body["ai_model"] or "")
            self.ai.model = self.cfg.ai_model
        if "distractions" in body:
            self.cfg.distractions = ", ".join(focus.words(str(body["distractions"])))
        if "glass" in body:
            self.cfg.glass = bool(body["glass"])
        if "glass_intensity" in body:
            try:
                self.cfg.glass_intensity = max(0, min(100, int(body["glass_intensity"])))
            except (TypeError, ValueError):
                pass
        for key in ("work_start", "work_end"):
            if key in body and re.match(r"^\d{1,2}:\d{2}$", str(body[key]).strip()):
                h, m = str(body[key]).strip().split(":")
                setattr(self.cfg, key, f"{int(h):02d}:{int(m):02d}")
        if "island_autohide" in body:
            self.cfg.island_autohide = bool(body["island_autohide"])
        if body.get("voice_language") in VOICE_LANGUAGES:
            self.cfg.voice_language = body["voice_language"]
        if body.get("voice_urdu") in URDU_OUTPUT:
            self.cfg.voice_urdu = body["voice_urdu"]
            self.cfg.voice_translate = False
        if "calendar_urls" in body:
            raw = body["calendar_urls"]
            items = raw if isinstance(raw, list) else str(raw).splitlines()
            self.cfg.calendar_urls = [str(x).strip() for x in items if str(x).strip()][:5]
            self._cal_last = 0.0  # sync on the next round
            if not self.cfg.calendar_urls:
                self.store.x("DELETE FROM calendar_events")
        if "git_roots" in body:
            raw = body["git_roots"]
            items = raw if isinstance(raw, list) else str(raw).splitlines()
            self.cfg.git_roots = [str(x).strip().strip('"') for x in items if str(x).strip()][:20]
            self._shipped_cache.clear()
        if "github_enabled" in body:
            self.cfg.github_enabled = bool(body["github_enabled"])
        if "github_token" in body:
            self.cfg.github_token = str(body["github_token"] or "").strip()
        if "backup_dir" in body and str(body["backup_dir"]).strip():
            self.cfg.backup_dir = str(body["backup_dir"]).strip()
        if body.get("new_topic"):
            self.cfg.ntfy_topic = "margin-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y").lower()
            self.store.x("UPDATE tasks SET phone_seq=NULL, phone_for=NULL")
        self.cfg.save(changes=privacy)
        self.changed()
        return self.state()["settings"]

    def phone_test(self) -> dict:
        if not self.cfg.phone_enabled:
            raise ApiError(409, "Turn on phone reminders before sending a test.")
        try:
            self._phone().test()
        except PhoneError as e:
            raise ApiError(502, f"Couldn't reach ntfy: {e}")
        return {"sent": True}

    def backup_now(self) -> dict:
        path = backup_if_due(self.store, self.cfg.backup_dir, self.cfg.backup_keep, force=True)
        return {"path": str(path)}

    def offsite_setup(self, body: dict) -> dict:
        try:
            backups.setup_offsite(self.cfg, str(body.get("folder", "")), str(body.get("passphrase", "")))
        except BackupError as e:
            raise ApiError(400, str(e))
        path = backups.offsite_copy(self.store, self.cfg, force=True)
        if not path:
            raise ApiError(502, self.store.get_kv("last_offsite_error") or "The first encrypted copy failed")
        return {"path": str(path)}

    def offsite_off(self) -> None:
        self.cfg.offsite_dir = self.cfg.offsite_key = self.cfg.offsite_salt = ""
        self.cfg.save()

    def offsite_now(self) -> dict:
        path = backups.offsite_copy(self.store, self.cfg, force=True)
        if not path:
            raise ApiError(502, self.store.get_kv("last_offsite_error") or "Turn the encrypted copy on first")
        return {"path": str(path)}

    def backups_list(self) -> list[dict]:
        return backups.list_backups(self.store, self.cfg)

    def restore_stage(self, body: dict) -> dict:
        try:
            return backups.stage_restore(DATA_DIR, str(body.get("path", "")), str(body.get("passphrase", "")))
        except BackupError as e:
            raise ApiError(400, str(e))

    def import_text(self, text: str) -> dict:
        text = (text or "").replace("\r\n", "\n").strip()
        if not text:
            raise ApiError(400, "Paste some notes first")
        if re.search(r"^\s*-{3,}\s*$", text, flags=re.M):
            parts = re.split(r"^\s*-{3,}\s*$", text, flags=re.M)
        else:
            parts = re.split(r"\n\s*\n", text)
        parts = [p.strip() for p in parts if p.strip()]
        for p in reversed(parts):
            self.store.add_note(p, source="import")
        return {"imported": len(parts)}

    def pad_mode(self, mode: str) -> dict:
        return {"mode": self.pad.set_mode(mode)}

    def open_data_folder(self) -> None:
        if sys.platform == "win32":
            os.startfile(str(DATA_DIR))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(DATA_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(DATA_DIR)])

    # ---------------------------------------------------------------- local AI
    def run_ai_worker(self) -> None:
        """Keeps AI status fresh and makes the morning brief once a day."""
        misses = 0
        while not self.stopping.is_set():
            try:
                st = self.ai.status() if self.cfg.ai_enabled else {"available": False, "reason": "Turned off"}
            except Exception as e:
                st = {"available": False, "reason": str(e)}
            # A busy GPU can make one check time out; only report "not ready" after two misses in a row.
            if st.get("available") or not self.cfg.ai_enabled:
                misses = 0
                self.ai_status = st
            else:
                misses += 1
                if misses >= 2 or not self.ai_status.get("available"):
                    self.ai_status = st
            try:
                self._maybe_morning_brief()
            except Exception:
                log.exception("morning brief failed")
            try:
                self._maybe_weekly_report()
            except Exception:
                log.exception("weekly report failed")
            try:
                self.fx_daily()
            except Exception:
                log.exception("daily rates failed")
            try:
                self._inbox_tick()
            except Exception:
                log.exception("phone inbox failed")
            try:
                self._calendar_tick()
            except Exception:
                log.exception("calendar sync failed")
            try:
                self.index_tick()
            except Exception:
                log.exception("search index failed")
            self.stopping.wait(20)

    def _ai_ready(self, background: bool = False) -> bool:
        if not self.cfg.ai_enabled or not self.ai_status.get("available"):
            return False
        if background:
            from . import winapi

            if winapi.foreground_is_fullscreen(self.pad.hwnd):
                return False  # a game or video owns the GPU right now
        return True

    def require_ai_enabled(self) -> None:
        if not self.cfg.ai_enabled:
            raise ApiError(409, "Local AI is turned off (Settings).")

    def start_ai_setup(self) -> dict:
        self.require_ai_enabled()
        return self.ai_setup.start()

    def _need_ai(self) -> None:
        self.require_ai_enabled()
        if not self.ai_status.get("available"):
            self.ai_status = self.ai.status()
        if not self.ai_status.get("available"):
            raise ApiError(503, "Local AI isn't ready: " + self.ai_status.get("reason", "unknown"))

    def ai_warm(self) -> None:
        if self._ai_ready(background=True) and time.time() - self._last_warm > 240 and not self.ai_status.get("loaded"):
            self._last_warm = time.time()
            threading.Thread(target=self.ai.warm_up, daemon=True, name="ai-warm").start()

    def capture_ai(self, text: str) -> dict | None:
        text = (text or "").strip()
        if not text or "\n" in text or text.startswith("?") or not self._ai_ready():
            return None
        low = text.lower()
        if low.startswith(("note:", "n:", "idea:", "todo:", "task:", "t:")):
            return None  # explicit prefixes: the rules already know
        if text in self._ai_cache:
            return self._ai_cache[text]
        now = datetime.now().astimezone()
        result = brain.ai_capture(self.ai, text, now)
        rules = guess(text, now=now)
        if rules.kind == "reminder" and rules.when and (result is None or result["kind"] != "reminder"
                                                         or result.get("when") != int(rules.when.timestamp())):
            # The rules saw a clear day/time: they read dates exactly, the model sometimes counts days wrong
            # ("tuesday" -> Wednesday). Keep the model's cleaner title, use the rule's time.
            ts = int(rules.when.timestamp())
            result = {"kind": "reminder", "title": (result or {}).get("title") or rules.title, "when": ts,
                      "repeat": rules.repeat, "repeat_label": rules.to_dict()["repeat_label"]}
        self._ai_cache[text] = result
        while len(self._ai_cache) > 64:
            self._ai_cache.popitem(last=False)
        return result

    # -- explain a day -------------------------------------------------------
    def _explained(self, day: str) -> dict | None:
        raw = self.store.get_kv(f"explain:{day}")
        return json.loads(raw) if raw else None

    def explain_get(self, day: str | None) -> dict | None:
        day = day or datetime.now().date().isoformat()
        cached = self._explained(day)
        if not cached:
            return None
        lines = brain.day_log_lines(self.activity_day(day))
        if (cached.get("result") or {}).get("commits") is not None:  # made with commits: new commits make it stale
            lines += [f"{c['repo']}{c['sha']}" for c in self.shipped(day)["commits"]]
        cached["stale"] = cached.get("fp") != brain.day_fingerprint(lines)
        return cached

    _shipped_cache: dict = {}

    def shipped(self, day: str, with_github: bool = False) -> dict:
        """Your commits (and, if turned on, GitHub PRs and issues) for a day, with the client each belongs to."""
        key = (day, with_github)
        hit = self._shipped_cache.get(key)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        start, end = activity.day_bounds(datetime.strptime(day, "%Y-%m-%d").date())
        cs = gitlog.commits(self.cfg.git_roots, start, end) if self.cfg.git_roots else []
        gh = []
        if with_github and self.cfg.github_enabled:
            gh = gitlog.github_day(day, self.cfg.github_token)
        won = [c for c in self.store.rows("clients") if c["stage"] == "won"]
        att = crm.Attribution(self.store, start, end, won)
        names = {c["id"]: c["company"] or c["name"] for c in won}

        def owner_of(text: str) -> str:
            return names.get(att.by_text("", text.lower())[1], "")

        out = {"commits": cs, "github": gh, "lines": gitlog.describe(cs, gh, owner_of),
               "groups": gitlog.grouped(cs, gh, owner_of)}
        self._shipped_cache[key] = (time.time(), out)
        return out

    def explain_run(self, day: str | None) -> dict:
        self._need_ai()
        day = day or datetime.now().date().isoformat()
        summary = self.activity_day(day)
        if not summary["blocks"]:
            raise ApiError(400, "Nothing recorded on this day yet.")
        self._ai_jobs.add("explain")
        try:
            label = datetime.strptime(day, "%Y-%m-%d").strftime("%A %d %B %Y")
            shipped = self.shipped(day, with_github=True)
            result = brain.explain_day(self.ai, summary, label, shipped["lines"])
            result["commits"] = len(shipped["commits"])
            result["github"] = len(shipped["github"])
            result["shipped"] = shipped["groups"]
        except AIError as e:
            raise ApiError(502, str(e))
        finally:
            self._ai_jobs.discard("explain")
        fp_lines = brain.day_log_lines(summary) + [f"{c['repo']}{c['sha']}" for c in shipped["commits"]]
        cached = {"fp": brain.day_fingerprint(fp_lines), "at": now_ts(), "result": result}
        self.store.set_kv(f"explain:{day}", json.dumps(cached))
        cached["stale"] = False
        return cached

    # -- morning brief ----------------------------------------------------------
    def _brief_today(self) -> dict | None:
        raw = self.store.get_kv("brief:" + datetime.now().date().isoformat())
        return json.loads(raw) if raw else None

    def brief_run(self) -> dict:
        self._need_ai()
        now = datetime.now().astimezone()
        yday = (now.date() - timedelta(days=1)).isoformat()
        y_summary = self.activity_day(yday)
        y_ai = (self._explained(yday) or {}).get("result")
        if not y_ai and y_summary["blocks"]:
            try:
                y_ai = self.explain_run(yday)["result"]
            except ApiError:
                y_ai = None
        self._ai_jobs.add("brief")
        try:
            b = brain.morning_brief(
                self.ai, now, self.store.list_tasks(), [a for a in self.store.open_alerts() if a["missed"]],
                y_summary, y_ai, [n for n in self.store.list_notes() if n["pinned"]],
            )
        except AIError as e:
            raise ApiError(502, str(e))
        finally:
            self._ai_jobs.discard("brief")
        b.update(at=now_ts(), dismissed=False)
        self.store.set_kv("brief:" + now.date().isoformat(), json.dumps(b))
        return b

    def brief_dismiss(self) -> None:
        b = self._brief_today()
        if b:
            b["dismissed"] = True
            self.store.set_kv("brief:" + datetime.now().date().isoformat(), json.dumps(b))

    def _maybe_morning_brief(self) -> None:
        now = datetime.now()
        if now.hour < 5 or self._brief_today() or not self._ai_ready(background=True):
            return
        cur = self.tracker.cur if self.tracker else None
        if not (cur and cur["key"][0] == "active" and time.time() - cur["last"] < 60):
            return  # wait until you're actually at the PC
        self.brief_run()
        toast("☀ Your morning brief is ready", "Open the pad to see today's plan.", on_click=self.pad.open)
        self.pad.push_js("window.margin && margin.refresh(true)")

    # -- weekly report ------------------------------------------------------------
    def _weekly_get(self, week: str) -> dict | None:
        raw = self.store.get_kv("weekly:" + week)
        return json.loads(raw) if raw else None

    def weekly_make(self, week: str | None = None, with_ai: bool = True) -> dict:
        """Make (or remake) the report for the week starting on Monday `week`; default: last week."""
        today = datetime.now().date()
        monday = (datetime.strptime(week, "%Y-%m-%d").date() if week
                  else insights.week_start(today) - timedelta(days=7))
        monday = insights.week_start(monday)
        if monday >= insights.week_start(today):
            raise ApiError(400, "That week isn't over yet")
        rep = insights.week_report(self.store, monday, target_rate=self._target_rate())
        rep.update(summary="", at=now_ts(), seen=False)
        if with_ai and self._ai_ready(background=True):
            self._ai_jobs.add("weekly")
            try:
                rep["summary"] = brain.weekly_summary(self.ai, insights.report_text(rep))
            except AIError as e:
                log.info("weekly summary skipped: %s", e)
            finally:
                self._ai_jobs.discard("weekly")
        self.store.set_kv("weekly:" + rep["week"], json.dumps(rep))
        return rep

    def weekly_list(self) -> list[dict]:
        rows = self.store.q("SELECT key, value FROM kv WHERE key LIKE 'weekly:%' ORDER BY key DESC")
        out = []
        for r in rows:
            try:
                rep = json.loads(r["value"])
            except ValueError:
                continue
            out.append({"week": rep["week"], "label": rep["label"], "seen": rep.get("seen", False)})
        return out

    def weekly_get(self, week: str) -> dict:
        rep = self._weekly_get(week)
        if not rep:
            raise ApiError(404, "No report for that week")
        rep["text"] = insights.report_text(rep)
        return rep

    def weekly_seen(self, week: str) -> None:
        rep = self._weekly_get(week)
        if rep:
            rep["seen"] = True
            self.store.set_kv("weekly:" + week, json.dumps(rep))

    def _weekly_latest_unseen(self) -> dict | None:
        last = (insights.week_start(datetime.now().date()) - timedelta(days=7)).isoformat()
        rep = self._weekly_get(last)
        if rep and not rep.get("seen"):
            return {"week": rep["week"], "label": rep["label"], "summary": rep.get("summary", ""),
                    "first": [s["items"][0] for s in rep["sections"][:2] if s["items"]], "totals": rep.get("totals")}
        return None

    def _maybe_weekly_report(self) -> None:
        """Once a week, as soon as you're at the PC from Monday 06:00 (or on the first start after that)."""
        now = datetime.now()
        last = (insights.week_start(now.date()) - timedelta(days=7)).isoformat()
        if now.weekday() == 0 and now.hour < 6 or self._weekly_get(last):
            return
        if self.cfg.ai_enabled and not self._ai_ready(background=True) and now.hour < 12 and now.weekday() == 0:
            return  # give the model the morning to come up, then make it with figures only
        cur = self.tracker.cur if self.tracker else None
        if not (cur and cur["key"][0] == "active" and time.time() - cur["last"] < 60):
            return  # wait until you're actually at the PC
        rep = self.weekly_make(last)
        if not rep["has_data"]:
            return
        toast("📊 Your weekly report is ready", rep["label"], on_click=self.pad.open)
        self.pad.push_js("window.margin && margin.refresh(true)")
        if self.cfg.phone_enabled and self.cfg.ntfy_topic:
            try:
                first = (rep["summary"] or " · ".join(s["items"][0] for s in rep["sections"][:2])).split(". ")[0]
                self._phone().publish("weekly-" + rep["week"], "Weekly report: " + rep["label"], first[:300],
                                      priority=3, tags=["bar_chart"])
            except Exception as e:
                log.info("weekly phone push skipped: %s", e)

    # -- ask ---------------------------------------------------------------------
    def ask(self, question: str) -> dict:
        question = (question or "").lstrip("?").strip()
        if not question:
            raise ApiError(400, "Ask something after the ?")
        self._need_ai()
        now = datetime.now().astimezone()
        days = []
        for i in range(7):
            d = (now.date() - timedelta(days=i)).isoformat()
            label = "TODAY" if i == 0 else "YESTERDAY" if i == 1 else datetime.strptime(d, "%Y-%m-%d").strftime("%A %d %b").upper()
            days.append((label, self.activity_day(d), (self._explained(d) or {}).get("result")))
        all_tasks = self.store.list_tasks(include_done_since=now_ts() - 14 * 86400)
        ctx = brain.build_ask_context(question, now, self.store.list_notes(), all_tasks, days)
        try:  # clients, money and hours, with every number worked out in code
            facts = insights.business_facts(self.store, datetime.now(), target_rate=self._target_rate(), home=self._home())
            biz = insights.business_context(question, facts)
            # the model reads ~8k tokens: keep the facts whole and trim the oldest activity instead
            ctx = biz + "\n\n" + ctx[:max(8000, 22000 - len(biz))]
        except Exception as e:  # never let a bad record break the question
            log.warning("business context skipped: %s", e)
        try:
            if self.search_index.ready():
                if self.search_index.count == 0:
                    self.search_index.update()
                related = self.search_index.search(question, k=10)
                if related:
                    ctx = "RELATED ITEMS (found by meaning):\n" + "\n".join(
                        f"- [{r['kind_label']}] {r['text'][:300]}" for r in related) + "\n\n" + ctx
        except Exception as e:
            log.info("semantic context skipped: %s", e)
        self._ai_jobs.add("ask")
        try:
            answer = brain.ask(self.ai, question, ctx)
        except AIError as e:
            raise ApiError(502, str(e))
        finally:
            self._ai_jobs.discard("ask")
        return {"question": question, "answer": answer, "ms": self.ai.last_ms}

    def ai_unload(self) -> None:
        try:
            self.ai.unload()
        except AIError as e:
            raise ApiError(502, str(e))

    def update_busy(self) -> bool:
        with self._voice_lock:
            if self._voice_rec is not None or self._meeting is not None:
                return True
        return (self.stopping.is_set() or bool(self._ai_jobs)
                or any(t.name == "meeting-notes" for t in threading.enumerate())
                or (DATA_DIR / backups.PENDING).exists())

    def quit(self) -> None:
        try:
            self.voice.quick.stop()  # don't leave the speech server holding GPU memory
        except Exception:  # noqa: BLE001
            pass
        log.info("quitting")
        self.stopping.set()
        self.wake.set()
        if self.tracker:
            self.tracker.close()
        self.pad.detach()
        os._exit(0)


def _fmt(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %d %b, %I:%M %p")


# ========================================================================== main
def main(argv: list[str] | None = None) -> None:
    """The core. Normally started by margin.exe (the Tauri shell), which owns the window."""
    ap = argparse.ArgumentParser(prog="margin")
    ap.add_argument("--server-only", action="store_true", help="dev: serve the pad to a browser, no tracking")
    ap.add_argument("--headless", action="store_true", help="(default) core for the Tauri shell")
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args(argv)

    setup_logging()
    cfg = load_config()
    if args.port is not None:
        cfg.port = args.port

    from . import winapi

    if not args.server_only and not winapi.acquire_single_instance():
        log.info("Margin is already running")
        return

    try:
        backups.apply_pending_restore(DATA_DIR)  # a restore chosen last time finishes now, before the DB opens
    except OSError as e:
        log.error("couldn't finish the restore: %s", e)
    store = Store(DATA_DIR / "margin.db")
    app = Margin(cfg, store, token=os.environ.get("MARGIN_TOKEN") or None, headless=True)
    server = Server(app, cfg.port, app.token)
    server.start()
    log.info("Margin %s on %s", __version__, server.url)

    threading.Thread(target=app.run_engine, daemon=True, name="engine").start()
    threading.Thread(target=app.run_ai_worker, daemon=True, name="ai").start()

    if args.server_only:
        print(server.url, flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return

    parent = int(os.environ.get("MARGIN_PARENT_PID", "0") or 0)
    app.start_tracker(own_pid=parent or None)
    while not app.stopping.is_set():
        if parent and not winapi.process_alive(parent):
            log.info("Tauri shell is gone; stopping")
            app.quit()
        app.stopping.wait(3)


if __name__ == "__main__":
    main()
