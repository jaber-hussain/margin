"""iPhone push notifications through ntfy (https://ntfy.sh).

Why ntfy: free, open source, has an iOS app, and the server can hold a message
and deliver it later. Margin schedules each reminder on the server up to ~3 days
ahead, so your phone still rings when the PC is switched off or asleep.
Editing a reminder re-publishes it under the same sequence id (which replaces
the scheduled one); finishing or deleting it cancels the scheduled push.

The topic name works like a password: anyone who knows it can read the pushes.
Margin generates a long random one. Set phone_hide_text to send only
"Margin reminder" instead of the reminder text.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("margin.phone")

MAX_AHEAD = 70 * 3600  # ntfy.sh holds scheduled messages for at most 3 days
MIN_AHEAD = 15         # ntfy needs at least ~10 s of delay to schedule


class PhoneError(RuntimeError):
    pass


class Phone:
    def __init__(self, server: str, topic: str, hide_text: bool = False, timeout: float = 10.0):
        self.server = server.rstrip("/")
        self.topic = topic
        self.hide_text = hide_text
        self.timeout = timeout

    def _request(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None) -> bytes:
        last: Exception | None = None
        for attempt in range(4):
            req = urllib.request.Request(url, data=body, method=method,
                                         headers={"User-Agent": "margin-pad", **(headers or {})})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    last = e
                else:
                    raise PhoneError(f"{method} {url} -> HTTP {e.code}: {e.read()[:200]!r}") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last = e  # connection resets happen now and then; retry
            time.sleep(1.5 * (attempt + 1))
        raise PhoneError(f"{method} {url} -> {last}") from last

    def publish(self, seq: str, title: str, message: str, at_ts: int | None = None, priority: int = 4,
                tags: list[str] | None = None) -> dict:
        if self.hide_text:
            title, message = "Margin", "Reminder"
        payload = {
            "topic": self.topic,
            "title": title[:250],
            "message": message[:3000] or title[:250],
            "priority": priority,
            "tags": tags or ["alarm_clock"],
            "sequence_id": seq,
        }
        if at_ts is not None and at_ts - time.time() >= MIN_AHEAD:
            payload["delay"] = str(int(at_ts))
        raw = self._request("POST", self.server, json.dumps(payload).encode("utf-8"),
                            {"Content-Type": "application/json"})
        try:
            return json.loads(raw)
        except ValueError:
            return {}

    def cancel(self, seq: str) -> None:
        """Cancel a scheduled push (or remove a delivered one from the phone)."""
        self._request("DELETE", f"{self.server}/{self.topic}/{seq}")

    def test(self) -> dict:
        return self.publish(f"margin-test-{int(time.time())}", "Margin is connected",
                           "Reminders from your PC will show up here.", priority=3, tags=["white_check_mark"])

    def poll(self, topic: str, since: str) -> list[dict]:
        """Messages sent to `topic` after `since` (a message id, or a unix time), oldest first.
        ntfy.sh keeps messages for about 12 hours, so ones sent while the PC was off still arrive."""
        url = f"{self.server}/{urllib.parse.quote(topic)}/json?poll=1&since={urllib.parse.quote(since)}"
        raw = self._request("GET", url).decode("utf-8", "replace")
        out = []
        for line in raw.splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("event") == "message" and (m.get("message") or m.get("title")):
                out.append({"id": m["id"], "time": int(m.get("time") or 0), "title": m.get("title", ""),
                            "message": m.get("message", "")})
        return sorted(out, key=lambda m: m["time"])

    @property
    def subscribe_url(self) -> str:
        return f"{self.server}/{self.topic}"
