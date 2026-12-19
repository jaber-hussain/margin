"""Record the microphone and, for meetings, what the PC plays (WASAPI loopback), as 16 kHz mono.

Sound is collected in callbacks (never a blocking read: Windows sends no loopback data while nothing plays),
and every chunk is placed by the time it arrived, so a silent stretch stays silent instead of shifting the
rest. The two sides stay separate, which later lets a transcript say "You" and "Them".
"""

from __future__ import annotations

import logging
import threading
import time
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("margin.recorder")
RATE = 16000


class RecorderError(Exception):
    pass


def _pa():
    try:
        import pyaudiowpatch as pa
    except ImportError as e:
        raise RecorderError("Sound recording isn't available in this build") from e
    return pa


class _Stream:
    def __init__(self, p, pa, dev: dict, name: str):
        self.name = name
        self.rate = int(dev["defaultSampleRate"])
        self.channels = max(1, min(2, int(dev["maxInputChannels"] or 1)))
        self.chunks: list[tuple[float, bytes]] = []
        self.lock = threading.Lock()

        def cb(data, frames, time_info, status):
            t = time.monotonic() - frames / self.rate
            with self.lock:
                self.chunks.append((t, data))
            return (None, pa.paContinue)

        self.stream = p.open(format=pa.paInt16, channels=self.channels, rate=self.rate, input=True,
                             input_device_index=dev["index"], frames_per_buffer=1024, stream_callback=cb)
        self.stream.start_stream()

    def close(self) -> None:
        try:
            self.stream.stop_stream()
            self.stream.close()
        except Exception:  # a device unplugged mid-recording
            pass

    def samples(self, t0: float, t1: float) -> np.ndarray:
        """Mono 16 kHz int16 covering t0..t1, each chunk at its own time."""
        n = max(0, int((t1 - t0) * self.rate))
        out = np.zeros(n, dtype=np.float32)
        with self.lock:
            chunks = list(self.chunks)
        for t, data in chunks:
            a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            if self.channels > 1:
                a = a.reshape(-1, self.channels).mean(axis=1)
            i = int((t - t0) * self.rate)
            if i >= n:
                continue
            if i < 0:
                a, i = a[-i:], 0
            k = min(len(a), n - i)
            out[i:i + k] = a[:k]
        if self.rate != RATE and n:
            m = int(n * RATE / self.rate)
            out = np.interp(np.linspace(0, n - 1, m), np.arange(n), out).astype(np.float32)
        return np.clip(out, -32768, 32767).astype(np.int16)


class Recorder:
    """Recorder(loopback=True).start(); ...; parts = stop() -> {"mic": int16 array, "system": int16 array}."""

    def __init__(self, loopback: bool = False):
        self.loopback = loopback
        self.p = None
        self.streams: list[_Stream] = []
        self.t0 = 0.0
        self.started_at = 0

    def start(self) -> "Recorder":
        pa = _pa()
        self.p = pa.PyAudio()
        try:
            wasapi = self.p.get_host_api_info_by_type(pa.paWASAPI)
            mic_i = wasapi.get("defaultInputDevice", -1)
            if mic_i is None or mic_i < 0:
                raise RecorderError("No microphone found")
            self.t0 = time.monotonic()
            self.started_at = int(time.time())
            self.streams.append(_Stream(self.p, pa, self.p.get_device_info_by_index(mic_i), "mic"))
            if self.loopback:
                spk = self.p.get_device_info_by_index(wasapi["defaultOutputDevice"])
                loop = next((d for d in self.p.get_loopback_device_info_generator() if spk["name"] in d["name"]), None)
                if loop is None:
                    raise RecorderError("Can't record the PC's sound on this device")
                self.streams.append(_Stream(self.p, pa, loop, "system"))
        except RecorderError:
            self.stop()
            raise
        except Exception as e:
            self.stop()
            raise RecorderError(f"Couldn't start recording: {e}") from e
        return self

    def stop(self) -> dict[str, np.ndarray]:
        t1 = time.monotonic()
        for s in self.streams:
            s.close()
        out = {s.name: s.samples(self.t0, t1) for s in self.streams}
        if self.p is not None:
            self.p.terminate()
            self.p = None
        self.streams = []
        return out


def write_wav(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.astype(np.int16).tobytes())
    return path


def level(samples: np.ndarray) -> float:
    """Loudness 0..1 (to tell a real recording from silence)."""
    if not samples.size:
        return 0.0
    return float(np.sqrt(np.mean((samples.astype(np.float32) / 32768) ** 2)))


def has_speech(samples: np.ndarray, min_seconds: float = 0.5) -> bool:
    """True if at least `min_seconds` of 30 ms frames are clearly louder than the background. Whisper invents
    words from silence ("Thank you."), so silent audio must never reach it."""
    frame = RATE * 30 // 1000
    n = samples.size // frame
    if n == 0:
        return False
    f = samples[: n * frame].astype(np.float32).reshape(n, frame) / 32768
    rms = np.sqrt(np.mean(f ** 2, axis=1))
    floor = float(np.percentile(rms, 20))
    loud = rms > max(0.01, floor * 4)
    return int(loud.sum()) * 0.03 >= min_seconds
