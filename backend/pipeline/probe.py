"""Stage 3: prepare. Read what a video file contains, and make the small files later stages use:
a light preview copy for the browser, 16 kHz audio for listening, a thumbnail and loudness levels.
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from backend.errors import ClipMakerError
from backend.models import MediaInfo
from backend.services import ffmpeg, proc

log = logging.getLogger(__name__)

HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
LEVEL_STEP = 0.05  # seconds per loudness level in levels.json
LEVEL_RATE = 8000  # audio sample rate used to measure loudness


def _fraction(value: str | None) -> float:
    if not value or value in ("0/0", "N/A"):
        return 0.0
    if "/" in value:
        a, b = value.split("/", 1)
        try:
            return float(a) / float(b) if float(b) else 0.0
        except ValueError:
            return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def _rotation(stream: dict) -> int:
    rot = 0
    for side in stream.get("side_data_list", []) or []:
        if "rotation" in side:
            rot = int(round(float(side["rotation"])))
    if not rot and stream.get("tags", {}).get("rotate"):
        try:
            rot = int(stream["tags"]["rotate"])
        except ValueError:
            rot = 0
    return rot % 360


def probe(src: Path) -> MediaInfo:
    """Describe a video file. Raises not_a_video if it has no picture."""
    try:
        data = ffmpeg.probe_json(src)
    except ffmpeg.FFmpegError as exc:
        raise ClipMakerError("not_a_video", str(exc)[-2000:]) from exc
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = _fraction(fmt.get("duration")) or _fraction((video or {}).get("duration")) or _fraction((audio or {}).get("duration"))
    if video is None:
        return MediaInfo(duration=duration, width=0, height=0, coded_width=0, coded_height=0, fps=0, has_video=False,
                         has_audio=audio is not None, size_bytes=int(fmt.get("size") or 0))
    cw, ch = int(video.get("width") or 0), int(video.get("height") or 0)
    rot = _rotation(video)
    w, h = (ch, cw) if rot in (90, 270) else (cw, ch)
    sar = _fraction(video.get("sample_aspect_ratio"))
    if sar and abs(sar - 1) > 0.01 and rot not in (90, 270):  # non-square pixels: size as shown
        w = int(round(w * sar / 2)) * 2
    avg = _fraction(video.get("avg_frame_rate"))
    real = _fraction(video.get("r_frame_rate"))
    fps = avg or real or 30.0
    if fps > 240 or fps <= 0:
        fps = real if 0 < real <= 240 else 30.0
    vfr = bool(avg and real and abs(avg - real) / max(real, 1) > 0.02)
    transfer = (video.get("color_transfer") or "").lower()
    if w <= 0 or h <= 0 or duration <= 0:
        raise ClipMakerError("not_a_video", f"unreadable video stream: {w}x{h}, {duration}s")
    return MediaInfo(
        duration=round(duration, 3), width=w, height=h, coded_width=cw, coded_height=ch, fps=round(fps, 3), vfr=vfr,
        rotation=rot, has_video=True, has_audio=audio is not None,
        audio_channels=int((audio or {}).get("channels") or 0), sample_rate=int((audio or {}).get("sample_rate") or 0),
        is_hdr=transfer in HDR_TRANSFERS, color_transfer=transfer, vcodec=video.get("codec_name", ""),
        acodec=(audio or {}).get("codec_name", ""), pix_fmt=video.get("pix_fmt", ""), size_bytes=int(fmt.get("size") or 0),
    )


def tonemap_filter() -> Optional[str]:
    """Filters that turn HDR video into normal (SDR) colours, if this ffmpeg can do it."""
    if ffmpeg.has_filter("zscale") and ffmpeg.has_filter("tonemap"):
        return ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    return None


def make_preview(src: Path, dst: Path, media: MediaInfo, cancel: proc.CancelToken = proc.NEVER,
                 on_progress: Optional[Callable[[float], None]] = None) -> None:
    """A light copy (short side 480 px, 30 fps, a keyframe every second) for the editor and for analysis."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    filters = []
    if media.is_hdr and (tm := tonemap_filter()):
        filters.append(tm)
    short = 480
    if media.width >= media.height:
        filters.append(f"scale=-2:{min(short, media.height // 2 * 2)}")
    else:
        filters.append(f"scale={min(short, media.width // 2 * 2)}:-2")
    filters += ["fps=30" if media.fps > 30.5 or media.vfr else "null", "format=yuv420p"]
    args = ["-i", str(src), "-map", "0:v:0", "-vf", ",".join(filters),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-force_key_frames", "expr:gte(t,n_forced*1)",
            "-profile:v", "high", "-pix_fmt", "yuv420p"]
    if media.has_audio:
        args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-ar", "44100"]
    args += ["-map_metadata", "-1", "-movflags", "+faststart", str(tmp)]
    ffmpeg.run_ffmpeg(args, cancel=cancel, duration=media.duration, on_progress=on_progress)
    tmp.replace(dst)


