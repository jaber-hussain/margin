"""Daily database backups (ideally to another drive), keeping the last N copies."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from .db import Store

log = logging.getLogger("margin.backup")


def backup_if_due(store: Store, backup_dir: str, keep: int = 30, force: bool = False) -> Path | None:
    today = date.today().isoformat()
    if not force and store.get_kv("last_backup_day") == today:
        return None
    target_dir = Path(backup_dir) if backup_dir else store.path.parent / "backups"
    try:
        dest = target_dir / f"margin-{today}.db"
        store.backup_to(dest)
    except OSError as e:
        # Backup drive missing (unplugged?): fall back to a folder next to the data.
        log.warning("backup to %s failed (%s); using local fallback", target_dir, e)
        target_dir = store.path.parent / "backups"
        dest = target_dir / f"margin-{today}.db"
        store.backup_to(dest)
    store.set_kv("last_backup_day", today)
    store.set_kv("last_backup_path", str(dest))
    old = sorted(target_dir.glob("margin-*.db"))[:-keep] if keep > 0 else []
    for f in old:
        try:
            f.unlink()
        except OSError:
            pass
    log.info("backup written: %s", dest)
    return dest
