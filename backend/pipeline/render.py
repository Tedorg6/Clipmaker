"""Stage 8: render. Export a clip's timeline document to an MP4 that plays everywhere (H.264 + AAC, fast
start): the command comes from the timeline compiler; this runs it, with loudness measured first and a
software fallback when the hardware encoder fails.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Callable, Optional

from backend import config, db
from backend.errors import ClipMakerError
from backend.services import ffmpeg, proc
from backend.timeline import compiler
from backend.timeline.document import AudioTrack, TimelineDoc

log = logging.getLogger(__name__)

filter_path = compiler.filter_path  # kept here: older code and tests import it from this module


def _encoder_args(use_hw: bool) -> list[str]:
    if use_hw:
        enc = ffmpeg.hardware_encoder()
        if enc:
            return ffmpeg.hw_quality_args(enc)
    return ["-c:v", "libx264", "-preset", "medium", "-crf", str(config.CRF), "-profile:v", "high"]


def _write(temp: Path, files: dict[str, str | bytes], fonts: set[Path] | None = None) -> None:
    for name, text in files.items():
        if isinstance(text, bytes):
            (temp / name).write_bytes(text)
        else:
            (temp / name).write_text(text, encoding="utf-8", newline="\n")  # the same bytes on every system
    if fonts:
        # libass loads every font in its folder, so the folder holds just the ones this export uses.
        folder = temp / "fonts"
        folder.mkdir(exist_ok=True)
        for f in fonts:
            dest = folder / f.name
            if not dest.exists() or dest.stat().st_size != f.stat().st_size:
                shutil.copyfile(f, dest)


def _has_sound(doc: TimelineDoc, ctx: compiler.Context) -> bool:
    if any(not t.muted and t.items for t in doc.tracks if isinstance(t, AudioTrack)):
        return True
    main = doc.main()
    return not main.muted and any(not i.muted and ctx.media[i.asset_id].has_audio for i in main.items)


def measure_loudness(doc: TimelineDoc, ctx: compiler.Context, temp: Path, cancel: proc.CancelToken) -> Optional[dict]:
    """First loudness pass: how loud the finished sound is before evening it out."""
    if not _has_sound(doc, ctx):
        return None
    cmd = compiler.compile_export(doc, ctx, compiler.Encoder([]), measure=True)
    _write(temp, cmd.files)
    t = ffmpeg.tools()
    res = proc.run([t.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "info", *cmd.args], cwd=temp, cancel=cancel,
                   timeout=600, keep_lines=400)
    if res.returncode != 0:
        log.warning("loudness measurement failed: %s", res.stderr[-500:])
        return None
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        if float(data["input_i"]) < -70:  # silence: nothing to even out
            return None
        return data
    except (ValueError, KeyError):
        return None


def render_timeline(doc: TimelineDoc, ctx: compiler.Context, temp: Path, cancel: proc.CancelToken = proc.NEVER,
                    on_progress: Optional[Callable[[float], None]] = None, encoder: Optional[list[str]] = None) -> Path:
    """Export the document into `temp` (which also holds the graph and captions files). Returns the MP4."""
    out = temp / "clip.mp4"
    report = on_progress or (lambda f: None)
    ctx = dataclasses.replace(ctx, fonts_dir=temp / "fonts")  # filled by _write with the fonts this export uses
    try:
        compiler.compile_export(doc, ctx, compiler.Encoder([]))  # fails early, with a plain reason, before any work
    except compiler.CompileError as exc:
        reason = str(exc)
        raise ClipMakerError("cant_export", reason, message=reason[:1].upper() + reason[1:] + ".") from exc
    measured = measure_loudness(doc, ctx, temp, cancel)
    report(0.05)

    if encoder is not None:
        attempts: list[list[str]] = [encoder]
    else:
        use_hw = bool(db.get_setting("hardware_encoder")) and ffmpeg.hardware_encoder() is not None
        attempts = [_encoder_args(True), _encoder_args(False)] if use_hw else [_encoder_args(False)]
    last_error: Optional[Exception] = None
    for video_args in attempts:
        cmd = compiler.compile_export(doc, ctx, compiler.Encoder(video_args), output=out.name, measured=measured)
        _write(temp, cmd.files, cmd.fonts)
        try:
            ffmpeg.run_ffmpeg(cmd.args, cwd=temp, cancel=cancel, duration=cmd.duration,
                              on_progress=lambda f: report(0.05 + 0.95 * f))
            if out.exists() and out.stat().st_size > 0:
                return out
        except ffmpeg.FFmpegError as exc:
            last_error = exc
            log.warning("render attempt (%s) failed: %s", video_args[1] if len(video_args) > 1 else "?", exc)
            out.unlink(missing_ok=True)
    if last_error and "No space left" in str(last_error):
        raise ClipMakerError("disk_full", str(last_error))
    raise ClipMakerError("render_failed", str(last_error or "ffmpeg produced no file"))


def poster(mp4: Path, jpg: Path) -> None:
    """A still picture of the clip for the results page."""
    tmp = jpg.with_name(jpg.stem + ".part.jpg")
    try:
        info = ffmpeg.probe_json(mp4)
        dur = float(info.get("format", {}).get("duration") or 1.0)
    except (ffmpeg.FFmpegError, ValueError):
        dur = 1.0
    ffmpeg.run_ffmpeg(["-ss", f"{min(1.0, dur / 3):.2f}", "-i", str(mp4), "-frames:v", "1",
                       "-vf", "scale=540:-2,format=yuvj420p", "-q:v", "3", str(tmp)], timeout=120)
    tmp.replace(jpg)