def make_reversed(proxy: Path, dst: Path, start: float, end: float, has_audio: bool,
                  cancel: proc.CancelToken = proc.NEVER) -> None:
    """start..end of a light copy, played backwards, for the editor's preview of a reversed piece. Turned around
    a couple of seconds at a time (each part its own input), so it never holds the whole part in memory."""
    from backend.timeline.motion_export import chunks

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    parts = chunks(end - start, 30.0)
    args: list[str] = []
    graph = []
    for i, (a, b) in enumerate(parts):
        args += ["-ss", f"{start + a:.3f}", "-t", f"{b - a:.3f}", "-i", str(proxy)]
        graph.append(f"[{i}:v:0]setpts=PTS-STARTPTS,reverse[r{i}]")
    graph.append("".join(f"[r{i}]" for i in reversed(range(len(parts)))) + f"concat=n={len(parts)}:v=1:a=0,format=yuv420p[v]")
    maps = ["-map", "[v]"]
    if has_audio:
        args += ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(proxy)]
        graph.append(f"[{len(parts)}:a:0]areverse[a]")
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "96k"]
    args += ["-filter_complex", ";".join(graph), *maps, "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
             "-force_key_frames", "expr:gte(t,n_forced*1)", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp)]
    ffmpeg.run_ffmpeg(args, cancel=cancel, duration=end - start)
    tmp.replace(dst)


def extract_audio(src: Path, dst: Path, start: float = 0.0, end: Optional[float] = None,
                  cancel: proc.CancelToken = proc.NEVER) -> None:
    """16 kHz mono audio, the format the listening model wants."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.wav")
    args = []
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-t", f"{max(0.1, end - start):.3f}"]
    args += ["-i", str(src), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)]
    ffmpeg.run_ffmpeg(args, cancel=cancel, duration=(end - start) if end is not None else None)
    tmp.replace(dst)


def thumbnail(src: Path, dst: Path, at: float = 5.0) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.jpg")
    ffmpeg.run_ffmpeg(["-ss", f"{max(0.0, at):.2f}", "-i", str(src), "-frames:v", "1",
                       "-vf", "scale=640:-2,format=yuvj420p", "-q:v", "4", str(tmp)], timeout=120)
    if not tmp.exists() or tmp.stat().st_size == 0:  # very short video: take the first frame
        ffmpeg.run_ffmpeg(["-i", str(src), "-frames:v", "1", "-vf", "scale=640:-2,format=yuvj420p", "-q:v", "4", str(tmp)],
                          timeout=120)
    tmp.replace(dst)


def convert_image(src: Path, dst: Path) -> None:
    """Turn a downloaded thumbnail (any format) into a 640 px wide JPEG."""
    tmp = dst.with_name(dst.stem + ".part.jpg")
    ffmpeg.run_ffmpeg(["-i", str(src), "-frames:v", "1", "-vf", "scale=640:-2,format=yuvj420p", "-q:v", "4", str(tmp)],
                      timeout=60)
    tmp.replace(dst)
    src.unlink(missing_ok=True)


def audio_levels(src: Path, cancel: proc.CancelToken = proc.NEVER) -> tuple[list[float], list[float]]:
    """Loudness (dB, -90 = silence) and peak (0..1) for every 0.05 s of audio, read in one streaming pass."""
    block = int(LEVEL_RATE * LEVEL_STEP)
    db: list[float] = []
    peaks: list[float] = []
    leftover = np.zeros(0, dtype=np.float32)

    def take(chunk: bytes) -> None:
        nonlocal leftover
        samples = np.frombuffer(chunk, dtype="<i2").astype(np.float32) / 32768.0
        if leftover.size:
            samples = np.concatenate([leftover, samples])
        n = samples.size // block
        if n:
            frames = samples[: n * block].reshape(n, block)
            rms = np.sqrt(np.mean(frames * frames, axis=1))
            db.extend(np.maximum(20 * np.log10(np.maximum(rms, 1e-9)), -90.0).round(1).tolist())
            peaks.extend(np.abs(frames).max(axis=1).round(3).tolist())
        leftover = samples[n * block:]

    ffmpeg.stream_raw(["-i", str(src), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(LEVEL_RATE),
                       "-f", "s16le", "-acodec", "pcm_s16le", "-"], on_chunk=take, cancel=cancel)
    return db, peaks


FLOOR_BUDGET = 120.0  # seconds of sound read at most to find the background's level


def noise_floor(src: Path, ranges: list[tuple[float, float]], cancel: proc.CancelToken = proc.NEVER) -> float:
    """How loud the steady background is in these parts of a file (for Clean up voice): read at full bandwidth,
    as ffmpeg's noise reduction hears it (the saved levels are measured at 8 kHz and miss the top of a hiss)."""
    from backend.timeline import audio

    block = 2400  # 50 ms at 48 kHz
    levels: list[float] = []
    leftover = np.zeros(0, dtype=np.float32)

    def take(chunk: bytes) -> None:
        nonlocal leftover
        x = np.frombuffer(chunk, dtype="<f4")
        if leftover.size:
            x = np.concatenate([leftover, x])
        n = x.size // block
        if n:
            frames = x[: n * block].reshape(n, block).astype(np.float64)
            levels.extend((20 * np.log10(np.maximum(np.sqrt(np.mean(frames * frames, axis=1)), 1e-9))).tolist())
        leftover = x[n * block:]

    budget = FLOOR_BUDGET
    for a, b in ranges:
        d = min(b - a, budget)
        if d <= 0.05:
            continue
        budget -= d
        leftover = np.zeros(0, dtype=np.float32)
        ffmpeg.stream_raw(["-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", str(src), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "48000",
                           "-f", "f32le", "-acodec", "pcm_f32le", "-"], on_chunk=take, cancel=cancel)
    return audio.noise_floor(levels)


