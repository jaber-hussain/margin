"""Small OS helpers for the core (the window itself lives in the Tauri shell)."""

from __future__ import annotations

import os
import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long

    # Windows' own full-screen surfaces (Alt+Tab, Task View, Start, Search, lock screen): not "fullscreen apps".
    SHELL_CLASSES = {
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame", "TaskSwitcherWnd", "TaskSwitcherOverlayWnd", "ForegroundStaging",
        "Windows.UI.Core.CoreWindow",
    }
    SHELL_EXES = {
        "explorer.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe",
        "searchapp.exe", "lockapp.exe", "textinputhost.exe", "shellhost.exe",
    }


    def _exe_of(hwnd) -> str:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value.rsplit("\\", 1)[-1].lower()
            return ""
        finally:
            kernel32.CloseHandle(h)

    MONITOR_DEFAULTTOPRIMARY = 1


    def monitor_rects(hwnd: int) -> tuple[RECT, RECT]:
        mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTOPRIMARY)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(mon, ctypes.byref(mi))
        return mi.rcMonitor, mi.rcWork


    def foreground_is_fullscreen(own_hwnd: int = 0) -> bool:
        """True when another app (game, video) covers the whole monitor."""
        fg = user32.GetForegroundWindow()
        if not fg or fg == own_hwnd:
            return False
        buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(fg, buf, 128)
        if buf.value in SHELL_CLASSES or _exe_of(fg) in SHELL_EXES:
            return False
        # Maximized + title bar = a big normal window (covers the screen when the taskbar auto-hides).
        WS_CAPTION = 0x00C00000
        if user32.IsZoomed(fg) and (user32.GetWindowLongW(fg, -16) & WS_CAPTION) == WS_CAPTION:
            return False
        r = RECT()
        user32.GetWindowRect(fg, ctypes.byref(r))
        mon, _ = monitor_rects(fg)
        return r.left <= mon.left and r.top <= mon.top and r.right >= mon.right and r.bottom >= mon.bottom


    def process_alive(pid: int) -> bool:
        SYNCHRONIZE = 0x00100000
        h = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not h:
            return False
        try:
            return kernel32.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT = still running
        finally:
            kernel32.CloseHandle(h)


    _mutex = None


    def acquire_single_instance(name: str = "Local\\MarginPadSingleton") -> bool:
        global _mutex
        _mutex = kernel32.CreateMutexW(None, False, name)
        return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
else:
    import fcntl
    import tempfile
    from pathlib import Path

    _lock_fh = None


    def foreground_is_fullscreen(own_hwnd: int = 0) -> bool:
        if sys.platform != "darwin":
            return False
        try:
            import Quartz
            from AppKit import NSWorkspace

            ws = NSWorkspace.sharedWorkspace()
            front = ws.frontmostApplication()
            if not front:
                return False
            pid = int(front.processIdentifier())
            if pid == os.getpid() or front.bundleIdentifier() in ("com.apple.finder", "com.apple.dock", "com.apple.loginwindow"):
                return False
            bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
            sw, sh = bounds.size.width, bounds.size.height
            wins = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
                Quartz.kCGNullWindowID,
            ) or []
            for w in wins:
                if int(w.get("kCGWindowOwnerPID", -1)) != pid or int(w.get("kCGWindowLayer", 0)) != 0:
                    continue
                b = w.get("kCGWindowBounds") or {}
                if b.get("Width", 0) >= sw and b.get("Height", 0) >= sh:
                    return True
        except Exception:
            return False
        return False


    def process_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False


    def acquire_single_instance(name: str = "Local\\MarginPadSingleton") -> bool:
        global _lock_fh
        safe = name.replace("\\", "_").replace("/", "_")
        lock_path = Path(tempfile.gettempdir()) / f"{safe}.lock"
        try:
            fh = open(lock_path, "a+")
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            _lock_fh = fh
            return True
        except BlockingIOError:
            return False
        except OSError:
            return True
