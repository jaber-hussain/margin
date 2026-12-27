import json
import threading
from http.client import HTTPConnection
from types import SimpleNamespace

import pytest

from margin import app, server
from scripts import update_release as release


def test_guarded_shutdown(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DATA_DIR", tmp_path)
    stopped = threading.Event()
    core = SimpleNamespace(_voice_lock=threading.Lock(), _meeting=None, _voice_rec=None,
                           _ai_jobs=set(), stopping=stopped, quit=stopped.set)
    core.update_busy = lambda: app.Margin.update_busy(core)
    api = server.Server(core, 0, "test")
    api.start()

    def shutdown(token="test"):
        conn = HTTPConnection("127.0.0.1", api.port, timeout=3)
        try:
            conn.request("POST", "/api/update/quit", headers={"X-Margin-Token": token, "Connection": "close"})
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    try:
        assert shutdown("wrong") == 403
        for field in ("_meeting", "_voice_rec"):
            setattr(core, field, object())
            assert shutdown() == 409
            setattr(core, field, None)
        core._ai_jobs.add("meeting")
        assert shutdown() == 409
        core._ai_jobs.clear()
        restore = tmp_path / app.backups.PENDING
        restore.write_bytes(b"pending")
        assert shutdown() == 409 and restore.read_bytes() == b"pending"
        restore.unlink()
        assert api._dispatch("PATCH", "/api/notes/1", lambda _: shutdown(), {}, ()) == 409
        assert not stopped.is_set()
        assert shutdown() == 200
        with pytest.raises(server.ApiError):
            api._dispatch("POST", "/api/voice/start", lambda _: None, {}, ())
        assert stopped.wait(2)
    finally:
        api.stop()
        api.httpd.server_close()


def test_release_requires_three_signed_packages(tmp_path):
    tag = "v" + release.VERSION
    for target, (_, _, template) in release.TARGETS.items():
        name = template.format(tag=tag)
        (tmp_path / name).write_bytes(b"package")
        with pytest.raises(FileNotFoundError):
            release.manifest(tmp_path, tag)
        assert not (tmp_path / "latest.json").exists()
        (tmp_path / (name + ".sig")).write_text(target)
    release.manifest(tmp_path, tag)
    data = json.loads((tmp_path / "latest.json").read_text())
    assert data["version"] == release.VERSION
    assert set(data["platforms"]) == {"windows-x86_64", "darwin-aarch64", "darwin-x86_64"}
    for key, value in data["platforms"].items():
        assert value["signature"] == key
        assert value["url"].endswith("/" + tag + "/" + release.TARGETS[key][2].format(tag=tag))


def test_release_config(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "SHELL", tmp_path)
    monkeypatch.delenv("MARGIN_UPDATER_PUBLIC_KEY", raising=False)
    with pytest.raises(ValueError):
        release.configure("v" + release.VERSION)
    monkeypatch.setenv("MARGIN_UPDATER_PUBLIC_KEY", "test-key")
    with pytest.raises(ValueError):
        release.configure("v999.0.0")
    release.configure("v" + release.VERSION)
    config = json.loads((tmp_path / "target/update.json").read_text())
    assert config["plugins"]["updater"]["pubkey"] == "test-key"
    assert config["bundle"]["createUpdaterArtifacts"] is True
    release.configure("v" + release.VERSION + "-mac")
    assert json.loads((tmp_path / "target/update.json").read_text()) == {}


@pytest.mark.parametrize("arch", ["windows", "arm64", "x86_64"])
def test_release_staging(tmp_path, monkeypatch, arch):
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "SHELL", tmp_path / "shell")
    env = tmp_path / "env"
    monkeypatch.setenv("GITHUB_ENV", str(env))
    tag = "v" + release.VERSION
    bundle = release.SHELL / "target/release/bundle"
    if arch == "windows":
        package = bundle / "nsis/Margin_1_x64-setup.exe"
        expected = f"Margin-Setup-{tag}.exe"
    else:
        package = bundle / "macos/Margin.app.tar.gz"
        expected = f"Margin-macOS-{arch}-{tag}.app.tar.gz"
        dmg = bundle / "dmg/Margin.dmg"
        dmg.parent.mkdir(parents=True)
        dmg.write_bytes(b"manual")
    package.parent.mkdir(parents=True)
    package.write_bytes(b"update")
    with pytest.raises(FileNotFoundError):
        release.stage(arch, tag)
    package.with_name(package.name + ".sig").write_bytes(b"sig")
    release.stage(arch, tag)
    dst = tmp_path / "installers" / expected
    assert env.read_text().strip() == f"MARGIN_UPDATE_FILE={dst}"
    assert dst.read_bytes() == b"update"
    assert dst.with_name(expected + ".sig").read_bytes() == b"sig"
    if arch != "windows":
        assert (dst.parent / f"Margin-macOS-{arch}-{tag}.dmg").read_bytes() == b"manual"
