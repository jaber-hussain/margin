"""Record the microphone and, for meetings, what the PC plays (WASAPI loopback), as 16 kHz mono.

Sound is collected in callbacks (never a blocking read: Windows sends no loopback data while nothing plays),
and every chunk is placed by the time it arrived, so a silent stretch stays silent instead of shifting the
rest. The two sides stay separate, which later lets a transcript say "You" and "Them".
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import wave
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

log = logging.getLogger("margin.recorder")
RATE = 16000


class RecorderError(Exception):
    pass


def _pa():
    if sys.platform == "win32":
        try:
            import pyaudiowpatch as pa
        except ImportError as e:
            raise RecorderError("Sound recording isn't available in this build") from e
        return pa
    try:
        import pyaudio as pa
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

    def raw_peak(self) -> float:
        """Loudest moments of the raw input, 0..1 (99.9th percentile, so a single click doesn't count)."""
        with self.lock:
            data = b"".join(d for _, d in self.chunks)
        if not data:
            return 0.0
        from ._numeric import np

        a = np.abs(np.frombuffer(data, dtype=np.int16).astype(np.float32))
        return float(np.percentile(a, 99.9)) / 32768

    def samples(self, t0: float, t1: float) -> np.ndarray:
        """Mono 16 kHz int16. Chunks are joined in order; the callback times wobble by a few milliseconds, so
        they're only used to put silence where the stream really paused (the PC's sound stops while nothing
        plays). Placing every chunk by its time overlaps them and chops words."""
        from ._numeric import np

        with self.lock:
            chunks = list(self.chunks)
        parts, pos = [], 0  # pos: samples written so far
        for t, data in chunks:
            a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            if self.channels > 1:
                a = a.reshape(-1, self.channels).mean(axis=1)
            want = int((t - t0) * self.rate)
            if want - pos > self.rate * PAUSE:  # a real pause: keep the timeline right
                parts.append(np.zeros(want - pos, dtype=np.float32))
                pos = want
            parts.append(a)
            pos += a.size
        end = int((t1 - t0) * self.rate)
        if end > pos:
            parts.append(np.zeros(end - pos, dtype=np.float32))
        x = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        return to_16k(x, self.rate)


PAUSE = 0.25  # seconds: shorter differences between clock and samples are jitter, not silence


def _lowpass_kernel(rate: int, cutoff: float = 7600.0, taps: int = 255) -> np.ndarray:
    from ._numeric import np

    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cutoff / rate * n) * np.blackman(taps)
    return (h / h.sum()).astype(np.float32)


def _fft_filter(x: np.ndarray, h: np.ndarray, block: int = 1 << 18) -> np.ndarray:
    """Overlap-add FFT convolution (fast even for an hour of audio), same length as x."""
    from ._numeric import np

    m = h.size
    nfft = 1 << int(np.ceil(np.log2(block + m - 1)))
    H = np.fft.rfft(h, nfft)
    out = np.zeros(x.size + m - 1, dtype=np.float32)
    for i in range(0, x.size, block):
        seg = x[i:i + block]
        y = np.fft.irfft(np.fft.rfft(seg, nfft) * H, nfft)[: seg.size + m - 1]
        out[i:i + y.size] += y.astype(np.float32)
    d = (m - 1) // 2
    return out[d:d + x.size]


def to_16k(x: np.ndarray, rate: int) -> np.ndarray:
    """Float samples at `rate` -> int16 at 16 kHz: filter out what 16 kHz can't hold (else it folds back into
    the speech band and blurs consonants), resample, and lift a quiet microphone to a normal level."""
    from ._numeric import np

    if x.size == 0:
        return np.zeros(0, dtype=np.int16)
    if rate != RATE:
        x = _fft_filter(x, _lowpass_kernel(rate))
        if rate % RATE == 0:
            x = x[:: rate // RATE]
        else:
            m = int(x.size * RATE / rate)
            x = np.interp(np.linspace(0, x.size - 1, m), np.arange(x.size), x).astype(np.float32)
    peak = float(np.percentile(np.abs(x), 99.9)) if x.size else 0.0
    if 0 < peak < 20000:
        x = x * min(20.0, 20000 / peak)  # up to 20x louder, never clipping the speech
    return np.clip(x, -32768, 32767).astype(np.int16)


class Recorder:
    """Recorder(loopback=True).start(); ...; parts = stop() -> {"mic": int16 array, "system": int16 array}."""

    def __init__(self, loopback: bool = False):
        self.loopback = loopback
        self.p = None
        self.streams: list[_Stream] = []
        self.t0 = 0.0
        self.started_at = 0
        self.raw_peak = 0.0

    def start(self) -> "Recorder":
        pa = _pa()
        self.p = pa.PyAudio()
        try:
            if sys.platform == "win32":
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
            else:
                mic_dev = self.p.get_default_input_device_info()
                self.t0 = time.monotonic()
                self.started_at = int(time.time())
                self.streams.append(_Stream(self.p, pa, mic_dev, "mic"))
                if self.loopback:
                    loop = next(
                        (
                            self.p.get_device_info_by_index(i)
                            for i in range(self.p.get_device_count())
                            if "blackhole" in (self.p.get_device_info_by_index(i).get("name") or "").lower()
                            and self.p.get_device_info_by_index(i).get("maxInputChannels", 0) > 0
                        ),
                        None,
                    )
                    if loop is None:
                        raise RecorderError("Install BlackHole to record call audio on macOS")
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
        mic = next((s for s in self.streams if s.name == "mic"), None)
        self.raw_peak = mic.raw_peak() if mic else 0.0  # how loud you were before Margin lifted the level
        out = {s.name: s.samples(self.t0, t1) for s in self.streams}
        if self.p is not None:
            self.p.terminate()
            self.p = None
        self.streams = []
        return out


def write_wav(path: Path, samples: np.ndarray) -> Path:
    from ._numeric import np

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.astype(np.int16).tobytes())
    return path


def level(samples: np.ndarray) -> float:
    """Loudness 0..1 (to tell a real recording from silence)."""
    from ._numeric import np

    if not samples.size:
        return 0.0
    return float(np.sqrt(np.mean((samples.astype(np.float32) / 32768) ** 2)))


def has_speech(samples: np.ndarray, min_seconds: float = 0.5) -> bool:
    """True if at least `min_seconds` of 30 ms frames are clearly louder than the background. Whisper invents
    words from silence ("Thank you."), so silent audio must never reach it."""
    from ._numeric import np

    frame = RATE * 30 // 1000
    n = samples.size // frame
    if n == 0:
        return False
    f = samples[: n * frame].astype(np.float32).reshape(n, frame) / 32768
    rms = np.sqrt(np.mean(f ** 2, axis=1))
    floor = float(np.percentile(rms, 20))
    loud = rms > max(0.01, floor * 4)
    return int(loud.sum()) * 0.03 >= min_seconds
