"""Paths and settings that live outside the database.

Everything is kept under the project folder (not AppData) so it is easy to
find, back up and inspect.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = Path(__file__).resolve().parent / "ui"
DATA_DIR = Path(os.environ.get("MARGIN_DATA_DIR", ROOT / "data"))
CONFIG_FILE = DATA_DIR / "config.json"


@dataclass
class Config:
    port: int = 47821
    hotkey: str = "ctrl+alt+space"
    # Width of the pad in CSS pixels in each state.
    strip_width: int = 56
    open_width: int = 380
    side: str = "right"  # "right" or "left"
    theme: str = "system"  # "system", "light" or "dark"
    glass: bool = True   # frosted-glass (acrylic) window; set false if it looks wrong on your PC
    backup_dir: str = r"E:\MarginBackups"
    backup_keep: int = 30
    # Phone push (ntfy). Topic is generated on first run.
    ntfy_server: str = "https://ntfy.sh"
    ntfy_topic: str = ""
    phone_enabled: bool = True
    phone_hide_text: bool = False
    timezone: str = ""  # IANA name; empty = use local offset
    # Activity trail
    tracking_enabled: bool = True
    activity_keep_days: int = 180
    # Local AI (Ollama on this PC)
    ai_enabled: bool = True
    ai_model: str = ""          # empty = best installed model
    ai_keep_alive: str = "10m"  # how long the model stays in VRAM after use
    ai_url: str = "http://127.0.0.1:11434"
    extra: dict = field(default_factory=dict)

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(CONFIG_FILE)


def load_config() -> Config:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            for k, v in raw.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        except (OSError, ValueError):
            pass
    if not cfg.ntfy_topic:
        import secrets

        cfg.ntfy_topic = "margin-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y").lower()
    cfg.save()
    return cfg
