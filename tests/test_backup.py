import sqlite3
from types import SimpleNamespace

import pytest

from margin import backup
from margin.db import Store


def cfg(tmp_path, **kw):
    base = dict(backup_dir="", offsite_dir="", offsite_key="", offsite_salt="", offsite_keep=14)
    base.update(kw)
    ns = SimpleNamespace(**base)
    ns.save = lambda: None
    return ns


def test_encrypt_round_trip_and_wrong_passphrase():
    salt = b"s" * 16
    blob = backup.encrypt_bytes(b"hello margin", backup.derive_key("correct horse", salt), salt)
    assert blob.startswith(backup.MAGIC) and b"hello" not in blob
    assert backup.decrypt_bytes(blob, "correct horse") == b"hello margin"
    with pytest.raises(backup.BackupError):
        backup.decrypt_bytes(blob, "wrong passphrase")
    with pytest.raises(backup.BackupError):
        backup.decrypt_bytes(b"not a backup at all", "x")


def test_windows_protects_the_key():
    key = b"k" * 32
    stored = backup.protect_key(key)
    assert key not in stored.encode() and backup.unprotect_key(stored) == key


def test_offsite_copy_restore_and_swap(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    store = Store(data / "margin.db")
    store.add_task("Before the backup")
    c = cfg(tmp_path)
    off = tmp_path / "drive"
    off.mkdir()
    with pytest.raises(backup.BackupError):
        backup.setup_offsite(c, str(off), "short")
    backup.setup_offsite(c, str(off), "a long passphrase")
    dest = backup.offsite_copy(store, c, force=True)
    assert dest.name.endswith(".db.enc") and b"Before the backup" not in dest.read_bytes()
    assert [b["encrypted"] for b in backup.list_backups(store, c)] == [True]

    store.add_task("After the backup")
    with pytest.raises(backup.BackupError):
        backup.stage_restore(data, str(dest), "wrong passphrase")
    r = backup.stage_restore(data, str(dest), "a long passphrase")
    assert r["counts"]["tasks"] == 1 and (data / backup.PENDING).exists()
    store.close()

    aside = backup.apply_pending_restore(data)
    assert aside.exists() and not (data / backup.PENDING).exists()
    con = sqlite3.connect(data / "margin.db")
    assert [t for (t,) in con.execute("SELECT title FROM tasks")] == ["Before the backup"]
    con.close()
    assert backup.apply_pending_restore(data) is None  # nothing staged any more


def test_restore_refuses_a_file_that_is_not_margin(tmp_path):
    bad = tmp_path / "margin-2026-01-01.db"
    bad.write_bytes(b"garbage" * 100)
    with pytest.raises(backup.BackupError):
        backup.stage_restore(tmp_path, str(bad))
