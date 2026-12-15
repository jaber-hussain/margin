"""Windows desktop notifications (toasts).

scripts/install.ps1 registers the app id "Margin.Pad" so toasts are labelled
"Margin" with its icon. Without that registration we fall back to the default
toaster (labelled with the Python app name).
"""

from __future__ import annotations

import logging
import winreg
from typing import Callable

log = logging.getLogger("margin.notify")

AUMID = "Margin.Pad"


def _aumid_registered() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{AUMID}"):
            return True
    except OSError:
        return False


_toaster = None
try:
    from windows_toasts import InteractableWindowsToaster, Toast, WindowsToaster

    if _aumid_registered():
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
