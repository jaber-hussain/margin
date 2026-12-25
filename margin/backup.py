"""Backups: a daily copy of the database (ideally on another drive), an optional encrypted second copy
somewhere else (another drive, or a Google Drive / OneDrive folder), and restoring from either.

Encrypted copies are AES-256-GCM with a key made from your passphrase (scrypt). So that the daily copy can be
written without asking, the key is kept on this PC protected by Windows (DPAPI: only your Windows account can
unlock it). The passphrase itself is never stored; you need it to restore, on this PC or another one.

Restoring never overwrites anything while Margin runs: the chosen copy is checked and staged, and on the next
start Margin moves the current database aside (margin-before-restore-<time>.db) and opens the restored one.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

if sys.platform == "win32":
    import ctypes
    import ctypes.wintypes as wt

from .db import Store

log = logging.getLogger("margin.backup")

MAGIC = b"MARGENC1"
PENDING = "restore-pending.db"


class BackupError(Exception):
    pass


# ------------------------------------------------------------------ daily copy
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


# ------------------------------------------------------------------ encryption
def derive_key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)


def encrypt_bytes(data: bytes, key: bytes, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, data, MAGIC + salt)


def decrypt_bytes(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28 + 16:
        raise BackupError("That isn't an encrypted Margin backup")
    salt = blob[len(MAGIC):len(MAGIC) + 16]
    nonce = blob[len(MAGIC) + 16:len(MAGIC) + 28]
    try:
        return AESGCM(derive_key(passphrase, salt)).decrypt(nonce, blob[len(MAGIC) + 28:], MAGIC + salt)
    except InvalidTag:
        raise BackupError("Wrong passphrase, or the file is damaged") from None


if sys.platform == "win32":
    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


    def _dpapi(data: bytes, protect: bool) -> bytes:
        """Windows DPAPI: data only this Windows user can unprotect."""
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out = _Blob()
        fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # 0x1: no UI
            raise BackupError("Windows couldn't protect the backup key")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(out.pbData)


    def protect_key(key: bytes) -> str:
        return base64.b64encode(_dpapi(key, True)).decode()


    def unprotect_key(stored: str) -> bytes:
        return _dpapi(base64.b64decode(stored), False)
elif sys.platform == "darwin":
    _KC_SERVICE = "dev.margin.pad.backup"
    _KC_ACCOUNT = "offsite-key"


    def protect_key(key: bytes) -> str:
        encoded = base64.b64encode(key).decode()
        r = subprocess.run(
            ["security", "add-generic-password", "-U", "-s", _KC_SERVICE, "-a", _KC_ACCOUNT, "-w", encoded],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise BackupError("macOS Keychain couldn't store the backup key")
        return "keychain:" + _KC_SERVICE


    def unprotect_key(stored: str) -> bytes:
        if not stored.startswith("keychain:"):
            raise BackupError("Backup key must be unlocked from macOS Keychain")
        r = subprocess.run(
            ["security", "find-generic-password", "-s", _KC_SERVICE, "-a", _KC_ACCOUNT, "-w"],
            capture_output=True, text=True,
        )
        if r.returncode != 0 or not r.stdout.strip():
            raise BackupError("macOS Keychain couldn't read the backup key")
        return base64.b64decode(r.stdout.strip())
else:
    def protect_key(key: bytes) -> str:
        raise BackupError("Protected backup keys aren't supported on this OS")


    def unprotect_key(stored: str) -> bytes:
        raise BackupError("Protected backup keys aren't supported on this OS")


# ------------------------------------------------------------------ second copy
def setup_offsite(cfg, folder: str, passphrase: str) -> None:
    folder = folder.strip().strip('"')
    if len(passphrase) < 8:
        raise BackupError("Use a passphrase of at least 8 characters")
    p = Path(os.path.expanduser(os.path.expandvars(folder))) if sys.platform == "darwin" else Path(os.path.expandvars(folder))
    if not folder or not p.is_dir():
        raise BackupError("That folder doesn't exist")
    probe = p / ".margin-write-test"
    try:
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as e:
        raise BackupError(f"Can't write to that folder: {e}") from None
    salt = os.urandom(16)
    cfg.offsite_dir = str(p)
    cfg.offsite_salt = base64.b64encode(salt).decode()
    cfg.offsite_key = protect_key(derive_key(passphrase, salt))
    cfg.save()


def offsite_copy(store: Store, cfg, force: bool = False) -> Path | None:
    """Encrypt today's backup into the second place (once a day), keeping the last `offsite_keep` copies."""
    if not cfg.offsite_dir or not cfg.offsite_key:
        return None
    today = date.today().isoformat()
    if not force and store.get_kv("last_offsite_day") == today:
        return None
    try:
        key = unprotect_key(cfg.offsite_key)
        salt = base64.b64decode(cfg.offsite_salt)
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp) / "snap.db"
            store.backup_to(snap)
            blob = encrypt_bytes(snap.read_bytes(), key, salt)
        dest_dir = Path(cfg.offsite_dir)
        dest = dest_dir / f"margin-{today}.db.enc"
        part = dest.with_suffix(".enc.part")
        part.write_bytes(blob)
        os.replace(part, dest)  # a half-written file never looks like a backup
    except (OSError, BackupError, ValueError) as e:
        store.set_kv("last_offsite_error", f"{datetime.now():%d %b %H:%M}: {e}")
        log.warning("encrypted copy failed: %s", e)
        return None
    store.set_kv("last_offsite_day", today)
    store.set_kv("last_offsite_path", str(dest))
    store.set_kv("last_offsite_error", "")
    keep = int(getattr(cfg, "offsite_keep", 14) or 14)
    for f in sorted(dest_dir.glob("margin-*.db.enc"))[:-keep]:
        try:
            f.unlink()
        except OSError:
            pass
    log.info("encrypted copy written: %s", dest)
    return dest


