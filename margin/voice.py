"""Speech to text on this PC with whisper.cpp (GPU build for NVIDIA cards, or a small CPU build).

Set up once from Settings: Margin downloads the whisper.cpp program from its official GitHub release and the
large-v3-turbo model (multilingual: English, Urdu and more) from the official whisper.cpp model repo, into
<data>/voice. Nothing is sent anywhere when you speak: the audio is written to a temp file, transcribed by
the local program, and deleted.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path

log = logging.getLogger("margin.voice")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

RELEASE = "b5907"
BUILDS = {
    "gpu": (f"https://github.com/ggml-org/whisper.cpp/releases/download/{RELEASE}/whisper-bin-win-cuda-12.4.0-x64.zip", 701),
    "cpu": (f"https://github.com/ggml-org/whisper.cpp/releases/download/{RELEASE}/whisper-bin-x64.zip", 8),
}
_HF = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
# "best": the full large-v3 (much better with accents and short phrases; fine on an NVIDIA GPU).
# "fast": large-v3-turbo (a cut-down decoder; quicker on a CPU, but it mishears more).
MODELS = {
    "best": ("ggml-large-v3-q5_0.bin", _HF + "ggml-large-v3-q5_0.bin", 1031, "large-v3 (most accurate)"),
    "fast": ("ggml-large-v3-turbo-q5_0.bin", _HF + "ggml-large-v3-turbo-q5_0.bin", 547, "large-v3-turbo (fast)"),
}
LANGUAGES = {"auto": "Detect (English or Urdu)", "en": "English", "ur": "Urdu"}


class VoiceError(Exception):
    pass


class Voice:
    def __init__(self, data_dir: Path):
        self.dir = data_dir / "voice"
        self.progress: dict = {"state": "idle"}
        self._lock = threading.Lock()
        self.quick = QuickServer(self)
        self.last_language = ""

    # -------------------------------------------------------------- state
    def exe(self) -> Path | None:
        names = ("whisper-cli.exe", "main.exe") if sys.platform == "win32" else ("whisper-cli", "main")
        for name in names:
            hits = list((self.dir / "bin").rglob(name)) if (self.dir / "bin").is_dir() else []
            if hits:
                return hits[0]
        if sys.platform == "darwin":
            for name in names:
                found = shutil.which(name)
                if found:
                    return Path(found)
        return None

    def model(self) -> Path | None:
        """The most accurate model that's here (a half-downloaded file never counts: it ends in .part)."""
        for key in ("best", "fast"):
            p = self.dir / MODELS[key][0]
            if p.is_file() and p.stat().st_size > 100 * 1024 * 1024:
                return p
        return None

    def model_key(self) -> str:
        m = self.model()
        return next((k for k, v in MODELS.items() if m and m.name == v[0]), "")

    def status(self) -> dict:
        kind = (self.dir / "build.txt").read_text().strip() if (self.dir / "build.txt").is_file() else ""
        key = self.model_key()
        return {"ready": bool(self.exe() and self.model()), "build": kind, "model": key,
                "model_label": MODELS[key][3] if key else "", **self.progress}

    # -------------------------------------------------------------- setup
    def _download(self, url: str, dest: Path, label: str, size_mb: int) -> None:
        part = dest.with_suffix(dest.suffix + ".part")
        req = urllib.request.Request(url, headers={"User-Agent": "margin-desk"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or size_mb * 1024 * 1024)
            got = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                self.progress = {"state": "downloading", "label": label, "done_mb": got >> 20, "total_mb": total >> 20}
        os.replace(part, dest)

    def quick_text(self, wav: Path, language: str = "auto", translate: bool = False, prompt: str = "") -> str:
        """A short clip to text through the warm server; falls back to the one-off program.
        The language Whisper detected is left in `last_language`."""
        try:
            text = self.quick.transcribe(wav, language, translate, prompt)
            self.last_language = getattr(self.quick, "language", language)
            return text
        except VoiceError as e:
            log.info("quick transcription fell back: %s", e)
            return join(self.transcribe(wav, language, translate, timeout=120, prompt=prompt))

    def setup(self, build: str = "gpu") -> None:
        """Download the program and the model (run in a thread; watch `progress`)."""
        if build not in BUILDS:
            raise VoiceError("Pick gpu or cpu")
        if not self._lock.acquire(blocking=False):
            raise VoiceError("Setup is already running")
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin":
                if not self.exe():
                    if not shutil.which("brew"):
                        raise VoiceError("Install whisper-cpp via Homebrew (`brew install whisper-cpp`), then try again")
                    self.progress = {"state": "unpacking", "label": "whisper-cpp (Homebrew)"}
                    r = subprocess.run(["brew", "install", "whisper-cpp"], capture_output=True, text=True, timeout=1800)
                    if r.returncode != 0 and not self.exe():
                        raise VoiceError("Installing whisper-cpp failed: " + (r.stderr or r.stdout)[-300:].strip())
                (self.dir / "build.txt").write_text("metal")
                want = "best" if build == "gpu" else "fast"
                if self.model_key() != want and not (want == "fast" and self.model()):
                    name, url, mb, _ = MODELS[want]
                    self._download(url, self.dir / name, "speech model", mb)
                    self.quick.stop()
                if not self.exe():
                    raise VoiceError("whisper-cli wasn't found after installing whisper-cpp")
                self.progress = {"state": "done"}
                return
            url, mb = BUILDS[build]
            z = self.dir / "whisper.zip"
            self._download(url, z, f"speech program ({build.upper()})", mb)
            self.progress = {"state": "unpacking", "label": "speech program"}
            self.quick.stop()  # its files are about to be replaced
            shutil.rmtree(self.dir / "bin", ignore_errors=True)
            with zipfile.ZipFile(z) as zf:
                zf.extractall(self.dir / "bin")
            z.unlink()
            (self.dir / "build.txt").write_text(build)
            want = "best" if build == "gpu" else "fast"
            if self.model_key() != want and not (want == "fast" and self.model()):
                name, url, mb, _ = MODELS[want]
                self._download(url, self.dir / name, "speech model", mb)
                self.quick.stop()  # pick up the new model
            if not self.exe():
                raise VoiceError("The download didn't contain whisper-cli.exe")
            self.progress = {"state": "done"}
        except (OSError, zipfile.BadZipFile, VoiceError) as e:
            self.progress = {"state": "error", "error": str(e)}
            log.warning("voice setup failed: %s", e)
            raise VoiceError(str(e)) from e
        finally:
            self._lock.release()

    def upgrade(self) -> None:
        """Get the most accurate model (run in a thread; watch `progress`)."""
        if not self._lock.acquire(blocking=False):
            raise VoiceError("Setup is already running")
        try:
            name, url, mb, _ = MODELS["best"]
            self._download(url, self.dir / name, "more accurate speech model", mb)
            self.quick.stop()  # the next clip starts the server with the new model
            self.progress = {"state": "done"}
        except OSError as e:
            self.progress = {"state": "error", "error": str(e)}
        finally:
            self._lock.release()

    def upgrade_async(self) -> None:
        self.progress = {"state": "starting"}
        threading.Thread(target=self.upgrade, daemon=True, name="voice-upgrade").start()

    def setup_async(self, build: str) -> None:
        self.progress = {"state": "starting"}
        threading.Thread(target=lambda: self._safe_setup(build), daemon=True, name="voice-setup").start()

    def _safe_setup(self, build: str) -> None:
        try:
            self.setup(build)
        except VoiceError:
            pass

    # -------------------------------------------------------------- transcribe
    def transcribe(self, wav: Path, language: str = "auto", translate: bool = False, timeout: int = 3600,
                   prompt: str = "") -> list[dict]:
        """[{start, end (seconds), text}] for a 16 kHz mono WAV."""
        exe, model = self.exe(), self.model()
        if not exe or not model:
            raise VoiceError("Set up voice in Settings first")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "out"
            args = [str(exe), "-m", str(model), "-f", str(wav), "-l", language if language in LANGUAGES or language == "hi" else "auto",
                    "-oj", "-of", str(base), "-np", "-t", str(max(2, (os.cpu_count() or 4) - 2))]
            if translate:
                args.append("-tr")
            if prompt:
                args += ["--prompt", prompt]
            try:
                r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=timeout, creationflags=NO_WINDOW, cwd=str(exe.parent))
            except subprocess.TimeoutExpired:
                raise VoiceError("Transcribing took too long") from None
            out = base.with_suffix(".json")
            if r.returncode != 0 or not out.is_file():
                raise VoiceError(f"Transcribing failed: {(r.stderr or r.stdout)[-300:].strip()}")
            data = json.loads(out.read_text(encoding="utf-8", errors="replace"))
        self.last_language = str((data.get("result") or {}).get("language") or language)
        segs = []
        for s in data.get("transcription", []):
            text = (s.get("text") or "").strip()
            if not text or text in ("[BLANK_AUDIO]", "[Music]", "(music)", "[ Silence ]"):
                continue
            off = s.get("offsets") or {}
            segs.append({"start": (off.get("from") or 0) / 1000, "end": (off.get("to") or 0) / 1000, "text": text})
        return segs


