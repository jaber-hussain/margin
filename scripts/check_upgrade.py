"""Windows post-build smoke test. Run python scripts/check_upgrade.py after building the shell."""

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def check(shell: Path, root: Path):
    profile = root / "profile"
    install = root / "install"
    install.mkdir()
    env = dict(os.environ, MARGIN_DATA_DIR=str(profile))

    def prepare():
        return subprocess.run(
            [shell, "--prepare-upgrade", install], env=env, cwd=root, timeout=15
        ).returncode

    assert prepare() == 0 and not profile.exists()
    profile.mkdir()
    # A crashed SQLite writer leaves a committed row in the WAL.
    subprocess.run(
        [sys.executable, "-c", """
import os, sqlite3
db = sqlite3.connect("margin.db")
db.execute("PRAGMA journal_mode=WAL")
db.execute("CREATE TABLE notes(body TEXT)")
db.execute("INSERT INTO notes VALUES ('saved')")
db.commit()
os._exit(0)
"""],
        cwd=profile, check=True,
    )
    assert (profile / "margin.db-wal").stat().st_size > 0
    (profile / "config.json").write_bytes(b'{"tracking_enabled":false,"theme":"dark"}')
    (profile / "autostart_decided").write_bytes(b"off")
    (profile / "meetings").mkdir()
    (profile / "meetings" / "sample.wav").write_bytes(b"recording")
    original = {p.relative_to(profile): p.read_bytes() for p in profile.rglob("*") if p.is_file()}

    backups = profile / "backups"
    backups.write_bytes(b"blocked")
    assert prepare() != 0
    backups.unlink()
    with (profile / "margin.db").open("rb+"):
        assert prepare() != 0
    assert prepare() == 0
    snapshot, = (backups / "upgrades").glob("profile-*")
    for name, content in original.items():
        assert (profile / name).read_bytes() == content
        assert (snapshot / name).read_bytes() == content
    db = sqlite3.connect(snapshot / "margin.db")
    try:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT body FROM notes").fetchone() == ("saved",)
    finally:
        db.close()


if __name__ == "__main__":
    exe = Path(__file__).resolve().parents[1] / "shell/target/release/margin.exe"
    source = exe.parents[2] / "src/upgrade.rs"
    if sys.platform != "win32" or not exe.exists() or exe.stat().st_mtime < source.stat().st_mtime:
        sys.exit("Build the Windows shell with upgrade support first.")
    with tempfile.TemporaryDirectory() as directory:
        check(exe, Path(directory))
    print("Upgrade backup checks passed.")