# ------------------------------------------------------------------ restore
def list_backups(store: Store, cfg) -> list[dict]:
    """Every copy Margin can restore from, newest first."""
    seen, out = set(), []
    places = [(Path(cfg.backup_dir) if cfg.backup_dir else None, "daily copy"),
              (store.path.parent / "backups", "daily copy"),
              (store.path.parent / "backups" / "upgrades", "before upgrade"),
              (Path(cfg.offsite_dir) if cfg.offsite_dir else None, "encrypted copy")]
    for folder, kind in places:
        if not folder or not folder.is_dir():
            continue
        for f in list(folder.glob("margin-*.db")) + list(folder.glob("margin-*.db.enc")):
            k = str(f.resolve()).lower()
            if k in seen:
                continue
            seen.add(k)
            st = f.stat()
            out.append({"path": str(f), "name": f.name, "encrypted": f.suffix == ".enc", "kind": kind,
                        "size": st.st_size, "mtime": int(st.st_mtime)})
    return sorted(out, key=lambda b: -b["mtime"])


def _check_db(path: Path) -> dict:
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            ok = con.execute("PRAGMA integrity_check").fetchone()[0]
            version = con.execute("PRAGMA user_version").fetchone()[0]
            counts = {t: con.execute(f"SELECT COUNT(*) FROM {t} WHERE deleted_at IS NULL").fetchone()[0]
                      for t in ("notes", "tasks", "clients")}
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        raise BackupError(f"That copy isn't a readable Margin database ({e})") from None
    if ok != "ok" or version < 1:
        raise BackupError("That copy is damaged")
    return counts


def stage_restore(data_dir: Path, path: str, passphrase: str = "") -> dict:
    """Check a backup and stage it; it replaces the database on the next start."""
    src = Path(path)
    if not src.is_file():
        raise BackupError("That backup file is gone")
    pending = data_dir / PENDING
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "restore.db"
        if src.suffix == ".enc":
            if not passphrase:
                raise BackupError("Enter the passphrase for the encrypted copy")
            plain.write_bytes(decrypt_bytes(src.read_bytes(), passphrase))
        else:
            shutil.copyfile(src, plain)
        counts = _check_db(plain)
        shutil.copyfile(plain, pending)
    return {"staged": str(pending), "counts": counts}


def apply_pending_restore(data_dir: Path) -> Path | None:
    """At start-up, before the database opens: swap in a staged restore, keeping the current data aside."""
    pending = data_dir / PENDING
    if not pending.exists():
        return None
    live = data_dir / "margin.db"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    aside = data_dir / f"margin-before-restore-{stamp}.db"
    if live.exists():
        os.replace(live, aside)
        for ext in ("-wal", "-shm"):
            side = data_dir / f"margin.db{ext}"
            if side.exists():
                os.replace(side, data_dir / f"{aside.name}{ext}")
    os.replace(pending, live)
    log.warning("restored a backup; previous data kept as %s", aside)
    return aside
