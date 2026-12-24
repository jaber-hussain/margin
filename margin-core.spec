# PyInstaller recipe for the Python core -> dist/margin-core/margin-core(.exe) (folder build: fast start).
# Build:  .venv\Scripts\python.exe -m PyInstaller margin-core.spec --noconfirm
import sys
from PyInstaller.utils.hooks import collect_submodules

if sys.platform == "win32":
    hidden = collect_submodules("winrt") + collect_submodules("windows_toasts")
    exe_icon = "shell/icons/icon.ico"
elif sys.platform == "darwin":
    hidden = ["Quartz", "AppKit", "Foundation"]
    exe_icon = None
else:
    hidden = []
    exe_icon = None

a = Analysis(
    ["margin_core.py"],
    pathex=["."],
    datas=[("margin/ui", "margin/ui")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "PIL", "PyInstaller", "setuptools", "pip"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="margin-core",
    console=False,
    icon=exe_icon,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="margin-core")
