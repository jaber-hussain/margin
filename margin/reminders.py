"""The reminder engine: fires due reminders and keeps phone pushes in sync.

Runs `tick()` every few seconds from a background thread.

  * A due reminder becomes an alert (pad banner + Windows toast).
  * A reminder that came due while the PC was off or asleep is marked "missed"
    and shown under "While you were away".
  * Repeating reminders roll forward to their next occurrence.
  * Every reminder due within the next ~3 days is scheduled on ntfy, so the
    iPhone rings even if the PC is off at that moment.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Callable

from .db import Store
from .phone import MAX_AHEAD, MIN_AHEAD, Phone, PhoneError
from .timeparse import next_occurrence

log = logging.getLogger("margin.reminders")

MISSED_AFTER = 120  # seconds late before a reminder counts as missed


def _fmt_time(ts: int) -> str:
    dt = datetime.fromtimestamp(ts).astimezone()
    return dt.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


class Engine:
    def __init__(
        self,
        store: Store,
        phone_factory: Callable[[], Phone | None],
        on_alert: Callable[[list[dict]], None] | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.phone_factory = phone_factory
        self.on_alert = on_alert
        self.clock = clock
        self._phone_dirty = threading.Event()
        self._phone_dirty.set()
        self._last_phone_sync = 0.0
        self.phone_status: dict = {"ok": None, "error": None, "at": None, "scheduled": 0}

    def mark_changed(self) -> None:
        """Call after any task/reminder edit so the phone schedule is re-synced soon."""
        self._phone_dirty.set()

    # ------------------------------------------------------------------ firing
    def fire_due(self) -> list[dict]:
        now = int(self.clock())
        fired: list[dict] = []
        for task in self.store.due_reminders(now):
            late = now - task["remind_at"]
            missed = late > MISSED_AFTER
            alert = self.store.add_alert(task, now, missed)
            alert["repeat"] = task["repeat"]
            fired.append(alert)
            if task["repeat"]:
                nxt = int(next_occurrence(
                    task["repeat"],
                    datetime.fromtimestamp(task["remind_at"]).astimezone(),
                    datetime.fromtimestamp(now).astimezone(),
                ).timestamp())
                self.store.x(
                    "UPDATE tasks SET remind_at=?, due_at=?, remind_state='pending', updated_at=? WHERE id=?",
                    (nxt, nxt, now, task["id"]),
                )
            else:
                self.store.x("UPDATE tasks SET remind_state='fired', updated_at=? WHERE id=?", (now, task["id"]))
            # The phone already got it if a push was scheduled for this exact time.
            # Otherwise (offline earlier, phone just enabled...) push it right now.
            if not missed and task["phone_for"] != task["remind_at"]:
                self._push_now(task)
            log.info("fired task %s (missed=%s)", task["id"], missed)
        if fired:
            self._phone_dirty.set()
            if self.on_alert:
                try:
                    self.on_alert(fired)
                except Exception:
                    log.exception("on_alert failed")
        return fired

    def _push_now(self, task: dict) -> None:
        phone = self.phone_factory()
        if not phone:
            return
        try:
            phone.publish(f"margin-t{task['id']}-{task['remind_at']}", "⏰ " + task["title"], _fmt_time(task["remind_at"]))
        except PhoneError as e:
            log.warning("immediate phone push failed: %s", e)

    # ----------------------------------------------------------- phone sync
    def sync_phone(self, force: bool = False) -> None:
        now = self.clock()
        if not force and not self._phone_dirty.is_set() and now - self._last_phone_sync < 600:
            return
        self._phone_dirty.clear()
        self._last_phone_sync = now
        phone = self.phone_factory()
        errors: list[str] = []
        now_i = int(now)

        # 1. Cancel pushes that are still in the future but no longer wanted.
        for t in self.store.tasks_with_phone_push():
            if not t["phone_for"] or t["phone_for"] <= now_i:
                continue  # already delivered
            still_wanted = (
                phone is not None
                and t["deleted_at"] is None
                and t["done_at"] is None
                and t["remind_state"] == "pending"
                and t["remind_at"] == t["phone_for"]
            )
            if still_wanted:
                continue
            try:
                cancel_client = phone if phone is not None else self._any_phone()
                if cancel_client:
                    cancel_client.cancel(t["phone_seq"])
                self.store.set_phone(t["id"], None, None)
            except PhoneError as e:
                errors.append(str(e))
        phone = self.phone_factory()

        # 2. Schedule pushes for reminders due in the next ~3 days.
        scheduled = 0
        if phone is not None:
            for t in self.store.upcoming_reminders(now_i + MAX_AHEAD):
                phone = self.phone_factory()
                if phone is None:
                    break
                if t["remind_at"] - now_i < MIN_AHEAD:
                    continue  # fire_due() handles this one
                if t["phone_for"] == t["remind_at"] and t["phone_seq"]:
                    scheduled += 1
                    continue
                seq = f"margin-t{t['id']}-{t['remind_at']}"
                try:
                    phone.publish(seq, "⏰ " + t["title"], _fmt_time(t["remind_at"]), at_ts=t["remind_at"])
                    if t["phone_seq"] and t["phone_seq"] != seq and (t["phone_for"] or 0) > now_i:
                        try:
                            phone.cancel(t["phone_seq"])
                        except PhoneError:
                            pass
                    self.store.set_phone(t["id"], seq, t["remind_at"])
                    scheduled += 1
                except PhoneError as e:
                    errors.append(str(e))
                    break
        if errors:
            self._phone_dirty.set()  # retry on the next tick
            log.warning("phone sync: %s", errors[0])
        self.phone_status = {
            "ok": not errors if phone is not None else None,
            "error": errors[0] if errors else None,
            "at": now_i,
            "scheduled": scheduled,
        }

    def _any_phone(self) -> Phone | None:
        """A phone client even when pushes are disabled, used only to cancel old ones."""
        getter = getattr(self.phone_factory, "raw", None)
        return getter() if getter else None

    def tick(self) -> None:
        self.fire_due()
        try:
            self.sync_phone()
        except Exception:
            log.exception("phone sync crashed")
