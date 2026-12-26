"""Imported pictures and fonts, the bundled fonts' measurements, and the emoji pictures."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse

from backend import config, db
from backend.api.common import fail, get_project_row
from backend.models import Out
from backend.services import assets, emoji, fonts

router = APIRouter(prefix="/api", tags=["assets"])

FONT_TYPES = {".ttf": "font/ttf", ".otf": "font/otf"}
METRICS_FULL_LIMIT = 4000  # fonts with more letters than this send only the ones asked for


class AssetOut(Out):
    id: int
    kind: Literal["image", "font"]
    name: str
    size_bytes: int
    url: str
    license_note: str
    created_at: float
    width: int = 0  # pictures
    height: int = 0
    transparent: bool = False
    family: str = ""  # fonts: the name the video uses
    used_by: list[int] = []  # clips whose edit uses it (filled when deleting is refused)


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
                    transparent=s.transparent, family=s.family)


@router.post("/assets", response_model=AssetOut)
async def import_asset(
    request: Request,
    project_id: int = Query(...),
    kind: Literal["image", "font"] = Query(...),
    filename: str = Query(..., max_length=300),
) -> AssetOut:
    """Import a picture or a font into a project (the raw file as the request body)."""
    limit = assets.MAX_IMAGE_BYTES if kind == "image" else assets.MAX_FONT_BYTES
    what = "picture" if kind == "image" else "font"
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
    try:
        with db.db() as conn:
            return _out(assets.add(conn, project, kind, filename, data))
    except assets.AssetError as exc:
        reason = str(exc)
        raise fail("bad_asset", message=reason[:1].upper() + reason[1:] + ".")


@router.get("/assets", response_model=list[AssetOut])
def list_assets(project_id: int, kind: Optional[Literal["image", "font"]] = None) -> list[AssetOut]:
    with db.db() as conn:
        get_project_row(conn, project_id)
        return [_out(s) for s in assets.listing(conn, project_id, kind)]


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int) -> FileResponse:
    with db.db() as conn:
        s = assets.get(conn, asset_id)
    if s is None:
        raise fail("unexpected", status=404, message="That file isn't there any more.")
    media_type = "image/png" if s.kind == "image" else FONT_TYPES.get(s.path.suffix.lower(), "font/ttf")
    return FileResponse(s.path, media_type=media_type, headers={"Cache-Control": "private, max-age=31536000, immutable"})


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
