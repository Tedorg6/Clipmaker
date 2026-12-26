"""The built-in sound effects: eight short sounds made here with numpy, written to the data folder on first run.

Nothing is downloaded or copied: each sound is a few lines of synthesis (sine sweeps, filtered noise, decaying
partials), with noise from a fixed hash, so every computer makes exactly the same files.
"""

from __future__ import annotations

import io
import threading
import wave
from pathlib import Path

import numpy as np

from backend import config

RATE = 48000
VERSION = 1  # bump when a recipe changes, so old files are made again

SOUNDS: dict[str, tuple[str, str]] = {
    "pop": ("Pop", "A quick, round pop."),
    "whoosh": ("Whoosh", "Air rushing past."),
    "click": ("Click", "A short, dry click."),
    "ding": ("Ding", "A small bell."),
    "riser": ("Riser", "Builds up for two seconds."),
    "thud": ("Thud", "A low, soft hit."),
    "swoosh": ("Swoosh", "A quick, bright swish."),
    "tick": ("Tick", "A tiny tick, like a clock."),
}

_lock = threading.Lock()


def folder() -> Path:
    return config.DATA_DIR / "sounds"


def path_of(name: str) -> Path:
    return folder() / f"{name}.wav"


# --- building blocks ------------------------------------------------------------------------------------

def _t(seconds: float) -> np.ndarray:
    return np.arange(int(round(seconds * RATE))) / RATE


def _noise(n: int, seed: int) -> np.ndarray:
    """White noise from a hash of the sample number: the same everywhere, no random generator."""
    i = np.arange(n, dtype=np.uint64) + np.uint64(seed) * np.uint64(1_000_003)
    x = i * np.uint64(0x9E3779B97F4A7C15)
    x ^= x >> np.uint64(31)
    x *= np.uint64(0xBF58476D1CE4E5B9)
    x ^= x >> np.uint64(29)
    return (x >> np.uint64(11)).astype(np.float64) / float(1 << 53) * 2 - 1


def _sweep(f0: float, f1: float, seconds: float, curve: str = "exp") -> np.ndarray:
    """A sine whose pitch moves from f0 to f1."""
    t = _t(seconds)
    u = t / seconds
    f = f0 * (f1 / f0) ** u if curve == "exp" else f0 + (f1 - f0) * u
    return np.sin(2 * np.pi * np.cumsum(f) / RATE)


def _bandpass(x: np.ndarray, centre: np.ndarray, q: float) -> np.ndarray:
    """A band-pass filter whose centre moves (one biquad, recomputed each sample)."""
    y = np.zeros_like(x)
    x1 = x2 = y1 = y2 = 0.0
    for n in range(len(x)):
        w = 2 * np.pi * min(centre[n], RATE * 0.45) / RATE
        alpha = np.sin(w) / (2 * q)
        a0 = 1 + alpha
        b0, b2 = alpha / a0, -alpha / a0
        a1, a2 = -2 * np.cos(w) / a0, (1 - alpha) / a0
        yn = b0 * x[n] + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1 = x1, x[n]
        y2, y1 = y1, yn
        y[n] = yn
    return y


def _lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    a = np.exp(-2 * np.pi * cutoff / RATE)
    y = np.zeros_like(x)
    acc = 0.0
    for n in range(len(x)):
        acc = (1 - a) * x[n] + a * acc
        y[n] = acc
    return y


def _env(seconds: float, attack: float, decay: float) -> np.ndarray:
    t = _t(seconds)
    return np.minimum(1.0, t / max(attack, 1e-4)) * np.exp(-np.maximum(0.0, t - attack) / decay)