_JOB = None


def _kill_with_us(proc: subprocess.Popen) -> None:
    """Put a child process in a Windows job that closes when Margin's process ends, so it never outlives us."""
    global _JOB
    if os.name != "nt":
        return
    import ctypes
    import ctypes.wintypes as wt

    k32 = ctypes.windll.kernel32
    if _JOB is None:
        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wt.DWORD), ("c", ctypes.c_size_t),
                        ("d", ctypes.c_size_t), ("e", wt.DWORD), ("f", ctypes.c_size_t), ("g", wt.DWORD), ("h", wt.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("p1", ctypes.c_size_t), ("p2", ctypes.c_size_t),
                        ("p3", ctypes.c_size_t), ("p4", ctypes.c_size_t)]

        job = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # 9: extended limit info
        _JOB = job
    handle = k32.OpenProcess(0x0001 | 0x0100, False, proc.pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
    if handle:
        k32.AssignProcessToJobObject(_JOB, handle)
        k32.CloseHandle(handle)


class QuickServer:
    """whisper-server kept running while voice is in use, so a short clip doesn't wait for the model to load
    (about 1 GB of GPU memory). It starts when you begin speaking and stops after 10 idle minutes."""

    IDLE = 600

    def __init__(self, voice: "Voice"):
        self.voice = voice
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self.last = 0.0
        self.lock = threading.Lock()
        threading.Thread(target=self._reaper, daemon=True, name="whisper-idle").start()

    def _reaper(self) -> None:
        import time
        while True:
            time.sleep(30)
            with self.lock:
                if self.proc and time.time() - self.last > self.IDLE:
                    self._stop()

    def _stop(self) -> None:
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(5)
            except Exception:  # noqa: BLE001
                self.proc.kill()
            self.proc = None

    def stop(self) -> None:
        with self.lock:
            self._stop()

    def ensure(self, wait: bool = True) -> bool:
        """Start the server if needed; with wait, block until it answers (up to a minute)."""
        import socket
        import time
        with self.lock:
            self.last = time.time()
            if self.proc is not None and self.proc.poll() is None and getattr(self, "model", None) != self.voice.model():
                self._stop()  # a better model arrived: restart with it
            if self.proc is None or self.proc.poll() is not None:
                exe, model = self.voice.exe(), self.voice.model()
                self.model = model
                server_name = "whisper-server.exe" if sys.platform == "win32" else "whisper-server"
                server = exe.parent / server_name if exe else None
                if not server or not server.is_file() or not model:
                    return False
                with socket.socket() as sk:
                    sk.bind(("127.0.0.1", 0))
                    self.port = sk.getsockname()[1]
                self.proc = subprocess.Popen(
                    [str(server), "-m", str(model), "--host", "127.0.0.1", "--port", str(self.port),
                     "-t", str(max(2, (os.cpu_count() or 4) - 2))],
                    cwd=str(server.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
                try:
                    _kill_with_us(self.proc)
                except Exception as e:  # noqa: BLE001 - only a safety net
                    log.info("job object skipped: %s", e)
        if not wait:
            return True
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=2):
                    return True
            except OSError:
                if self.proc is None or self.proc.poll() is not None:
                    return False
                time.sleep(0.3)
        return False

    def transcribe(self, wav: Path, language: str = "auto", translate: bool = False, prompt: str = "") -> str:
        import time
        import uuid
        if not self.ensure(wait=True):
            raise VoiceError("The speech server didn't start")
        boundary = uuid.uuid4().hex
        fields = {"response_format": "verbose_json", "language": language if language in LANGUAGES or language == "hi" else "auto",
                  "translate": "true" if translate else "false", "temperature": "0"}
        if prompt:
            fields["prompt"] = prompt
        body = b"".join(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode() for k, v in fields.items())
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.wav\"\r\n"
                 f"Content-Type: audio/wav\r\n\r\n").encode() + wav.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/inference", data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
        except (OSError, ValueError) as e:
            raise VoiceError(f"Transcribing failed: {e}") from e
        finally:
            self.last = time.time()
        text = (data.get("text") or "").strip()
        self.language = str(data.get("language") or data.get("detected_language") or language)
        return "" if text in ("[BLANK_AUDIO]", "[Music]") else text


GLOSSARY = ("RAG, LLM, GPT, Claude, Ollama, Qwen, embeddings, vector database, pgvector, LangChain, FastAPI, Python, "
            "API, chatbot, WhatsApp bot, fine-tuning, prompt, Upwork, LinkedIn, Fiverr, invoice, proposal, retainer, "
            "milestone, deadline, client, standup, GitHub, pull request, deploy, Margin")


def vocabulary(names: list[str]) -> str:
    """Words Whisper should expect: your clients and projects, then common AI-engineering terms. Without them it
    hears "RAG" as "rack" and "Pumpkindeal" as "pumpkin deal"."""
    seen, words = set(), []
    for n in names:
        n = (n or "").strip()
        if 2 < len(n) < 40 and n.lower() not in seen:
            seen.add(n.lower())
            words.append(n)
    return (", ".join(words[:40]) + ". " if words else "") + GLOSSARY + "."


def is_urdu(language: str) -> bool:
    """Whisper calls spoken Urdu "Hindi" more often than not (they sound almost the same)."""
    return (language or "").lower() in ("hi", "hindi", "ur", "urdu")


URDU_OUTPUT = {"roman": "Roman Urdu", "urdu": "Urdu script", "english": "English"}


def join(segs: list[dict]) -> str:
    return " ".join(s["text"] for s in segs).strip()
