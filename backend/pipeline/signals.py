"""Measurements used to find good moments: loudness, sudden reactions, movement, scene changes and pauses."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np

from backend.models import Chapter, HeatPoint, MediaInfo, Signals, Transcript
from backend.pipeline import probe
from backend.services import ffmpeg, proc

log = logging.getLogger(__name__)

STEP = 0.5
JUMP_DB = 9.0  # a rise this big over the last few seconds counts as a reaction (laughter, applause, a shout)
PAUSE_SECONDS = 0.7
FRAME_W, FRAME_H = 64, 36


def compute_signals(
    audio_src: Optional[Path],
    preview: Path,
    transcript: Transcript,
    media: MediaInfo,
    heatmap: list[HeatPoint] | None = None,
    chapters: list[Chapter] | None = None,
    cancel: proc.CancelToken = proc.NEVER,
) -> Signals:
    loudness = _loudness(audio_src, preview, media.duration, cancel)
    motion, cuts = _motion(preview if preview.exists() else None, media.duration, cancel)
    return Signals(
        step=STEP,
        loudness=loudness,
        jumps=find_jumps(loudness),
        scene_cuts=cuts,
        motion=motion,
        pauses=find_pauses(transcript),
        speech_rate=[round(len(range(s.first_word, s.last_word + 1)) / max(s.end - s.start, 0.3), 2) for s in transcript.sentences],
        heatmap=list(heatmap or []),
        chapters=list(chapters or []),
    )


def _loudness(audio_src: Optional[Path], preview: Path, duration: float, cancel: proc.CancelToken) -> list[float]:
    """Loudness in dB for every half second, -90 meaning silence."""
    levels = probe.read_levels(preview.parent / "waveform.json")
    if levels and levels.get("db"):
        db, step = levels["db"], float(levels.get("step", probe.LEVEL_STEP))
    elif audio_src is not None:
        db, _ = probe.audio_levels(audio_src, cancel=cancel)
        step = probe.LEVEL_STEP
    else:
        return [-90.0] * max(1, int(np.ceil(duration / STEP)))
    per = max(1, int(round(STEP / step)))
    arr = np.asarray(db, dtype=np.float64)
    n = int(np.ceil(arr.size / per))
    padded = np.full(n * per, -90.0)
    padded[: arr.size] = arr
    power = np.power(10.0, padded.reshape(n, per) / 10.0).mean(axis=1)
    return np.maximum(10 * np.log10(np.maximum(power, 1e-9)), -90.0).round(1).tolist()


def find_jumps(loudness: list[float], step: float = STEP) -> list[float]:
    """Times where it suddenly gets much louder than the few seconds before AND louder than normal talking
    (laughter, applause, a shout). Talking that starts after a silence doesn't count."""
    arr = np.asarray(loudness, dtype=np.float64)
    sounding = arr[arr > -60]
    if sounding.size == 0:
        return []
    typical = float(np.median(sounding))
    jumps: list[float] = []
    back = int(3.0 / step)
    for i in range(back, arr.size):
        baseline = max(float(np.median(arr[i - back: i])), typical - 6, -45.0)
        if arr[i] > -35 and arr[i] - baseline >= JUMP_DB and arr[i] >= typical + 6:
            t = round(i * step, 2)
            if not jumps or t - jumps[-1] > 2.0:
                jumps.append(t)
    return jumps


def find_pauses(transcript: Transcript, minimum: float = PAUSE_SECONDS) -> list[tuple[float, float]]:
    words = transcript.words
    return [(round(a.end, 3), round(b.start, 3)) for a, b in zip(words, words[1:]) if b.start - a.end >= minimum]


def _motion(preview: Optional[Path], duration: float, cancel: proc.CancelToken) -> tuple[list[float], list[float]]:
    """How much the picture changes every half second (0..1), and where the scene cuts are."""
    n_steps = max(1, int(np.ceil(duration / STEP)))
    if preview is None:
        return [0.0] * n_steps, []
    long_video = duration > 1800
    fps = 1.0 if long_video else 4.0
    frame_bytes = FRAME_W * FRAME_H
    diffs: list[float] = []
    prev: Optional[np.ndarray] = None
    pending = bytearray()

    def take(chunk: bytes) -> None:
        nonlocal prev
        pending.extend(chunk)
        while len(pending) >= frame_bytes:
            frame = np.frombuffer(bytes(pending[:frame_bytes]), dtype=np.uint8).astype(np.int16)
            del pending[:frame_bytes]
            diffs.append(0.0 if prev is None else float(np.abs(frame - prev).mean() / 255.0))
            prev = frame

    args = (["-skip_frame", "nokey"] if long_video else []) + ["-i", str(preview), "-map", "0:v:0", "-an"]
    vf = f"scale={FRAME_W}:{FRAME_H}:flags=area,format=gray"
    if long_video:
        args += ["-vf", vf, "-fps_mode", "passthrough"]
    else:
        args += ["-vf", f"fps={fps:g},{vf}"]
    args += ["-f", "rawvideo", "-pix_fmt", "gray", "-"]
    try:
        ffmpeg.stream_raw(args, on_chunk=take, cancel=cancel)
    except ffmpeg.FFmpegError as exc:
        log.warning("motion analysis failed, continuing without it: %s", exc)
        return [0.0] * n_steps, []

    arr = np.asarray(diffs, dtype=np.float64)
    times = np.arange(arr.size) / fps
    cuts: list[float] = []
    for i in range(1, arr.size):
        recent = arr[max(0, i - 8): i]
        typical = float(np.median(recent)) if recent.size else 0.0
        if arr[i] > 0.18 and arr[i] > 3 * max(typical, 0.01):
            t = round(float(times[i]), 2)
            if not cuts or t - cuts[-1] > 1.0:
                cuts.append(t)
    motion = np.zeros(n_steps)
    counts = np.zeros(n_steps)
    idx = np.minimum((times / STEP).astype(int), n_steps - 1)
    np.add.at(motion, idx, np.minimum(arr * 4, 1.0))
    np.add.at(counts, idx, 1)
    filled = np.where(counts > 0, motion / np.maximum(counts, 1), np.nan)
    if np.isnan(filled).all():
        return [0.0] * n_steps, cuts
    # Fill steps without a sample (1 frame per second for long videos) from their neighbours.
    valid = ~np.isnan(filled)
    filled = np.interp(np.arange(n_steps), np.flatnonzero(valid), filled[valid])
    return filled.round(3).tolist(), cuts
