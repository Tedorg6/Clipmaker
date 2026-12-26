"""Beats in a music file, for the small ticks on a music item that cuts can snap to.

Plain numpy, no music libraries: the sound is read as mono at 11025 Hz, and spectral flux (how much louder each
frequency band got since the last moment, summed) gives an onset strength for every 23 ms. The tempo is the
beat length (between 60 and 180 a minute) at which the onset strength best lines up with itself; the beats are
then that grid, placed where it meets the strongest onsets, each one moved to the nearest onset peak close by.
Music without a steady beat gives few or no beats, which is right.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

RATE = 11025
N_FFT = 1024
HOP = 256  # 23 ms
MIN_BPM, MAX_BPM = 60.0, 180.0
MAX_SECONDS = 20 * 60


@dataclass
class Beats:
    bpm: float
    times: list[float]  # seconds into the file
    strength: float  # 0 to 1: how steady the beat is


def read_mono(path: Path, ffmpeg: str) -> np.ndarray:
    """The file's sound as mono float samples at RATE (at most MAX_SECONDS)."""
    out = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-t", str(MAX_SECONDS), "-i", str(path),
         "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=300,
    )
    if out.returncode != 0:
        raise ValueError("the sound couldn't be read")
    return np.frombuffer(out.stdout, dtype="<f4").astype(np.float64)


LOW_HZ = 250  # kicks and bass: where beats usually are
MIN_FLUX = 20.0  # a sound whose strongest onset is weaker than this has none (a held note measures about 1)
STEADY = 0.25  # how much the tempo must stand out (pure noise measures about 0.2, a steady beat 0.6 to 0.9)
# A frame's flux peaks when the onset is this far past the frame's start (measured on kicks).
OFFSET = (N_FFT / 2 + HOP) / RATE


def _detrend(flux: np.ndarray) -> np.ndarray:
    """Take away the slow trend, so a quiet start and a loud chorus count alike; scale to a peak of 1."""
    k = int(round(1.5 * RATE / HOP)) | 1
    trend = np.convolve(flux, np.ones(k) / k, mode="same")
    env = np.maximum(0.0, flux - trend)
    peak = env.max()
    return env / peak if peak >= MIN_FLUX else np.zeros_like(env)


def onset_strengths(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Spectral flux on a log-magnitude spectrogram, one value per HOP samples: over all frequencies, and below
    LOW_HZ only. Each is scaled to a peak of 1."""
    if len(x) < N_FFT * 2:
        return np.zeros(0), np.zeros(0)
    n_frames = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n_frames)[:, None]
    frames = x[idx] * np.hanning(N_FFT)[None, :]
    mag = np.log1p(100 * np.abs(np.fft.rfft(frames, axis=1)))
    rise = np.maximum(0.0, np.diff(mag, axis=0))
    low = int(LOW_HZ * N_FFT / RATE) + 1
    full = np.concatenate([[0.0], rise.sum(axis=1)])
    bass = np.concatenate([[0.0], rise[:, 1:low].sum(axis=1)])
    return _detrend(full), _detrend(bass)


def onset_strength(x: np.ndarray) -> np.ndarray:
    return onset_strengths(x)[0]


def tempo(env: np.ndarray) -> tuple[float, float]:
    """(beat length in frames, how clearly it stands out from 0 to 1), from the onset strength's autocorrelation."""
    fps = RATE / HOP
    lo, hi = int(fps * 60 / MAX_BPM), int(np.ceil(fps * 60 / MIN_BPM))
    e = env - env.mean()
    if len(e) < hi * 4 or not np.any(e):
        return 0.0, 0.0
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    ac = ac / ac[0]
    lags = np.arange(lo, hi + 1)
    # Favour tempos near 120 a minute a little, as people tap along (halves and doubles score alike otherwise).
    bpm = 60 * fps / lags
    weight = np.exp(-0.5 * (np.log2(bpm / 120) / 0.9) ** 2)
    score = ac[lags] * weight
    best = int(lags[int(np.argmax(score))])
    # Refine to a fraction of a frame with a parabola through the peak.
    a, b, c = ac[best - 1], ac[best], ac[min(best + 1, len(ac) - 1)]
    shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    # How much the tempo stands out: its peak above the middle of the other tempos.
    steady = float(ac[best] - np.median(ac[lags]))
    return best + float(np.clip(shift, -0.5, 0.5)), float(np.clip(steady, 0, 1))


def find(x: np.ndarray) -> Beats:
    full, bass = onset_strengths(x)
    period, clear = tempo(full)
    if period <= 0 or clear < STEADY:
        return Beats(0.0, [], 0.0)
    fps = RATE / HOP
    # The grid's phase: where beats land on the most onset strength, low notes counting double (a hi-hat
    # between the kicks has more flux than the kick, but the kick is the beat).
    env = full + 2 * bass
    phases = np.arange(0, period, 0.25)
    sums = [env[np.round(np.arange(p, len(env), period)).astype(int).clip(0, len(env) - 1)].sum() for p in phases]
    phase = float(phases[int(np.argmax(sums))])
    # Then beat by beat from there: each one is looked for a beat length after the last, near the onset peak
    # closest to that (so a tempo a little off doesn't drift away over a long song).
    reach = max(1, int(round(period * 0.15)))
    times: list[float] = []
    b = phase
    while b < len(env):
        i = int(round(b))
        lo, hi = max(0, i - reach), min(len(env), i + reach + 1)
        j = lo + int(np.argmax(env[lo:hi]))
        found = env[j] > 0.1 * env.max()
        at = j if found else b
        times.append(round(max(0.0, at * HOP / RATE + OFFSET), 3))
        b = at + period
    return Beats(round(60 * fps / period, 1), sorted(set(times)), round(clear, 3))


def detect(path: Path, ffmpeg: str) -> Beats:
    return find(read_mono(path, ffmpeg))
