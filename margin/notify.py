"""Windows desktop notifications (toasts).

Margin registers the app id "Margin.Pad" for the current user (one registry key,
no admin rights) so toasts are labelled "Margin" with the Margin icon. If that
ever fails we fall back to the default toaster.
"""

from __future__ import annotations

import logging
import shutil
import winreg
from typing import Callable

from .config import DATA_DIR, UI_DIR

log = logging.getLogger("margin.notify")

AUMID = "Margin.Pad"
_KEY = rf"Software\Classes\AppUserModelId\{AUMID}"


def ensure_registered() -> bool:
    """Create/refresh HKCU\\Software\\Classes\\AppUserModelId\\Margin.Pad."""
    try:
        icon = DATA_DIR / "margin-icon.png"
        src = UI_DIR / "icon.png"
        if src.exists() and (not icon.exists() or icon.stat().st_size != src.stat().st_size):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, icon)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _KEY) as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Margin")
            if icon.exists():
                winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(icon))
        return True
    except OSError as e:
        log.warning("could not register notification identity: %s", e)
        return False


_toaster = None
try:
    from windows_toasts import InteractableWindowsToaster, Toast, WindowsToaster

    if ensure_registered():
        _toaster = InteractableWindowsToaster("Margin", notifierAUMID=AUMID)
    else:
        _toaster = WindowsToaster("Margin")
except Exception as e:  # pragma: no cover - only on systems without WinRT
    log.warning("toasts unavailable: %s", e)


def toast(title: str, body: str = "", on_click: Callable[[], None] | None = None) -> None:
    if _toaster is None:
        return
    try:
        t = Toast([title] + ([body] if body else []))
        if on_click:
            t.on_activated = lambda _args: on_click()
        _toaster.show_toast(t)
    except Exception:
        log.exception("toast failed")
