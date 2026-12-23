"""Stage 8: render. Cut the clip from the original video, frame it, burn in captions, even out the
sound, and save an MP4 that plays everywhere (H.264 + AAC, fast start).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Callable, Optional

from backend import config, db
from backend.errors import ClipMakerError
from backend.models import CropPlan, CropSegment, MediaInfo
from backend.pipeline import probe
from backend.services import ffmpeg, proc

log = logging.getLogger(__name__)


def filter_path(path: Path) -> str:
    """Write a file path so ffmpeg's filter syntax reads it literally (Windows drive letters included)."""
    value = path.resolve().as_posix()
    # Level 1: the filter option value. Level 2: the filter graph.
    for ch in ("\\", "'", ":"):
        value = value.replace(ch, "\\" + ch)
    for ch in ("\\", "'", "[", "]", ",", ";"):
        value = value.replace(ch, "\\" + ch)
    return value


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def _prepare_filters(media: MediaInfo) -> list[str]:
    """Filters every clip needs before framing: HDR to normal colours, square pixels, steady frame rate."""
    pre: list[str] = []
    if media.is_hdr and (tm := probe.tonemap_filter()):
        pre.append(tm)
    rotated = media.rotation in (90, 270)
    coded = (media.coded_height, media.coded_width) if rotated else (media.coded_width, media.coded_height)
    if coded != (media.width, media.height):
        pre.append(f"scale={media.width}:{media.height},setsar=1")
    if media.fps > config.MAX_FPS + 0.5:
        pre.append(f"fps={config.MAX_FPS}")
    elif media.vfr:
        pre.append(f"fps={min(config.MAX_FPS, max(1, round(media.fps)))}")
    return pre


def _key_at(keys, t: float) -> tuple[float, float]:
    if t <= keys[0].t:
        return keys[0].x, keys[0].y
    for a, b in zip(keys, keys[1:]):
        if a.t <= t <= b.t:
            f = (t - a.t) / max(b.t - a.t, 1e-6)
            return a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f
    return keys[-1].x, keys[-1].y


def _crop_cmds(keys, cw: int, ch: int, plan: CropPlan, duration: float, fps: float, name: str) -> str:
    """sendcmd lines that move the crop window smoothly between the planned positions."""
    lines = []
    step = 1.0 / max(1.0, min(fps, 30.0))
    t = 0.0
    last = None
    while t <= duration + step:
        x, y = _key_at(keys, t)
        x = int(round(min(max(x - cw / 2, 0), plan.src_w - cw)))
        y = int(round(min(max(y - ch / 2, 0), plan.src_h - ch)))
        if (x, y) != last:
            lines.append(f"{t:.3f} [enter] {name} x {x}, [enter] {name} y {y};")
            last = (x, y)
        t += step
    return "\n".join(lines) + "\n"


def _segment_chain(seg: CropSegment, plan: CropPlan, out_w: int, out_h: int, temp: Path, idx: int,
                   media_fps: float, inp: str, out: str) -> list[str]:
    cw, ch = plan.crop_w, plan.crop_h
    if seg.layout == "fit":
        bw, bh = _even(out_w / 4), _even(out_h / 4)
        darken = ",eq=brightness=-0.06" if ffmpeg.has_filter("eq") else ""
        return [
            f"{inp}split=2[bgin{idx}][fgin{idx}]",
            f"[bgin{idx}]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},gblur=sigma=10,"
            f"scale={out_w}:{out_h}{darken}[bg{idx}]",
            f"[fgin{idx}]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos[fg{idx}]",
            f"[bg{idx}][fg{idx}]overlay=(W-w)/2:(H-h)/2,setsar=1{out}",
        ]
    if seg.layout == "split" and seg.keys and seg.keys_b:
        half_h = _even(out_h / 2)
        hcw, hch = _crop_half(plan, out_w, half_h)
        parts = []
        for side, keys in (("a", seg.keys), ("b", seg.keys_b)):
            x, y = keys[0].x, keys[0].y
            x0 = int(round(min(max(x - hcw / 2, 0), plan.src_w - hcw)))
            y0 = int(round(min(max(y - hch / 2, 0), plan.src_h - hch)))
            parts.append(f"[s{side}{idx}]crop={hcw}:{hch}:{x0}:{y0},scale={out_w}:{half_h}:flags=lanczos[h{side}{idx}]")
        return [f"{inp}split=2[sa{idx}][sb{idx}]", *parts,
                f"[ha{idx}][hb{idx}]vstack=inputs=2,scale={out_w}:{out_h},setsar=1{out}"]
    keys = seg.keys or []
    if not keys:
        from backend.models import CropKey

        keys = [CropKey(t=0, x=plan.src_w / 2, y=plan.src_h / 2)]
    moving = len({(round(k.x), round(k.y)) for k in keys}) > 1
    if moving:
        name = f"crop@move{idx}"
        cmd_file = temp / f"crop{idx}.cmd"  # ffmpeg runs inside `temp`, so the plain name is enough
        cmd_file.write_text(_crop_cmds(keys, cw, ch, plan, seg.end - seg.start, media_fps, name), encoding="utf-8", newline="\n")
        x0, y0 = _key_at(keys, 0)
        x0 = int(round(min(max(x0 - cw / 2, 0), plan.src_w - cw)))
        y0 = int(round(min(max(y0 - ch / 2, 0), plan.src_h - ch)))
        return [f"{inp}sendcmd=f={cmd_file.name},{name}={cw}:{ch}:{x0}:{y0},"
                f"scale={out_w}:{out_h}:flags=lanczos,setsar=1{out}"]
    x, y = keys[0].x, keys[0].y
    x0 = int(round(min(max(x - cw / 2, 0), plan.src_w - cw)))
    y0 = int(round(min(max(y - ch / 2, 0), plan.src_h - ch)))
    return [f"{inp}crop={cw}:{ch}:{x0}:{y0},scale={out_w}:{out_h}:flags=lanczos,setsar=1{out}"]


