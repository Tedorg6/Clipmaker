"""Pictures, fonts, music and sounds the user imports: checked, stored in the project's assets folder, and found
again at export.

Every file is checked before it is kept. A picture must really be a PNG, JPEG or WebP (by its first bytes, not
its name), no bigger than 8192 pixels a side, and must decode; it is then written again as a plain PNG, which
keeps transparency and drops everything else in the file (camera details, location, comments). A font is read
with the careful parser in fonts.py and kept as it is; a broken one is refused with the reason. Music and sounds
must be MP3, WAV, M4A or AAC (by their first bytes), sound only, at most 20 minutes, and must decode all the way
through (that is also when their beats and waveform are worked out).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from backend import db
from backend.services import fonts, storage

MAX_IMAGE_BYTES = 25 * 1024**2
MAX_IMAGE_SIDE = 8192
MAX_IMAGE_PIXELS = 40_000_000
MAX_FONT_BYTES = fonts.MAX_FONT_BYTES
FONT_NOTE = "Imported by you. Use fonts whose license allows them in videos you publish."
IMAGE_NOTE = "Imported by you. Use pictures you own or have permission to use."
AUDIO_NOTE = "Imported by you. You need the rights to the music and sounds you use."
MAX_AUDIO_BYTES = 150 * 1024**2
MAX_AUDIO_SECONDS = 20 * 60
AUDIO_EXT = {"mp3": ".mp3", "aac": ".aac", "wav": ".wav", "m4a": ".m4a"}
VIDEO_NOTE = "Imported by you. Use videos you own or have permission to use."
MAX_VIDEO_BYTES = 4 * 1024**3
MAX_VIDEO_SECONDS = 10 * 60
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


class AssetError(ValueError):
    """A file that can't be used, with the reason in plain words."""


# --- pictures ------------------------------------------------------------------------------------------

def sniff_image(data: bytes) -> Optional[str]:
    """png, jpeg or webp, from the file's first bytes; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def image_size(data: bytes, kind: str) -> tuple[int, int]:
    """Width and height from the file's header, read before decoding so a huge picture is refused cheaply."""
    try:
        if kind == "png":
            if data[12:16] != b"IHDR":
                raise AssetError("the picture is damaged")
            return struct.unpack(">II", data[16:24])
        if kind == "webp":
            chunk = data[12:16]
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = int.from_bytes(data[21:25], "little")
                return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
            if chunk == b"VP8X":
                return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
            raise AssetError("the picture is damaged")
        # JPEG: walk the markers to the frame header.
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                raise AssetError("the picture is damaged")
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            i += 2 + length
        raise AssetError("the picture is damaged")
    except struct.error:
        raise AssetError("the picture is damaged") from None