def waveform(src: Optional[Path], dst: Path, duration: float, cancel: proc.CancelToken = proc.NEVER) -> None:
    """Save loudness levels (for finding moments) and a waveform (for the editor's timeline)."""
    if src is not None:
        db, peaks = audio_levels(src, cancel=cancel)
    else:
        n = max(1, math.ceil(duration / LEVEL_STEP))
        db, peaks = [-90.0] * n, [0.0] * n
    tmp = dst.with_name(dst.stem + ".part.json")
    tmp.write_text(json.dumps({"step": LEVEL_STEP, "db": db, "peaks": peaks}, separators=(",", ":")), encoding="utf-8")
    tmp.replace(dst)


STRIP_TILE_H = 72  # pixels
STRIP_COLS = STRIP_ROWS = 10
STRIP_MAX = 600  # pictures at most, however long the video


def thumb_strip(preview: Path, dst_dir: Path, media: MediaInfo, cancel: proc.CancelToken = proc.NEVER) -> None:
    """Small pictures every few seconds (sheets of 10 x 10) for the editor's timeline, plus strip.json.

    Reads only the preview's keyframes (one a second), so it's quick even for long videos.
    """
    interval = float(max(1, math.ceil(media.duration / STRIP_MAX)))
    ratio = (media.width / media.height) if media.width and media.height else 16 / 9
    tile_h = STRIP_TILE_H
    tile_w = max(2, round(tile_h * ratio / 2) * 2)
    tmp_dir = dst_dir / "strip.part"
    if tmp_dir.exists():
        for old in tmp_dir.iterdir():
            old.unlink()
    tmp_dir.mkdir(parents=True, exist_ok=True)
    # One picture per interval first (so they can be counted), then 10 x 10 sheets.
    ffmpeg.run_ffmpeg(
        ["-skip_frame", "nokey", "-i", str(preview), "-an",
         "-vf", f"fps=1/{interval:g}:round=down,scale={tile_w}:{tile_h}", "-q:v", "5", str(tmp_dir / "one_%04d.jpg")],
        cancel=cancel, duration=media.duration,
    )
    count = len(list(tmp_dir.glob("one_*.jpg")))
    if count == 0:
        raise RuntimeError("no thumbnail pictures were made")
    ffmpeg.run_ffmpeg(
        ["-i", str(tmp_dir / "one_%04d.jpg"), "-vf", f"tile={STRIP_COLS}x{STRIP_ROWS}", "-q:v", "5",
         str(tmp_dir / "strip_%03d.jpg")],
        cancel=cancel,
    )
    made = sorted(tmp_dir.glob("strip_*.jpg"))
    for f in made:
        f.replace(dst_dir / f.name)
    for f in tmp_dir.iterdir():
        f.unlink()
    tmp_dir.rmdir()
    info = {"interval": interval, "tile_w": tile_w, "tile_h": tile_h, "cols": STRIP_COLS, "rows": STRIP_ROWS,
            "count": count, "sheets": [f.name for f in made]}
    tmp = dst_dir / "strip.part.json"
    tmp.write_text(json.dumps(info), encoding="utf-8")
    tmp.replace(dst_dir / "strip.json")


def read_levels(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
