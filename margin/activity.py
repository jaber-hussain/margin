"""Activity Trail: records which app/window you use all day, locally.

What is recorded every 2 seconds: the app in front, its window title, and
whether you're active, away (no keyboard/mouse for a few minutes) or locked.
Nothing else: no keystrokes, no screenshots, no page contents.

Privacy:
  * password managers -> title hidden; private/incognito windows -> title hidden
  * "Pause" stops recording for a while; "Forget last 15 min" deletes it
  * all data stays in data/margin.db and is pruned after `keep_days`
"""

from __future__ import annotations

import logging
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from .db import Store

log = logging.getLogger("margin.activity")

SAMPLE_EVERY = 2.0
FLUSH_EVERY = 15.0
GAP_BREAK = 30          # no sample for this long (sleep, crash) -> close the stretch
IDLE_AFTER = 180        # seconds without input -> away

HIDE_TITLE_EXES = {
    "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "dashlane.exe",
    "lastpass.exe", "enpass.exe", "proton pass.exe", "protonpass.exe",
}
PRIVATE_MARKERS = ("inprivate", "incognito", "private browsing", "tor browser")
LOCK_EXES = {"lockapp.exe", "logonui.exe"}

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    # --------------------------------------------------------------- win32 bits
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    version = ctypes.WinDLL("version", use_last_error=True)


    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetTickCount.restype = wintypes.DWORD
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    version.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    version.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]


    def idle_seconds() -> float:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        return ((kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


    def _pid_of(hwnd) -> int:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value


    def _exe_path(pid: int) -> str:
        h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
            return ""
        finally:
            kernel32.CloseHandle(h)


    def _window_title(hwnd) -> str:
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value


    def _uwp_child_pid(hwnd, host_pid: int) -> int:
        """Store apps run inside ApplicationFrameHost; find the real app's process."""
        found = []

        def cb(child, _lp):
            pid = _pid_of(child)
            if pid and pid != host_pid:
                found.append(pid)
                return False
            return True

        user32.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
        return found[0] if found else host_pid


    _name_cache: dict[str, str] = {}


    def friendly_app_name(path: str) -> str:
        """'C:\\...\\Code.exe' -> 'Visual Studio Code' (from the exe's version info)."""
        if not path:
            return "Unknown"
        if path in _name_cache:
            return _name_cache[path]
        name = ""
        try:
            size = version.GetFileVersionInfoSizeW(path, None)
            if size:
                data = ctypes.create_string_buffer(size)
                if version.GetFileVersionInfoW(path, 0, size, data):
                    ptr, ln = ctypes.c_void_p(), wintypes.UINT()
                    langs = []
                    if version.VerQueryValueW(data, r"\VarFileInfo\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                        arr = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD * (ln.value // 2))).contents
                        langs = [f"{arr[i]:04x}{arr[i + 1]:04x}" for i in range(0, len(arr), 2)]
                    for lang in langs + ["040904b0", "040904e4"]:
                        for field in ("FileDescription", "ProductName"):
                            if version.VerQueryValueW(data, rf"\StringFileInfo\{lang}\{field}", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                                val = ctypes.wstring_at(ptr, ln.value).rstrip("\x00").strip()
                                if val:
                                    name = val
                                    break
                        if name:
                            break
        except Exception:
            name = ""
        stem = Path(path).stem
        if not name or len(name) > 40 or name.lower() in ("application", "launcher"):
            name = stem[:1].upper() + stem[1:]
        _name_cache[path] = name
        return name


    def sample_foreground(own_pid: int) -> dict:
        """What is in front right now: {'kind', 'exe', 'app', 'title'}."""
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"kind": "away", "exe": "", "app": "", "title": "Locked or no window"}
        pid = _pid_of(hwnd)
        path = _exe_path(pid)
        exe = Path(path).name.lower() if path else ""
        if exe == "applicationframehost.exe":
            pid = _uwp_child_pid(hwnd, pid)
            path = _exe_path(pid) or path
            exe = Path(path).name.lower() if path else exe
        if exe in LOCK_EXES:
            return {"kind": "away", "exe": "", "app": "", "title": "Locked"}
        title = _window_title(hwnd)
        if pid == own_pid:
            return {"kind": "active", "exe": "margin", "app": "Margin", "title": "Margin pad"}
        app = friendly_app_name(path)
        return {"kind": "active", "exe": exe, "app": app, "title": scrub_title(exe, title)}
else:
    _MAC_HIDE_TITLES = {
        "keepassxc", "1password", "bitwarden", "dashlane", "lastpass", "enpass", "proton pass", "keychain access",
    }
    _MAC_LOCK_APPS = {"loginwindow", "screensaverengine"}


    def idle_seconds() -> float:
        if sys.platform != "darwin":
            return 0.0
        try:
            import Quartz

            return float(
                Quartz.CGEventSourceSecondsSinceLastEventType(
                    Quartz.kCGEventSourceStateCombinedSessionState,
                    Quartz.kCGAnyInputEventType,
                )
            )
        except Exception:
            return 0.0


    def friendly_app_name(path: str) -> str:
        return Path(path).stem if path else "Unknown"


    def sample_foreground(own_pid: int) -> dict:
        """macOS foreground window via AppKit + Quartz (requires Screen Recording permission for titles)."""
        if sys.platform != "darwin":
            return {"kind": "away", "exe": "", "app": "", "title": "Unsupported OS"}
        try:
            import Quartz
            from AppKit import NSWorkspace

            front = NSWorkspace.sharedWorkspace().frontmostApplication()
            if not front:
                return {"kind": "away", "exe": "", "app": "", "title": "Locked or no window"}
            pid = int(front.processIdentifier())
            app = str(front.localizedName() or "Unknown")
            exe = app.lower()
            if exe in _MAC_LOCK_APPS:
                return {"kind": "away", "exe": "", "app": "", "title": "Locked"}
            if pid == own_pid:
                return {"kind": "active", "exe": "margin", "app": "Margin", "title": "Margin pad"}
            title = ""
            wins = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
                Quartz.kCGNullWindowID,
            ) or []
            for w in wins:
                if int(w.get("kCGWindowOwnerPID", -1)) == pid and int(w.get("kCGWindowLayer", 0)) == 0:
                    title = str(w.get("kCGWindowName") or "")
                    if title:
                        break
            if exe in _MAC_HIDE_TITLES:
                title = "(hidden)"
            else:
                title = scrub_title(exe, title or app)
            return {"kind": "active", "exe": exe, "app": app, "title": title}
        except Exception:
            return {"kind": "away", "exe": "", "app": "", "title": "Unavailable"}


def scrub_title(exe: str, title: str) -> str:
    low = title.lower()
    if exe in HIDE_TITLE_EXES:
        return "(hidden)"
    if any(m in low for m in PRIVATE_MARKERS):
        return "(private window)"
    return title[:300]


# ------------------------------------------------------------ title cleanup
_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)


def clean_title(title: str, app: str) -> str:
    """'main.py - margin - Visual Studio Code' -> 'main.py - margin'."""
    t = title.translate(_ZW).strip()
    t = re.sub(r"\s+and \d+ more pages?", "", t)
    words = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", app)} - {"microsoft", "windows", "the"}
    while True:
        m = re.search(r"\s+[-—–]\s+([^-—–]*)$", t)
        if not m:
            break
        last = m.group(1).strip().lower()
        if last in ("personal", "work", "profile 1", "default") or (words and any(w in last for w in words)):
            t = t[: m.start()].rstrip()
        else:
            break
    return t.strip() or app


# ----------------------------------------------------------------- tracker
class Tracker(threading.Thread):
    def __init__(
        self,
        store: Store,
        enabled: Callable[[], bool],
        own_pid: int,
        fullscreen: Callable[[], bool] = lambda: False,
        sampler: Callable[[], dict] | None = None,
        clock: Callable[[], float] = time.time,
        idle: Callable[[], float] = idle_seconds,
    ):
        super().__init__(daemon=True, name="activity")
        self.store = store
        self.enabled = enabled
        self.own_pid = own_pid
        self.fullscreen = fullscreen
        self.sampler = sampler or (lambda: sample_foreground(own_pid))
        self.clock = clock
        self.idle = idle
        self.stop_event = threading.Event()
        self.cur: dict | None = None  # {id, key, start, last}
        self._last_flush = 0.0
        self.lock = threading.Lock()

    def paused_until(self) -> int:
        return int(self.store.get_kv("activity_paused_until", "0") or 0)

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.step()
            except Exception:
                log.exception("activity sample failed")
            self.stop_event.wait(SAMPLE_EVERY)
        self.close()

    def step(self) -> None:
        now = self.clock()
        if not self.enabled() or self.paused_until() > now:
            self.close()
            return
        s = self.sampler()
        if s["kind"] == "active" and self.idle() > IDLE_AFTER and not self.fullscreen():
            s = {"kind": "away", "exe": "", "app": "", "title": "Away from keyboard"}
        self.record(s, now)

    def record(self, s: dict, now: float) -> None:
        key = (s["kind"], s["exe"], s["title"])
        with self.lock:
            cur = self.cur
            if cur and now - cur["last"] > GAP_BREAK:
                self._close_locked()  # PC slept or app was stopped
                cur = None
            if cur and cur["key"] == key:
                cur["last"] = now
                if now - self._last_flush >= FLUSH_EVERY:
                    self.store.extend_activity(cur["id"], int(cur["last"]))
                    self._last_flush = now
                return
            if cur:
                self._close_locked(end=now)
            aid = self.store.open_activity(int(now), s["kind"], s["exe"], s["app"], s["title"])
            self.cur = {"id": aid, "key": key, "start": now, "last": now}
            self._last_flush = now

    def _close_locked(self, end: float | None = None) -> None:
        """Close the open stretch. Each sample covers the interval until the next one."""
        if self.cur:
            if end is None:
                end = min(self.cur["last"] + SAMPLE_EVERY, self.clock())
            self.store.extend_activity(self.cur["id"], int(end))
            self.cur = None

    def close(self) -> None:
        with self.lock:
            self._close_locked()

    def forget(self, minutes: int) -> int:
        with self.lock:
            self._close_locked()
            return self.store.forget_activity_since(int(self.clock()) - minutes * 60)


# ----------------------------------------------------------- day summary
def day_bounds(day: date) -> tuple[int, int]:
    start = datetime.combine(day, datetime.min.time()).astimezone()
    end = start + timedelta(days=1)
    return int(start.timestamp()), int(end.timestamp())


MIN_BLOCK = 45     # shorter app switches fold into the surrounding block
OFF_GAP = 300      # no data for 5+ min = PC off / asleep


def summarize(rows: list[dict], start: int, end: int, now: int) -> dict:
    """Turn raw stretches into a readable day: totals, top apps, and timeline blocks."""
    segs = []
    for r in rows:
        s, e = max(r["start_ts"], start), min(r["end_ts"], end, now)
        if e < s:
            continue
        segs.append({**r, "s": s, "e": max(e, s)})

    active = sum(x["e"] - x["s"] for x in segs if x["kind"] == "active")
    away = sum(x["e"] - x["s"] for x in segs if x["kind"] == "away")
    apps: dict[str, int] = {}
    for x in segs:
        if x["kind"] == "active":
            apps[x["app"]] = apps.get(x["app"], 0) + (x["e"] - x["s"])
    top = sorted(apps.items(), key=lambda kv: -kv[1])

    # 1. merge neighbours of the same app; mark gaps as off
    blocks: list[dict] = []
    for x in segs:
        app = x["app"] if x["kind"] == "active" else ""
        if blocks and x["s"] - blocks[-1]["end"] > OFF_GAP:
            blocks.append({"kind": "off", "app": "", "start": blocks[-1]["end"], "end": x["s"], "titles": {}, "also": {}})
        b = blocks[-1] if blocks else None
        if b and b["kind"] == x["kind"] and b["app"] == app:
            b["end"] = max(b["end"], x["e"])
        else:
            b = {"kind": x["kind"], "app": app, "start": x["s"], "end": x["e"], "titles": {}, "also": {}, "exe": x.get("exe", "")}
            blocks.append(b)
        if x["kind"] == "active":
            t = clean_title(x["title"], x["app"])
            b["titles"][t] = b["titles"].get(t, 0) + (x["e"] - x["s"])
        elif x["title"] and x["title"] not in b["titles"]:
            b["titles"][x["title"]] = 0

    # 2. fold quick switches (< MIN_BLOCK) into the previous block, then re-merge
    folded: list[dict] = []
    for b in blocks:
        dur = b["end"] - b["start"]
        prev = folded[-1] if folded else None
        if prev and b["kind"] == "active" and dur < MIN_BLOCK and prev["kind"] == "active":
            prev["end"] = max(prev["end"], b["end"])
            prev["also"][b["app"]] = prev["also"].get(b["app"], 0) + dur
            continue
        if prev and prev["kind"] == b["kind"] and prev["app"] == b["app"] and b["kind"] != "off":
            prev["end"] = max(prev["end"], b["end"])
            for t, v in b["titles"].items():
                prev["titles"][t] = prev["titles"].get(t, 0) + v
            for a, v in b["also"].items():
                prev["also"][a] = prev["also"].get(a, 0) + v
            continue
        folded.append(b)

    out = []
    for b in folded:
        titles = [t for t, _ in sorted(b["titles"].items(), key=lambda kv: -kv[1])][:4]
        also = [a for a, _ in sorted(b["also"].items(), key=lambda kv: -kv[1]) if a and a != b["app"]][:3]
        out.append({
            "kind": b["kind"], "app": b["app"], "start": b["start"], "end": b["end"],
            "secs": b["end"] - b["start"], "titles": titles, "also": also, "exe": b.get("exe", ""),
        })

    first = next((x["s"] for x in segs if x["kind"] == "active"), None)
    last = next((x["e"] for x in reversed(segs) if x["kind"] == "active"), None)
    return {
        "active_secs": active,
        "away_secs": away,
        "first": first,
        "last": last,
        "apps": [{"app": a, "secs": s} for a, s in top[:8]],
        "app_count": len(top),
        "blocks": out,
    }