def clean_image(data: bytes) -> tuple[bytes, int, int, bool]:
    """Check a picture and write it again as a PNG. Returns the PNG, its size and whether it has transparency."""
    if len(data) > MAX_IMAGE_BYTES:
        raise AssetError("the picture is too big (the limit is 25 MB)")
    kind = sniff_image(data)
    if kind is None:
        raise AssetError("that isn't a PNG, JPEG or WebP picture")
    w, h = image_size(data, kind)
    if w < 1 or h < 1:
        raise AssetError("the picture is damaged")
    if w > MAX_IMAGE_SIDE or h > MAX_IMAGE_SIDE or w * h > MAX_IMAGE_PIXELS:
        raise AssetError(f"the picture is too large ({w} x {h}); the limit is {MAX_IMAGE_SIDE} pixels a side")
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.size == 0:
        raise AssetError("the picture is damaged")
    if img.shape[0] != h or img.shape[1] != w:
        h, w = img.shape[:2]
    if img.dtype != np.uint8:
        img = (img / 257).astype(np.uint8) if img.dtype == np.uint16 else img.astype(np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.shape[2] == 2:
        gray, alpha = img[:, :, 0], img[:, :, 1]
        img = cv2.merge([gray, gray, gray, alpha])
    alpha = img.shape[2] == 4 and bool((img[:, :, 3] < 255).any())
    if img.shape[2] == 4 and not alpha:
        img = img[:, :, :3]
    ok, png = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise AssetError("the picture couldn't be saved")
    return png.tobytes(), w, h, alpha


# --- fonts ---------------------------------------------------------------------------------------------

def check_font(data: bytes) -> fonts._Metrics:
    try:
        m = fonts.parse_font(data)
    except fonts.FontError as exc:
        raise AssetError(str(exc)) from None
    if not m.family:
        raise AssetError("the font has no name inside it, so it can't be used in a video")
    if len(m.cmap) < 20:
        raise AssetError("the font has almost no letters in it")
    return m


# --- music and sounds -----------------------------------------------------------------------------------

def sniff_audio(data: bytes) -> Optional[str]:
    """mp3, aac, wav or m4a, from the file's first bytes; None for anything else."""
    if len(data) < 12:
        return None
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[4:8] == b"ftyp":
        return "m4a"
    if data[:3] == b"ID3":
        return "mp3"
    if data[0] == 0xFF and (data[1] & 0xF6) == 0xF0:  # ADTS: sync, layer 00
        return "aac"
    if data[0] == 0xFF and (data[1] & 0xE0) == 0xE0 and (data[1] & 0x06) != 0:  # MPEG audio frame: sync, layer set
        return "mp3"
    return None


def check_audio(path: Path) -> dict:
    """Read a stored music or sound file all the way through. Returns its length, beats and waveform."""
    from backend.pipeline import probe
    from backend.services import beats, ffmpeg

    try:
        info = probe.probe(path)
    except Exception:
        raise AssetError("the sound file is damaged") from None
    if info.has_video:
        raise AssetError("that's a video; import its sound as an MP3, WAV, M4A or AAC file")
    if not info.has_audio or info.duration < 0.05:
        raise AssetError("there's no sound in that file")
    if info.duration > MAX_AUDIO_SECONDS:
        raise AssetError(f"the sound is too long ({info.duration / 60:.0f} minutes); the limit is 20 minutes")
    try:
        found = beats.detect(path, ffmpeg.tools().ffmpeg)
        db_levels, peaks = probe.audio_levels(path)
    except Exception:
        raise AssetError("the sound file is damaged") from None
    return {"duration": round(info.duration, 3), "bpm": found.bpm, "beats": found.times, "step": probe.LEVEL_STEP, "peaks": peaks}


def check_video(path: Path) -> dict:
    """Read an imported video's header: it must have a picture and last between half a second and 10 minutes."""
    from backend.pipeline import probe

    try:
        info = probe.probe(path)
    except Exception:
        raise AssetError("that file isn't a video this app can read") from None
    if not info.has_video or info.width < 16 or info.height < 16:
        raise AssetError("there's no picture in that file")
    if info.duration < 0.5:
        raise AssetError("the video is too short (under half a second)")
    if info.duration > MAX_VIDEO_SECONDS:
        raise AssetError(f"the video is too long ({info.duration / 60:.0f} minutes); the limit is 10 minutes")
    return {"duration": round(info.duration, 3), "width": info.width, "height": info.height, "has_audio": info.has_audio,
            "info": info}


def preview_of(path: Path) -> Path:
    """The light copy of an imported video that the editor plays (the export uses the file itself)."""
    return path.with_name(path.stem + ".preview.mp4")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def add_video(conn: sqlite3.Connection, project: dict, filename: str, temp: Path) -> Stored:
    """Keep an imported video that was streamed to `temp` (inside the project's assets folder): checked, given
    a light copy for the editor, and moved to its place. The same file twice gives the first one back."""
    from backend.pipeline import probe

    ext = Path(filename).suffix.lower()
    try:
        if ext not in VIDEO_EXT:
            raise AssetError("import an MP4, MOV, MKV, WebM or M4V video")
        meta = check_video(temp)
        info = meta.pop("info")
        digest = _sha256_file(temp)
        row = conn.execute("SELECT * FROM assets WHERE project_id=? AND kind='video' AND sha256=?", (project["id"], digest)).fetchone()
        if row is not None and Path(row["path"]).is_file():
            return stored(dict(row))
        stem = storage.safe_filename(Path(filename).stem or "video", 60) or "video"
        cur = conn.execute(
            "INSERT INTO assets(project_id, kind, name, path, size_bytes, sha256, source, license_note, created_at)"
            " VALUES(?, 'video', ?, '', ?, ?, 'import', ?, ?)",
            (project["id"], (Path(filename).stem or "video")[:120], temp.stat().st_size, digest,
             json.dumps({"note": VIDEO_NOTE, **meta}), db.now()),
        )
        aid = int(cur.lastrowid)
        path = folder(project) / f"{aid}-{stem}{ext}"
        temp.replace(path)
        try:
            probe.make_preview(path, preview_of(path), info)
        except Exception:
            path.unlink(missing_ok=True)
            preview_of(path).unlink(missing_ok=True)
            conn.execute("DELETE FROM assets WHERE id=?", (aid,))
            raise AssetError("the video couldn't be read all the way through") from None
        conn.execute("UPDATE assets SET path=? WHERE id=?", (str(path), aid))
        return stored(dict(conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()))
    finally:
        temp.unlink(missing_ok=True)


STILL_SECONDS = 20.0  # a picture made into a piece of video can be trimmed to up to this long
STILL_LONG_SIDE = 2160


def still_video(conn: sqlite3.Connection, project: dict, image: "Stored") -> "Stored":
    """A picture from the project made into a video of it standing still, so it can be a piece of the edit like
    any other video. The same picture twice gives the first video back. Transparent parts become black."""
    from backend.services import ffmpeg

    if image.kind != "image":
        raise AssetError("only a picture can be made into a still video")
    temp = folder(project) / f".still-{image.id}-{os.getpid()}.mp4"
    side = STILL_LONG_SIDE
    vf = (f"scale=w='min(iw,{side})':h='min(ih,{side})':force_original_aspect_ratio=decrease,"
          "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p")
    args = ["-loop", "1", "-framerate", "30", "-i", str(image.path), "-t", f"{STILL_SECONDS:g}", "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-tune", "stillimage", "-r", "30", "-pix_fmt", "yuv420p",
            "-an", "-map_metadata", "-1", "-movflags", "+faststart", str(temp)]
    try:
        ffmpeg.run_ffmpeg(args, duration=STILL_SECONDS)
    except Exception:
        temp.unlink(missing_ok=True)
        raise AssetError("that picture couldn't be made into a video") from None
    return add_video(conn, project, f"{Path(image.name).stem or 'picture'} (still).mp4", temp)


# --- storage -------------------------------------------------------------------------------------------

@dataclass
class Stored:
    id: int
    kind: str
    name: str
    path: Path
    size_bytes: int
    license_note: str
    created_at: float
    width: int = 0
    height: int = 0
    transparent: bool = False
    family: str = ""
    duration: float = 0.0  # music, sounds and videos
    bpm: float = 0.0
    has_audio: bool = False  # videos


def folder(project: dict) -> Path:
    d = storage.project_dir(project) / "assets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def add(conn: sqlite3.Connection, project: dict, kind: str, filename: str, data: bytes) -> Stored:
    """Check and keep an imported picture or font. The same file twice gives the first one back."""
    stem = storage.safe_filename(Path(filename).stem or kind, 60) or kind
    meta: dict = {}
    if kind == "image":
        body, w, h, alpha = clean_image(data)
        ext, note = ".png", IMAGE_NOTE
        meta = {"width": w, "height": h, "transparent": alpha}
    elif kind == "font":
        m = check_font(data)
        body = data
        ext, note = (".otf" if data[:4] == b"OTTO" else ".ttf"), FONT_NOTE
        meta = {"family": m.family}
    elif kind == "audio":
        if len(data) > MAX_AUDIO_BYTES:
            raise AssetError("the sound file is too big (the limit is 150 MB)")
        found = sniff_audio(data)
        if found is None:
            raise AssetError("that isn't an MP3, WAV, M4A or AAC file")
        body, ext, note = data, AUDIO_EXT[found], AUDIO_NOTE
    else:
        raise AssetError("only pictures, fonts, music and sounds can be imported here")
    digest = hashlib.sha256(body).hexdigest()
    row = conn.execute("SELECT * FROM assets WHERE project_id=? AND kind=? AND sha256=?", (project["id"], kind, digest)).fetchone()
    if row is not None and Path(row["path"]).is_file():
        return stored(dict(row))
    cur = conn.execute(
        "INSERT INTO assets(project_id, kind, name, path, size_bytes, sha256, source, license_note, created_at)"
        " VALUES(?, ?, ?, '', ?, ?, 'import', ?, ?)",
        (project["id"], kind, (Path(filename).stem or kind)[:120], len(body), digest, json.dumps({"note": note, **meta}), db.now()),
    )
    aid = int(cur.lastrowid)
    path = folder(project) / f"{aid}-{stem}{ext}"
    path.write_bytes(body)
    if kind == "audio":
        try:
            info = check_audio(path)
        except AssetError:
            path.unlink(missing_ok=True)
            conn.execute("DELETE FROM assets WHERE id=?", (aid,))
            raise
        # The beats and the waveform sit beside the file; the row keeps the length and tempo.
        sidecar(path).write_text(json.dumps({"beats": info["beats"], "step": info["step"], "peaks": info["peaks"]},
                                            separators=(",", ":")), encoding="utf-8")
        conn.execute("UPDATE assets SET license_note=? WHERE id=?",
                     (json.dumps({"note": note, "duration": info["duration"], "bpm": info["bpm"]}), aid))
    conn.execute("UPDATE assets SET path=? WHERE id=?", (str(path), aid))
    return stored(dict(conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()))


def sidecar(path: Path) -> Path:
    """Where a music or sound file's beats and waveform are kept."""
    return path.with_name(path.name + ".json")


def stored(row: dict) -> Stored:
    meta = db.loads(row.get("license_note"), {}) or {}
    if not isinstance(meta, dict):
        meta = {"note": str(row.get("license_note") or "")}
    return Stored(id=row["id"], kind=row["kind"], name=row["name"], path=Path(row["path"]), size_bytes=row["size_bytes"],
                  license_note=meta.get("note", ""), created_at=row["created_at"], width=int(meta.get("width", 0)),
                  height=int(meta.get("height", 0)), transparent=bool(meta.get("transparent", False)), family=meta.get("family", ""),
                  duration=float(meta.get("duration", 0.0)), bpm=float(meta.get("bpm", 0.0)),
                  has_audio=bool(meta.get("has_audio", False)))


def get(conn: sqlite3.Connection, asset_id: int, project_id: Optional[int] = None) -> Optional[Stored]:
    row = conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
    if row is None or (project_id is not None and row["project_id"] not in (None, project_id)):
        return None
    s = stored(dict(row))
    proj = conn.execute("SELECT * FROM projects WHERE id=?", (row["project_id"],)).fetchone() if row["project_id"] else None
    root = storage.project_dir(dict(proj)) / "assets" if proj else None
    if root is None or not storage.is_inside(s.path.resolve(), root.resolve()) or not s.path.is_file():
        return None
    return s


def listing(conn: sqlite3.Connection, project_id: int, kind: Optional[str] = None) -> list[Stored]:
    q = "SELECT * FROM assets WHERE project_id=? AND source='import'" + (" AND kind=?" if kind else "") + " ORDER BY created_at DESC"
    rows = conn.execute(q, (project_id, kind) if kind else (project_id,)).fetchall()
    return [s for s in (get(conn, r["id"], project_id) for r in rows) if s is not None]


def users(conn: sqlite3.Connection, asset_id: int) -> list[int]:
    """Clips whose saved edit uses this asset."""
    out = []
    for row in conn.execute("SELECT clip_id, document FROM timelines"):
        doc = db.loads(row["document"], {}) or {}
        for a in (doc.get("assets") or {}).values():
            if isinstance(a, dict) and a.get("source") == "library" and a.get("libraryId") == asset_id:
                out.append(row["clip_id"])
                break
    return out


def remove(conn: sqlite3.Connection, s: Stored) -> None:
    conn.execute("DELETE FROM assets WHERE id=?", (s.id,))
    s.path.unlink(missing_ok=True)
    sidecar(s.path).unlink(missing_ok=True)
    if s.kind == "video":
        preview_of(s.path).unlink(missing_ok=True)


# --- at export and in the preview ----------------------------------------------------------------------

@dataclass
class Resolved:
    files: dict  # document asset key -> file (pictures, music and sounds)
    sizes: dict  # document asset key -> (width, height)
    fonts: dict  # document asset key -> FontChoice


def resolve(conn: sqlite3.Connection, doc, project_id: int) -> Resolved:
    """The files a document's imported pictures, fonts, music and sounds (and the built-in sounds) point to.
    Missing ones are left out: the export then names what's missing."""
    from backend.services import sounds

    out = Resolved({}, {}, {})
    for key, a in doc.assets.items():
        if a.source == "builtin" and a.kind == "audio" and a.name and a.name.startswith("sound:"):
            name = a.name.split(":", 1)[1]
            if name in sounds.SOUNDS:
                sounds.ensure()
                out.files[key] = sounds.path_of(name)
            continue
        if a.source != "library" or a.library_id is None or a.kind not in ("image", "font", "audio", "video"):
            continue
        s = get(conn, a.library_id, project_id)
        if s is None or s.kind != a.kind:
            continue
        if a.kind == "image":
            out.files[key] = s.path
            out.sizes[key] = (s.width, s.height)
        elif a.kind in ("audio", "video"):
            out.files[key] = s.path
        else:
            out.fonts[key] = fonts.FontChoice(s.family, s.path.name, False, folder=s.path.parent)
    return out