def _fade_ends(x: np.ndarray, ms: float = 3.0) -> np.ndarray:
    n = min(len(x) // 2, int(RATE * ms / 1000))
    if n:
        ramp = np.linspace(0, 1, n)
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return x


# --- the sounds ------------------------------------------------------------------------------------------

def _pop() -> np.ndarray:
    d = 0.16
    body = _sweep(900, 180, d) * _env(d, 0.002, 0.035)
    click = _lowpass(_noise(len(body), 1), 4000) * _env(d, 0.0005, 0.004)
    return body + 0.4 * click


def _click() -> np.ndarray:
    d = 0.05
    n = _noise(int(d * RATE), 2)
    hi = n - _lowpass(n, 1500)
    return hi * _env(d, 0.0003, 0.003) + 0.5 * np.sin(2 * np.pi * 2200 * _t(d)) * _env(d, 0.0003, 0.006)


def _tick() -> np.ndarray:
    d = 0.04
    return np.sin(2 * np.pi * 3200 * _t(d)) * _env(d, 0.0003, 0.005) + 0.3 * _noise(int(d * RATE), 3) * _env(d, 0.0002, 0.0015)


def _ding() -> np.ndarray:
    d = 1.4
    t = _t(d)
    out = np.zeros_like(t)
    for ratio, gain, decay in ((1.0, 1.0, 0.55), (2.76, 0.45, 0.25), (5.40, 0.25, 0.12), (8.93, 0.12, 0.06)):
        out += gain * np.sin(2 * np.pi * 1046.5 * ratio * t) * np.exp(-t / decay)
    return out * np.minimum(1.0, t / 0.002)


def _air(d: float, f0: float, f_peak: float, f1: float, seed: int, q: float) -> np.ndarray:
    n = int(d * RATE)
    u = np.arange(n) / n
    centre = np.where(u < 0.5, f0 * (f_peak / f0) ** (u * 2), f_peak * (f1 / f_peak) ** ((u - 0.5) * 2))
    shape = np.sin(np.pi * u) ** 1.5
    return _bandpass(_noise(n, seed), centre, q) * shape


def _whoosh() -> np.ndarray:
    return _air(0.65, 250, 2500, 500, 4, 1.2)


def _swoosh() -> np.ndarray:
    return _air(0.42, 900, 6000, 2000, 5, 2.0)


def _riser() -> np.ndarray:
    d = 2.0
    t = _t(d)
    u = t / d
    tone = _sweep(180, 1400, d) * (0.5 + 0.5 * np.sin(2 * np.pi * (4 + 14 * u) * t))
    air = _air(d, 400, 4000, 8000, 6, 1.5)
    level = u ** 2
    out = (0.6 * tone + 0.8 * air) * level
    tail = int(0.03 * RATE)
    out[-tail:] *= np.linspace(1, 0, tail)
    return out


def _thud() -> np.ndarray:
    d = 0.45
    body = _sweep(95, 42, d) * _env(d, 0.003, 0.11)
    knock = _lowpass(_noise(int(d * RATE), 7), 600) * _env(d, 0.001, 0.02)
    return body + 0.8 * knock


RECIPES = {"pop": _pop, "whoosh": _whoosh, "click": _click, "ding": _ding, "riser": _riser, "thud": _thud, "swoosh": _swoosh, "tick": _tick}


def make(name: str) -> np.ndarray:
    """The sound as float samples, peaking at -1 dBFS."""
    x = _fade_ends(np.asarray(RECIPES[name](), dtype=np.float64))
    peak = float(np.max(np.abs(x))) or 1.0
    return x / peak * 10 ** (-1 / 20)


def wav_bytes(samples: np.ndarray) -> bytes:
    pcm = np.clip(np.round(samples * 32767), -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def ensure() -> Path:
    """Write any sound that isn't there yet (or was made by an older recipe). Cheap when they all exist."""
    d = folder()
    stamp = d / f"version-{VERSION}"
    with _lock:
        if stamp.exists() and all(path_of(n).is_file() for n in SOUNDS):
            return d
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("version-*"):
            old.unlink()
        for name in SOUNDS:
            tmp = path_of(name).with_suffix(".tmp")
            tmp.write_bytes(wav_bytes(make(name)))
            tmp.replace(path_of(name))
        stamp.write_text("made by backend/services/sounds.py\n", encoding="utf-8")
    return d


def length(name: str) -> float:
    with wave.open(str(path_of(name)), "rb") as w:
        return w.getnframes() / w.getframerate()
