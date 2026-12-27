"""Build-time wiring for Margin's stable signed Tauri updates."""
import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
VERSION = json.loads((SHELL / "tauri.conf.json").read_text(encoding="utf-8"))["version"]
TARGETS = {
    "windows-x86_64": ("windows", "nsis/*-setup.exe", "Margin-Setup-{tag}.exe"),
    "darwin-aarch64": ("arm64", "macos/*.app.tar.gz", "Margin-macOS-arm64-{tag}.app.tar.gz"),
    "darwin-x86_64": ("x86_64", "macos/*.app.tar.gz", "Margin-macOS-x86_64-{tag}.app.tar.gz"),
}


def stable(tag):
    return bool(re.fullmatch(r"v\d+\.\d+\.\d+", tag))


def configure(tag):
    config = {}
    if stable(tag):
        if tag != "v" + VERSION:
            raise ValueError("Release tag does not match Margin version")
        key = os.environ.get("MARGIN_UPDATER_PUBLIC_KEY", "").strip()
        if not key:
            raise ValueError("Missing MARGIN_UPDATER_PUBLIC_KEY")
        config = {"bundle": {"createUpdaterArtifacts": True}, "plugins": {"updater": {"pubkey": key}}}
    elif os.environ.get("GITHUB_REF_TYPE") == "tag" and "-mac" not in tag:
        raise ValueError("Expected a stable release tag")
    (SHELL / "target").mkdir(exist_ok=True)
    (SHELL / "target/update.json").write_text(json.dumps(config), encoding="utf-8")


def stage(arch, tag):
    bundle = SHELL / "target/release/bundle"
    out = ROOT / "installers"
    out.mkdir(exist_ok=True)
    if arch != "windows":
        dmg, = (bundle / "dmg").glob("*.dmg")
        shutil.copyfile(dmg, out / f"Margin-macOS-{arch}-{tag}.dmg")
    if not stable(tag) and arch != "windows":
        return
    _, pattern, template = next(item for item in TARGETS.values() if item[0] == arch)
    src, = bundle.glob(pattern)
    dst = out / template.format(tag=tag)
    shutil.copyfile(src, dst)
    if stable(tag):
        shutil.copyfile(str(src) + ".sig", str(dst) + ".sig")
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
            print(f"MARGIN_UPDATE_FILE={dst}", file=env)


def manifest(folder, tag):
    if not stable(tag) or tag != "v" + VERSION:
        raise ValueError("Expected the current stable tag")
    platforms = {}
    for platform, (_, _, template) in TARGETS.items():
        name = template.format(tag=tag)
        sig = (folder / (name + ".sig")).read_text(encoding="utf-8").strip()
        if not sig or not (folder / name).stat().st_size:
            raise ValueError(f"Incomplete update for {platform}")
        platforms[platform] = {
            "url": f"https://github.com/jaber-hussain/margin/releases/download/{tag}/{name}",
            "signature": sig,
        }
    (folder / "latest.json").write_text(json.dumps({"version": VERSION, "platforms": platforms}, indent=2),
                                        encoding="utf-8")


if __name__ == "__main__":
    ref = os.environ["GITHUB_REF_NAME"]
    if sys.argv[1] == "configure":
        configure(ref)
    elif sys.argv[1] == "stage":
        stage(sys.argv[2], ref)
    elif sys.argv[1] == "manifest":
        manifest(ROOT / "installers", ref)
    else:
        sys.exit("Expected configure, stage or manifest")
