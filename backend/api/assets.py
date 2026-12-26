"""Imported pictures, fonts, music and sounds, the bundled fonts' measurements, the emoji pictures and the
built-in sound effects."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from backend import config, db
from backend.api.common import fail, get_project_row
from backend.models import Out
from backend.services import assets, emoji, fonts, sounds

router = APIRouter(prefix="/api", tags=["assets"])

FONT_TYPES = {".ttf": "font/ttf", ".otf": "font/otf"}
AUDIO_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac"}
Kind = Literal["image", "font", "audio"]
AnyKind = Literal["image", "font", "audio", "video"]
WHAT = {"image": "picture", "font": "font", "audio": "sound file"}
LIMIT = {"image": assets.MAX_IMAGE_BYTES, "font": assets.MAX_FONT_BYTES, "audio": assets.MAX_AUDIO_BYTES}
METRICS_FULL_LIMIT = 4000  # fonts with more letters than this send only the ones asked for


class AssetOut(Out):
    id: int
    kind: AnyKind
    name: str
    size_bytes: int
    url: str
    license_note: str
    created_at: float
    width: int = 0  # pictures
    height: int = 0
    transparent: bool = False
    family: str = ""  # fonts: the name the video uses
    duration: float = 0.0  # music, sounds and videos, seconds
    bpm: float = 0.0  # music with a steady beat; 0 when none was found
    has_audio: bool = False  # videos: whether they have sound
    used_by: list[int] = []  # clips whose edit uses it (filled when deleting is refused)


class SoundOut(Out):
    """What the timeline draws for a music or sound file: its waveform and beats."""

    duration: float
    step: float  # seconds between waveform peaks
    peaks: list[float]
    beats: list[float]  # seconds into the file


class BuiltinSound(Out):
    name: str  # the document's asset name is "sound:" + this
    label: str
    description: str
    duration: float
    url: str
    step: float
    peaks: list[float]


class FontMetricsOut(Out):
    """What the preview needs to wrap text exactly as the export does."""

    family: str
    file: str
    url: str
    units_per_em: int
    default_advance: int
    em_scale: float
    ascent: float
    advances: dict[str, int]  # code point (decimal) -> advance in font units
    complete: bool  # False: only the letters asked for are here; ask again for others


def _out(s: assets.Stored) -> AssetOut:
    return AssetOut(id=s.id, kind=s.kind, name=s.name, size_bytes=s.size_bytes, url=f"/api/assets/{s.id}/file",  # type: ignore[arg-type]
                    license_note=s.license_note, created_at=s.created_at, width=s.width, height=s.height,
                    transparent=s.transparent, family=s.family, duration=s.duration, bpm=s.bpm, has_audio=s.has_audio)


@router.post("/assets", response_model=AssetOut)
async def import_asset(
    request: Request,
    project_id: int = Query(...),
    kind: Kind = Query(...),
    filename: str = Query(..., max_length=300),
) -> AssetOut:
    """Import a picture, a font, or a music or sound file into a project (the raw file as the request body)."""
    limit, what = LIMIT[kind], WHAT[kind]
    if int(request.headers.get("content-length") or 0) > limit:
        raise fail("too_big", status=413, message=f"The limit for a {what} is {limit // 1024**2} MB.")
    with db.db() as conn:
        project = get_project_row(conn, project_id)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise fail("too_big", status=413, message=f"The limit for a {what} is {limit // 1024**2} MB.")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise fail("bad_asset", message=f"The {what} file is empty.")
    def keep() -> AssetOut:
        with db.db() as conn:
            return _out(assets.add(conn, project, kind, filename, data))

    try:
        # Off the event loop: a song is read all the way through for its beats and waveform.
        return await run_in_threadpool(keep)
    except assets.AssetError as exc:
        reason = str(exc)
        raise fail("bad_asset", message=reason[:1].upper() + reason[1:] + ".")


@router.post("/assets/video", response_model=AssetOut)
async def import_video(request: Request, project_id: int = Query(...), filename: str = Query(..., max_length=300)) -> AssetOut:
    """Import a video into a project, for an inset or as more pieces of the edit (the raw file as the request
    body, written straight to disk). It is checked, and given a light copy the editor plays."""
    import uuid
    from pathlib import Path

    from backend.services import storage

    limit = assets.MAX_VIDEO_BYTES
    too_big = f"The limit for a video is {limit // 1024**3} GB."
    if Path(filename).suffix.lower() not in assets.VIDEO_EXT:
        raise fail("bad_asset", message="Import an MP4, MOV, MKV, WebM or M4V video.")
    declared = int(request.headers.get("content-length") or 0)
    if declared > limit:
        raise fail("too_big", status=413, message=too_big)
    if declared and storage.free_bytes() < declared * 1.5:
        from backend.errors import disk_full
        from backend.api.common import fail_with

        raise fail_with(disk_full(int(declared * 1.5), storage.free_bytes()))
    with db.db() as conn:
        project = get_project_row(conn, project_id)
    temp = assets.folder(project) / f".import-{uuid.uuid4().hex}{Path(filename).suffix.lower()}.part"
    size = 0
    try:
        with open(temp, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise fail("too_big", status=413, message=too_big)
                f.write(chunk)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    if size == 0:
        temp.unlink(missing_ok=True)
        raise fail("bad_asset", message="The video file is empty.")

    def keep() -> AssetOut:
        with db.db() as conn:
            return _out(assets.add_video(conn, project, filename, temp))

    try:
        # Off the event loop: the light copy takes a while for a long video.
        return await run_in_threadpool(keep)
    except assets.AssetError as exc:
        reason = str(exc)
        raise fail("bad_asset", message=reason[:1].upper() + reason[1:] + ".")


@router.post("/assets/{asset_id}/still", response_model=AssetOut)
async def still_video(asset_id: int) -> AssetOut:
    """A picture made into a video of it standing still (20 seconds, to trim), to use as a piece of the edit."""
    def make() -> AssetOut:
        with db.db() as conn:
            s = assets.get(conn, asset_id)
            if s is None:
                raise fail("unexpected", status=404, message="That picture isn't in this project any more.")
            row = conn.execute("SELECT project_id FROM assets WHERE id=?", (asset_id,)).fetchone()
            project = get_project_row(conn, row["project_id"])
            return _out(assets.still_video(conn, project, s))

    try:
        return await run_in_threadpool(make)
    except assets.AssetError as exc:
        reason = str(exc)
        raise fail("bad_asset", message=reason[:1].upper() + reason[1:] + ".")


@router.get("/assets", response_model=list[AssetOut])
def list_assets(project_id: int, kind: Optional[AnyKind] = None) -> list[AssetOut]:
    with db.db() as conn:
        get_project_row(conn, project_id)
        return [_out(s) for s in assets.listing(conn, project_id, kind)]


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int) -> FileResponse:
    with db.db() as conn:
        s = assets.get(conn, asset_id)
    if s is None:
        raise fail("unexpected", status=404, message="That file isn't there any more.")
    if s.kind == "video":  # the browser plays the light copy
        copy = assets.preview_of(s.path)
        if not copy.is_file():
            raise fail("unexpected", status=404, message="That file isn't there any more.")
        return FileResponse(copy, media_type="video/mp4", headers={"Cache-Control": "private, max-age=31536000, immutable"})
    suffix = s.path.suffix.lower()
    media_type = "image/png" if s.kind == "image" else AUDIO_TYPES.get(suffix, "application/octet-stream") if s.kind == "audio" \
        else FONT_TYPES.get(suffix, "font/ttf")
    return FileResponse(s.path, media_type=media_type, headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/assets/{asset_id}/sound", response_model=SoundOut)
def asset_sound(asset_id: int) -> SoundOut:
    """A music or sound file's waveform and beats, worked out when it was imported."""
    import json

    with db.db() as conn:
        s = assets.get(conn, asset_id)
    if s is None or s.kind != "audio":
        raise fail("unexpected", status=404, message="That sound isn't there any more.")
    try:
        info = json.loads(assets.sidecar(s.path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    return SoundOut(duration=s.duration, step=float(info.get("step", 0.05)), peaks=info.get("peaks", []), beats=info.get("beats", []))


@router.get("/sounds", response_model=list[BuiltinSound])
def builtin_sounds() -> list[BuiltinSound]:
    """The built-in sound effects (made on first run; see services/sounds.py)."""
    import numpy as np

    sounds.ensure()
    out = []
    for name, (label, description) in sounds.SOUNDS.items():
        x = sounds.make(name)
        block = int(sounds.RATE * 0.02)
        n = max(1, len(x) // block)
        peaks = np.abs(x[: n * block]).reshape(n, block).max(axis=1).round(3).tolist()
        out.append(BuiltinSound(name=name, label=label, description=description, duration=round(sounds.length(name), 3),
                                url=f"/api/sounds/{name}.wav", step=0.02, peaks=peaks))
    return out


@router.get("/sounds/{name}.wav")
def builtin_sound_file(name: str) -> FileResponse:
    if name not in sounds.SOUNDS:
        raise fail("unexpected", status=404, message="There's no built-in sound by that name.")
    sounds.ensure()
    return FileResponse(sounds.path_of(name), media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/assets/{asset_id}", response_model=Optional[AssetOut])
def delete_asset(asset_id: int, force: bool = False) -> Optional[AssetOut]:
    """Remove an imported file. If a saved edit uses it, nothing is removed and the clips are listed, unless
    `force` is set (those edits then show the file as missing)."""
    with db.db() as conn:
        s = assets.get(conn, asset_id)
        if s is None:
            raise fail("unexpected", status=404, message="That file isn't there any more.")
        used = assets.users(conn, asset_id)
        if used and not force:
            out = _out(s)
            out.used_by = used
            return out
        assets.remove(conn, s)
    return None


def _metrics(font: fonts.FontChoice, url: str, chars: Optional[str]) -> FontMetricsOut:
    m = fonts.metrics(font)
    if chars is not None:
        cps = {ord(c) for c in chars[:2000]}
        adv = {str(cp): m.advance(chr(cp)) for cp in cps}
        complete = False
    elif len(m.cmap) <= METRICS_FULL_LIMIT:
        adv = {str(cp): m.advance(chr(cp)) for cp in m.cmap}
        complete = True
    else:
        adv = {str(cp): m.advance(chr(cp)) for cp in m.cmap if cp < 0x250 or 0x2000 <= cp < 0x2070}
        complete = False
    return FontMetricsOut(family=font.family, file=font.file, url=url, units_per_em=m.units_per_em,
                          default_advance=m.default_advance, em_scale=round(m.em_scale, 6), ascent=round(m.ascent_share, 6),
                          advances=adv, complete=complete)


@router.get("/fonts/{file}/metrics", response_model=FontMetricsOut)
def font_metrics(file: str, chars: Optional[str] = Query(None, max_length=2000)) -> FontMetricsOut:
    """Measurements of a bundled font (a video font, a caption font or one of the fonts for other scripts)."""
    known = {f.file: f for f in fonts.VIDEO_FONTS.values()}
    choice: Optional[fonts.FontChoice] = None
    if file in known:
        v = known[file]
        choice = fonts.FontChoice(v.family, v.file, v.bold)
    else:
        for family, f, _bold in fonts.LATIN_FONTS.values():
            if f == file:
                choice = fonts.FontChoice(family, f, _bold)
        for _lo, _hi, family, f in fonts.SCRIPT_FONTS:
            if f == file:
                choice = fonts.FontChoice(family, f, True)
    if choice is None or not (config.FONTS_DIR / file).is_file():
        raise fail("unexpected", status=404, message="There's no such font.")
    return _metrics(choice, f"/fonts/{file}", chars)


@router.get("/assets/{asset_id}/metrics", response_model=FontMetricsOut)
def asset_font_metrics(asset_id: int, chars: Optional[str] = Query(None, max_length=2000)) -> FontMetricsOut:
    with db.db() as conn:
        s = assets.get(conn, asset_id)
    if s is None or s.kind != "font":
        raise fail("unexpected", status=404, message="That font isn't there any more.")
    return _metrics(fonts.FontChoice(s.family, s.path.name, False, folder=s.path.parent), f"/api/assets/{s.id}/file", chars)


@router.get("/emoji/{cp}.webp")
def emoji_file(cp: str) -> FileResponse:
    path = emoji.file_for_cp(cp)
    if path is None:
        raise fail("unexpected", status=404, message="There's no such emoji.")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})
