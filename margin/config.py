r"""Paths and settings that live outside the database.

Where your data lives:
  * installed app (Margin-Setup.exe):  %APPDATA%\Margin   (the app itself lives in %LOCALAPPDATA%\Margin)
  * running from source:               <project>/data
  * MARGIN_DATA_DIR overrides both (the Tauri shell sets it)
"""

from __future__ import annotations

import json
import os
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = Path(__file__).resolve().parent / "ui"
FROZEN = getattr(sys, "frozen", False)  # packed into margin-core.exe

if sys.platform == "darwin":
    # Apps launched from Finder get a minimal PATH (/usr/bin:/bin:...); include Homebrew so brew, ollama, whisper-cli, git work.
    _parts = os.environ.get("PATH", "").split(os.pathsep)
    _extra = [p for p in ("/opt/homebrew/bin", "/usr/local/bin") if p not in _parts and Path(p).is_dir()]
    if _extra:
        os.environ["PATH"] = os.pathsep.join(_extra + [p for p in _parts if p])


def _default_data_dir() -> Path:
    if FROZEN:
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "Margin"
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Margin"
    return ROOT / "data"


DATA_DIR = Path(os.environ.get("MARGIN_DATA_DIR") or _default_data_dir())
CONFIG_FILE = DATA_DIR / "config.json"
_saving = threading.Lock()


@dataclass
class Config:
    port: int = 47821
    hotkey: str = "ctrl+alt+space"
    # Width of the pad in CSS pixels in each state.
    strip_width: int = 56
    open_width: int = 420
    side: str = "right"  # legacy; see placement
    placement: str = "top"  # "top" (island), "right" or "left" (docked strip)
    island_autohide: bool = False  # island tucks into a thin line until the mouse touches the top edge
    theme: str = "system"  # "system", "light" or "dark"
    glass: bool = False  # iOS-style see-through window (Settings); off by default: the design is solid
    glass_intensity: int = 55  # 0 = clear (see-through) .. 100 = tinted (nearly solid), like iOS
    backup_dir: str = ""  # empty = <data folder>/backups; set another drive for real safety
    backup_keep: int = 30
    offsite_dir: str = ""   # second, encrypted copy (another drive, or a Google Drive / OneDrive folder)
    offsite_keep: int = 14
    offsite_salt: str = ""
    offsite_key: str = ""   # protected by Windows (DPAPI); the passphrase is never stored
    # Phone push (ntfy). Topic is generated on first run.
    ntfy_server: str = "https://ntfy.sh"
    ntfy_topic: str = ""
    phone_enabled: bool = True
    phone_hide_text: bool = False
    inbox_enabled: bool = False  # let the phone send notes, tasks and reminders to Margin
    inbox_topic: str = ""         # a second, private ntfy topic just for that
    timezone: str = ""  # IANA name; empty = use local offset
    # Activity trail
    distractions: str = ""      # words for sites/apps that pull you off a focus block ("" = the usual ones)
    work_start: str = "09:00"   # your work day, for "free hours" in the day planner
    work_end: str = "18:00"
    tracking_enabled: bool = True
    activity_keep_days: int = 180
    # Local AI (Ollama on this PC)
    ai_enabled: bool = True
    ai_model: str = ""          # empty = best installed model
    ai_keep_alive: str = "10m"  # how long the model stays in VRAM after use
    ai_url: str = "http://127.0.0.1:11434"
    voice_language: str = "auto"   # auto (English or Urdu), en, ur
    voice_translate: bool = False  # old setting; True now means voice_urdu = "english"
    voice_urdu: str = "roman"      # how Urdu speech is written: roman (Roman Urdu), urdu (Urdu script), english
    calendar_urls: list = field(default_factory=list)  # secret iCal addresses (read-only)
    git_roots: list = field(default_factory=list)  # repos, or folders of repos, to read your commits from
    github_enabled: bool = False                    # also ask GitHub for your PRs and issues (opt-in)
    github_token: str = ""                          # empty = use the GitHub CLI's sign-in
    extra: dict = field(default_factory=dict)

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with _saving:  # two settings saved at the same moment would fight over the temporary file
            tmp = CONFIG_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
            tmp.replace(CONFIG_FILE)


def load_config() -> Config:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))  # tolerate a BOM from Notepad/PowerShell
            for k, v in raw.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        except (OSError, ValueError):
            pass
    if cfg.open_width == 380:  # the width before the redesign; there was never a setting for it
        cfg.open_width = 420
    if not cfg.ntfy_topic:
        import secrets

        cfg.ntfy_topic = "margin-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y").lower()
    cfg.save()
    return cfg
