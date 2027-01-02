"""The file each platform gets, what is measured about it, and the automatic fixes (brief section 8).

A platform gets the clip as exported, with the logo and swear word settings for that platform. Two platforms whose
settings are the same share one file (the "recipe"), and the clip's own newest export is used as it is when it
already matches, so nothing is encoded again unless a platform needs something different.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from backend import config, db
from backend.pipeline import exports
from backend.services import ffmpeg, proc
from backend.timeline.document import TimelineDoc

log = logging.getLogger(__name__)

LOUDNESS_TARGET = -14.0  # LUFS: what ClipMaker's exports aim for (config.LOUDNORM)
LOUDNESS_RANGE = 2.0  # "near the target"
FRAME_SAMPLES = (0.1, 0.3, 0.5, 0.7, 0.9)
BLANK_LUMA = 0.04  # a first frame darker than this (or all one colour) looks blank


# --- which file --------------------------------------------------------------------------------------------------

def recipe(doc: TimelineDoc, platform: Optional[str]) -> tuple[str, dict]:
    """A fingerprint of everything that changes the file for `platform` (None: a download), and the export params."""
    from backend.pipeline import clean, watermark

    logo = watermark.for_export(None, platform)
    choice = clean.choice_for(doc, platform).model_dump()
    key = hashlib.sha256(json.dumps([doc.model_dump_json(by_alias=True), logo, choice], sort_keys=True).encode()).hexdigest()
    return key, ({"watermark": logo} if logo else {})


def find_file(conn, clip_id: int, doc: TimelineDoc, platform: str) -> Optional[dict]:
    """A finished export this platform can use as it is: one made for a platform with the same settings, or the
    clip's own newest export when it is exactly this edit with the download settings."""
    key, _ = recipe(doc, platform)
    for row in conn.execute("SELECT * FROM exports WHERE clip_id=? AND kind='post' AND status IN ('done','queued','running')"
                            " ORDER BY id DESC", (clip_id,)):
        r = dict(row)
        if db.loads(r["params"], {}).get("recipe") == key and (r["status"] != "done" or (r["path"] and Path(r["path"]).exists())):
            return r
    if recipe(doc, None)[0] == key:
        row = conn.execute("SELECT * FROM exports WHERE clip_id=? AND kind='export' AND status='done'"
                           " ORDER BY version DESC LIMIT 1", (clip_id,)).fetchone()
        if row:
            r = dict(row)
            same = (r["document"] == doc.model_dump_json(by_alias=True) and r["preset"] in (exports.OWN, None)
                    and r["fps"] == "source" and r["quality"] in ("standard", "high")
                    and db.loads(r["params"], {}).get("watermark") == recipe(doc, None)[1].get("watermark"))
            if same and r["path"] and Path(r["path"]).exists():
                return r
    return None


def request_file(conn, clip_id: int, doc: TimelineDoc, platform: str) -> int:
    """The export id of the file for this platform: one that can be used as it is, or a new one (queued)."""
    found = find_file(conn, clip_id, doc, platform)
    if found:
        return int(found["id"])
    key, params = recipe(doc, platform)
    return exports.request(conn, clip_id, "post", doc, exports.OWN, "standard", "source",
                           params={"platform": platform, "recipe": key, **params})


# --- measuring -----------------------------------------------------------------------------------------------------

@dataclass
class Measured:
    """What pre-flight needs to know about a file. Measured once per file and kept with the post."""
    path: str
    size_bytes: int
    duration: float
    width: int
    height: int
    fps: float
    vfr: bool
    bitrate: int  # bits per second, the whole file
    vcodec: str
    pix_fmt: str
    hdr: bool
    has_audio: bool
    loudness: Optional[float]  # integrated LUFS; None: silent or couldn't be measured
    first_frame_luma: Optional[float]  # 0..1 average; None: couldn't be read
    first_frame_flat: bool  # all one colour
    file_hash: str
    frame_hash: str
    extra: dict = field(default_factory=dict)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _frame(path: Path, t: float, w: int, h: int) -> Optional[bytes]:
    try:
        raw = ffmpeg.read_raw(["-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1", "-vf",
                               f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"], timeout=60)
    except (ffmpeg.FFmpegError, OSError):
        return None
    return raw if len(raw) >= w * h else None


def dhash(gray9x8: bytes) -> str:
    """A 64-bit difference hash of a 9 x 8 grey picture: each bit says whether a pixel is brighter than the next."""
    bits = 0
    for y in range(8):
        row = gray9x8[y * 9:(y + 1) * 9]
        for x in range(8):
            bits = (bits << 1) | (1 if row[x] > row[x + 1] else 0)
    return f"{bits:016x}"


def frame_hash(path: Path, duration: float) -> str:
    """Difference hashes of five frames spread over the clip, to spot the same video encoded again."""
    out = []
    for f in FRAME_SAMPLES:
        raw = _frame(path, duration * f, 9, 8)
        out.append(dhash(raw) if raw else "-")
    return " ".join(out)


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def loudness(path: Path) -> Optional[float]:
    t = ffmpeg.tools()
    res = proc.run([t.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "info", "-i", str(path), "-vn", "-af",
                    "loudnorm=print_format=json", "-f", "null", "-"], timeout=600, keep_lines=400)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr or "", re.S)
    if res.returncode != 0 or not m:
        return None
    try:
        v = float(json.loads(m.group(0))["input_i"])
    except (ValueError, KeyError):
        return None
    return None if v < -70 else round(v, 1)


def measure(path: Path) -> Measured:
    from backend.pipeline import probe

    info = probe.probe(path)
    data = ffmpeg.probe_json(path)
    bitrate = int((data.get("format") or {}).get("bit_rate") or 0) or int(info.size_bytes * 8 / max(info.duration, 0.1))
    first = _frame(path, 0.0, 32, 18)
    luma = round(sum(first) / len(first) / 255, 3) if first else None
    flat = bool(first) and (max(first) - min(first)) <= 6
    return Measured(
        path=str(path), size_bytes=path.stat().st_size, duration=info.duration, width=info.width, height=info.height,
        fps=info.fps, vfr=info.vfr, bitrate=bitrate, vcodec=info.vcodec, pix_fmt=info.pix_fmt, hdr=info.is_hdr,
        has_audio=info.has_audio, loudness=loudness(path) if info.has_audio else None, first_frame_luma=luma,
        first_frame_flat=flat, file_hash=sha256_file(path), frame_hash=frame_hash(path, info.duration))


# --- the clip's words (for the near-duplicate check) -------------------------------------------------------------

def words_of(conn, clip: dict, doc: TimelineDoc) -> str:
    from backend.api.common import cached_transcript, get_project_row
    from backend.services import storage
    from backend.timeline import compiler

    try:
        transcript = cached_transcript(storage.project_dir(get_project_row(conn, clip["project_id"])))
    except Exception:
        return ""
    if transcript is None:
        return ""
    heard, _ = compiler.timeline_words(doc, transcript, "src")
    return " ".join(w.text for w in heard.words)


def normalise_words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.lower())


