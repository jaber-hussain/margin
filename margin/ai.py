"""Local AI through Ollama (http://127.0.0.1:11434), running on your own GPU.

Nothing here talks to the internet. Requests go to the Ollama server on this PC,
which runs the model on the RTX 3060.

GPU manners:
  * one request at a time (a lock), so Margin never stacks work on the GPU
  * the model unloads itself after `keep_alive` minutes of no use (frees VRAM)
  * background jobs (morning brief) are skipped while a fullscreen game/video runs
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("margin.ai")

PREFERRED_MODELS = ["qwen3.5:9b", "qwen3:8b", "gemma4:12b", "llama3.1:8b"]


class AIError(RuntimeError):
    pass


class LocalAI:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "", keep_alive: str = "10m",
                 num_ctx: int = 8192):
        self.base = base_url.rstrip("/")
        self.model = model
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx
        self.lock = threading.Lock()
        self._no_think = True  # Qwen-style models: skip the slow "thinking" phase
        self.last_error: str | None = None
        self.last_ms: int | None = None
        self.last_cut = False  # the last answer hit its length limit

    # ------------------------------------------------------------- transport
    def _req(self, method: str, path: str, body: dict | None = None, timeout: float = 120) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise AIError(f"Ollama HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise AIError(f"Ollama not reachable: {e}") from e
        return json.loads(raw) if raw else {}

    # ---------------------------------------------------------------- status
    def installed_models(self) -> list[str]:
        return [m["name"] for m in self._req("GET", "/api/tags", timeout=3).get("models", [])]

    def pick_model(self) -> str | None:
        """Use the configured model if installed, else the best installed one we know."""
        try:
            names = self.installed_models()
        except AIError:
            return None
        if self.model and self.model in names:
            return self.model
        names = [n for n in names if "embed" not in n]
        for m in PREFERRED_MODELS:
            if m in names:
                self.model = m
                return m
        chat = [n for n in names if "embed" not in n]
        if chat:
            self.model = chat[0]
            return chat[0]
        return None

    def status(self) -> dict:
        try:
            version = self._req("GET", "/api/version", timeout=2).get("version")
        except AIError as e:
            return {"available": False, "reason": "Ollama is not running", "error": str(e)}
        model = self.pick_model()
        if not model:
            return {"available": False, "version": version, "reason": "No model downloaded yet"}
        loaded = None
        try:
            for m in self._req("GET", "/api/ps", timeout=2).get("models", []):
                if m.get("name") == model or m.get("model") == model:
                    loaded = {"vram_mb": round(m.get("size_vram", 0) / 2**20), "until": m.get("expires_at")}
        except AIError:
            pass
        return {"available": True, "version": version, "model": model, "loaded": loaded,
                "last_ms": self.last_ms, "last_error": self.last_error}

    @property
    def available(self) -> bool:
        return self.pick_model() is not None

    # ------------------------------------------------------------------ calls
    def chat(self, system: str, user: str, schema: dict | None = None, temperature: float = 0.2,
             timeout: float = 180, max_tokens: int = 1024, num_ctx: int | None = None) -> str:
        model = self.pick_model()
        if not model:
            raise AIError("Local AI isn't ready (Ollama not running or no model).")
        body: dict = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": temperature, "num_ctx": num_ctx or self.num_ctx, "num_predict": max_tokens},
        }
        if schema is not None:
            body["format"] = schema
        if self._no_think:
            body["think"] = False
        with self.lock:
            t0 = time.time()
            try:
                res = self._req("POST", "/api/chat", body, timeout=timeout)
            except AIError as e:
                if self._no_think and "think" in str(e).lower():
                    self._no_think = False  # this model doesn't know the flag
                    body.pop("think", None)
                    res = self._req("POST", "/api/chat", body, timeout=timeout)
                else:
                    self.last_error = str(e)
                    raise
            self.last_ms = int((time.time() - t0) * 1000)
            self.last_cut = res.get("done_reason") == "length"
        self.last_error = None
        text = (res.get("message") or {}).get("content", "")
        return _strip_think(text)

    def chat_json(self, system: str, user: str, schema: dict, **kw) -> dict:
        text = self.chat(system, user, schema=schema, **kw)
        try:
            return json.loads(text)
        except ValueError:
            # Rarely a model wraps JSON in prose; take the outermost {...}.
            a, b = text.find("{"), text.rfind("}")
            if a >= 0 and b > a:
                return json.loads(text[a: b + 1])
            raise AIError(f"Model did not return JSON: {text[:200]}")

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        """Vectors for search by meaning (small embedding model, also on the GPU)."""
        with self.lock:
            res = self._req("POST", "/api/embed", {"model": model, "input": texts, "keep_alive": "5m"}, timeout=180)
        return res.get("embeddings", [])

    def warm_up(self) -> None:
        """Load the model into VRAM ahead of time so the first answer is quick."""
        model = self.pick_model()
        if not model or self.lock.locked():
            return
        try:
            self._req("POST", "/api/generate", {"model": model, "prompt": "", "keep_alive": self.keep_alive}, timeout=120)
        except AIError as e:
            log.info("warm up failed: %s", e)

    def unload(self) -> None:
        model = self.pick_model()
        if model:
            self._req("POST", "/api/generate", {"model": model, "prompt": "", "keep_alive": 0}, timeout=30)


def _strip_think(text: str) -> str:
    if "<think>" in text and "</think>" in text:
        text = text.split("</think>", 1)[1]
    return text.strip()
