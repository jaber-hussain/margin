"""One-click local AI setup for new installs: Ollama + a model that fits the GPU.

Runs only when you press "Set up local AI". Steps:
  1. install Ollama with winget if it's missing (per-user, from Microsoft's package source)
  2. start the Ollama server
  3. download a chat model sized for your GPU, and the small search model
Progress is reported through status() for the pad to show.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from .search import EMBED_MODEL
from .toolkit import gpu_stats

log = logging.getLogger("margin.ai_setup")

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
if sys.platform == "darwin":
    OLLAMA_EXE = Path("/Applications/Ollama.app/Contents/Resources/ollama")
else:
    OLLAMA_EXE = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"


def pick_models(vram_mb: float | None) -> list[str]:
    """Best chat model first; later ones are fallbacks if a download fails."""
    if vram_mb and vram_mb >= 10_000:
        return ["gemma4:12b", "qwen3:8b"]
    if vram_mb and vram_mb >= 6_000:
        return ["qwen3:4b", "qwen3.5:4b", "llama3.2:3b"]
    return ["qwen3:1.7b", "llama3.2:1b"]


class Setup:
    def __init__(self, base_url: str = "http://127.0.0.1:11434"):
        self.base = base_url.rstrip("/")
        self.lock = threading.Lock()
        self.state = {"running": False, "step": "", "progress": None, "error": None, "done": False, "model": None}

    def status(self) -> dict:
        return dict(self.state)

    def _set(self, **kw) -> None:
        self.state.update(kw)

    def _up(self) -> bool:
        try:
            with urllib.request.urlopen(self.base + "/api/version", timeout=2):
                return True
        except OSError:
            return False

    def start(self) -> dict:
        with self.lock:
            if self.state["running"]:
                return self.status()
            self.state = {"running": True, "step": "Checking your PC", "progress": None, "error": None, "done": False, "model": None}
        threading.Thread(target=self._run, daemon=True, name="ai-setup").start()
        return self.status()

    def _run(self) -> None:
        try:
            if not self._up():
                exe = OLLAMA_EXE if OLLAMA_EXE.exists() else shutil.which("ollama")
                if not exe:
                    self._install_ollama()
                    exe = OLLAMA_EXE if OLLAMA_EXE.exists() else shutil.which("ollama")
                if not exe:
                    raise RuntimeError("Ollama didn't install. Get it from https://ollama.com/download, then try again.")
                self._set(step="Starting Ollama")
                subprocess.Popen([str(exe), "serve"], creationflags=NO_WINDOW,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(40):
                    if self._up():
                        break
                    time.sleep(0.5)
                if not self._up():
                    raise RuntimeError("Ollama is installed but didn't start. Restart your PC and try again.")

            gpu = gpu_stats()
            vram = gpu.get("mem_total") if gpu.get("available") else None
            models = pick_models(vram)
            chosen = None
            for m in models:
                try:
                    self._pull(m)
                    chosen = m
                    break
                except RuntimeError as e:
                    log.warning("pull %s failed: %s", m, e)
            if not chosen:
                raise RuntimeError("Couldn't download a model. Check your internet connection and try again.")
            self._pull(EMBED_MODEL)
            self._set(running=False, done=True, step="Local AI is ready", progress=None, model=chosen)
        except Exception as e:
            log.exception("AI setup failed")
            self._set(running=False, error=str(e), progress=None)

    def _install_ollama(self) -> None:
        if sys.platform == "darwin":
            if not shutil.which("brew"):
                raise RuntimeError("Install Ollama from https://ollama.com/download (or install Homebrew), then try again.")
            self._set(step="Installing Ollama with Homebrew (a few minutes)")
            r = subprocess.run(
                ["brew", "install", "--cask", "ollama"],
                capture_output=True, text=True, timeout=3600,
            )
            if r.returncode != 0 and not OLLAMA_EXE.exists() and not shutil.which("ollama"):
                raise RuntimeError("Installing Ollama failed: " + (r.stdout or r.stderr).strip()[-300:])
            return
        if not shutil.which("winget"):
            raise RuntimeError("winget is missing. Install Ollama from https://ollama.com/download, then try again.")
        self._set(step="Installing Ollama (about 2 GB, a few minutes)")
        r = subprocess.run(
            ["winget", "install", "-e", "--id", "Ollama.Ollama", "--silent", "--disable-interactivity",
             "--accept-package-agreements", "--accept-source-agreements"],
            creationflags=NO_WINDOW, capture_output=True, text=True, timeout=3600,
        )
        if r.returncode != 0 and not OLLAMA_EXE.exists():
            raise RuntimeError("Installing Ollama failed: " + (r.stdout or r.stderr).strip()[-300:])

    def _pull(self, model: str) -> None:
        self._set(step=f"Downloading {model}", progress=0.0)
        req = urllib.request.Request(self.base + "/api/pull", data=json.dumps({"model": model, "stream": True}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=7200) as resp:
                for line in resp:
                    if not line.strip():
                        continue
                    ev = json.loads(line)
                    if ev.get("error"):
                        raise RuntimeError(ev["error"])
                    if ev.get("total"):
                        self._set(progress=round(ev.get("completed", 0) / ev["total"], 3))
                    if ev.get("status") == "success":
                        return
        except OSError as e:
            raise RuntimeError(str(e)) from e
        raise RuntimeError("download ended early")