def similarity(a: str, b: str) -> float:
    """How alike two clips' words are: the share of three-word runs they have in common (0 to 1)."""
    wa, wb = normalise_words(a), normalise_words(b)
    if not wa or not wb:
        return 0.0
    if len(wa) < 8 or len(wb) < 8:
        return 1.0 if wa == wb else 0.0
    ga = {tuple(wa[i:i + 3]) for i in range(len(wa) - 2)}
    gb = {tuple(wb[i:i + 3]) for i in range(len(wb) - 2)}
    return len(ga & gb) / max(1, min(len(ga), len(gb)))


# --- fixes -------------------------------------------------------------------------------------------------------

FIXES = ("fps", "size", "bitrate", "sdr", "loudness", "first_frame")


def fix_file(src: Path, dst: Path, fixes: set[str], limits: dict, m: Measured,
             cancel: proc.CancelToken = proc.NEVER, on_progress=None) -> None:
    """Encode the file again with what the platform needs: a frame rate in range, a size within limits, a lower
    bitrate, normal (SDR) colours, the loudness target, or without a blank start."""
    from backend.pipeline import probe

    vf: list[str] = []
    args: list[str] = []
    start = 0.0
    if "first_frame" in fixes:
        start = first_visible(src, m.duration)
    if "sdr" in fixes and m.hdr:
        tm = probe.tonemap_filter()
        if tm:
            vf.append(tm)
    if "size" in fixes:
        max_w = (limits.get("max_width") or {}).get("value") or 100000
        max_h = (limits.get("max_height") or {}).get("value") or 100000
        min_w = (limits.get("min_width") or {}).get("value") or 0
        min_h = (limits.get("min_height") or {}).get("value") or 0
        k = min(max_w / m.width, max_h / m.height, 1.0)
        k = max(k, min_w / m.width if min_w else 0, min_h / m.height if min_h else 0)
        w, h = exports.even(m.width * k), exports.even(m.height * k)
        vf.append(f"scale={w}:{h}:flags=lanczos")
    fps = None
    if "fps" in fixes:
        lo = (limits.get("min_fps") or {}).get("value") or 0
        hi = (limits.get("max_fps") or {}).get("value") or 240
        fps = 30 if lo <= 30 <= hi else max(lo, min(hi, round(m.fps)))
        vf.append(f"fps={fps}")
    vf.append("format=yuv420p")
    max_rate = (limits.get("max_bitrate") or {}).get("value")
    if "bitrate" in fixes:
        max_bytes = (limits.get("max_bytes") or {}).get("value")
        target = max_rate or 8_000_000
        if max_bytes:
            target = min(target, int(max_bytes * 8 * 0.9 / max(m.duration, 1)) - 192_000)
        target = max(300_000, int(target * 0.85) - (160_000 if m.has_audio else 0))  # room for the sound
        args += ["-c:v", "libx264", "-preset", "medium", "-b:v", str(target), "-maxrate", str(target),
                 "-bufsize", str(target), "-profile:v", "high"]
    else:
        args += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high"]
        if max_rate:
            args += ["-maxrate", str(int(max_rate * 0.9)), "-bufsize", str(int(max_rate * 1.8))]
    if m.has_audio:
        af = [config.LOUDNORM] if "loudness" in fixes else []
        args += (["-af", ",".join(af)] if af else []) + ["-c:a", "aac", "-b:a", "128k", "-ar", "48000"]
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    ffmpeg.run_ffmpeg(["-ss", f"{start:.3f}", "-i", str(src), "-vf", ",".join(vf), *args, "-movflags", "+faststart",
                       "-map_metadata", "-1", str(tmp)], cancel=cancel, duration=max(0.1, m.duration - start),
                      on_progress=on_progress)
    tmp.replace(dst)


def first_visible(path: Path, duration: float) -> float:
    """Where the picture first stops being blank (at most the first second)."""
    t = 0.0
    step = 1 / 15
    while t < min(1.0, duration - 0.5):
        raw = _frame(path, t, 32, 18)
        if raw and sum(raw) / len(raw) / 255 > BLANK_LUMA and max(raw) - min(raw) > 6:
            return round(t, 3)
        t += step
    return 0.0