def _crop_half(plan: CropPlan, out_w: int, half_h: int) -> tuple[int, int]:
    from backend.pipeline.framing import crop_size

    return crop_size(plan.src_w, plan.src_h, out_w, half_h)


def build_video_graph(media: MediaInfo, plan: CropPlan, out_w: int, out_h: int, temp: Path, has_captions: bool,
                      duration: float) -> str:
    pre = _prepare_filters(media)
    chains: list[str] = []
    src_label = "[0:v]"
    if pre:
        chains.append(f"[0:v]{','.join(pre)}[pre]")
        src_label = "[pre]"
    segments = [s for s in plan.segments if s.end - s.start > 0.01] or [CropSegment(start=0, end=duration, layout="track")]
    fps = min(media.fps or 30.0, float(config.MAX_FPS))
    if len(segments) == 1:
        chains += _segment_chain(segments[0], plan, out_w, out_h, temp, 0, fps, src_label, "[framed]")
    else:
        chains.append(f"{src_label}split={len(segments)}" + "".join(f"[seg{i}]" for i in range(len(segments))))
        for i, seg in enumerate(segments):
            end = duration if i == len(segments) - 1 else seg.end
            chains.append(f"[seg{i}]trim=start={seg.start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[segin{i}]")
            chains += _segment_chain(seg, plan, out_w, out_h, temp, i, fps, f"[segin{i}]", f"[segout{i}]")
        chains.append("".join(f"[segout{i}]" for i in range(len(segments))) + f"concat=n={len(segments)}:v=1:a=0[framed]")
    last = "[framed]"
    if has_captions:
        chains.append(f"{last}ass=filename=captions.ass:fontsdir={filter_path(config.FONTS_DIR)}[capt]")
        last = "[capt]"
    chains.append(f"{last}format=yuv420p[vout]")
    return ";".join(chains)


def measure_loudness(src: Path, start: float, duration: float, cancel: proc.CancelToken) -> Optional[dict]:
    """First loudness pass: how loud the clip's sound is now."""
    t = ffmpeg.tools()
    cmd = [t.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "info", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
           "-i", str(src), "-map", "0:a:0", "-vn", "-af", f"{config.LOUDNORM}:print_format=json", "-f", "null", "-"]
    res = proc.run(cmd, cancel=cancel, timeout=600, keep_lines=400)
    if res.returncode != 0:
        log.warning("loudness measurement failed: %s", res.stderr[-500:])
        return None
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        if float(data["input_i"]) < -70:  # silence: nothing to normalise
            return None
        return data
    except (ValueError, KeyError):
        return None


def audio_filter(measured: Optional[dict]) -> str:
    if not measured:
        return "aresample=48000"
    return (f"{config.LOUDNORM}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
            f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
            f"offset={measured['target_offset']}:linear=true:print_format=none,aresample=48000")


def _encoder_args(use_hw: bool) -> list[str]:
    if use_hw:
        enc = ffmpeg.hardware_encoder()
        if enc:
            return ffmpeg.hw_quality_args(enc)
    return ["-c:v", "libx264", "-preset", "medium", "-crf", str(config.CRF), "-profile:v", "high"]


def render_clip(src: Path, media: MediaInfo, temp: Path, start: float, end: float, out_w: int, out_h: int,
                plan: CropPlan, has_captions: bool, cancel: proc.CancelToken = proc.NEVER,
                on_progress: Optional[Callable[[float], None]] = None) -> Path:
    duration = max(0.1, min(end, media.duration) - start)
    out = temp / "clip.mp4"
    graph = build_video_graph(media, plan, out_w, out_h, temp, has_captions, duration)
    measured = measure_loudness(src, start, duration, cancel) if media.has_audio else None
    report = on_progress or (lambda f: None)
    report(0.05)

    inputs = ["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src)]
    if media.has_audio:
        audio_map = ["-map", "0:a:0", "-af", audio_filter(measured)]
    else:
        inputs += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        audio_map = ["-map", "1:a:0"]
    color = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"] if media.is_hdr else []
    common_tail = [*audio_map, "-c:a", "aac", "-b:a", config.AUDIO_BITRATE, "-ar", "48000", "-ac", "2",
                   "-pix_fmt", "yuv420p", *color, "-t", f"{duration:.3f}", "-map_metadata", "-1",
                   "-movflags", "+faststart", str(out)]
    use_hw = bool(db.get_setting("hardware_encoder"))
    attempts = [True, False] if use_hw and ffmpeg.hardware_encoder() else [False]
    last_error: Optional[Exception] = None
    for hw in attempts:
        args = [*inputs, "-filter_complex", graph, "-map", "[vout]", *_encoder_args(hw), *common_tail]
        try:
            ffmpeg.run_ffmpeg(args, cwd=temp, cancel=cancel, duration=duration,
                              on_progress=lambda f: report(0.05 + 0.95 * f))
            if out.exists() and out.stat().st_size > 0:
                return out
        except ffmpeg.FFmpegError as exc:
            last_error = exc
            log.warning("render attempt (hardware=%s) failed: %s", hw, exc)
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
