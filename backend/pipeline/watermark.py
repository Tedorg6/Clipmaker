"""The brand kit's logo as a watermark on exported clips (third brief, 5.4).

Where it sits (one of nine places), how big (a share of the width), how see-through, and a safe margin from the
edges are settings; so is a switch per platform (off for TikTok by default: TikTok's sharing rules forbid logos and
watermarks on posted content) and one for plain downloads. The logo goes on at export, as a picture layer over the
whole clip; the saved edit doesn't change. ClipMaker never adds its own name or logo to a video."""

from __future__ import annotations

import math
from typing import Literal, Optional

from pydantic import BaseModel, Field

from backend.timeline.document import AssetRef, ImageItem, OverlayTrack, TimelineDoc, Transform

Position = Literal["top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right"]
POSITIONS: tuple[str, ...] = ("top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right")
PLATFORMS = ("youtube", "instagram", "facebook", "tiktok")
ITEM_ID = "watermark"
TRACK_ID = "watermark-track"


class PlatformSwitches(BaseModel):
    youtube: bool = True
    instagram: bool = True
    facebook: bool = True
    tiktok: bool = False  # TikTok's Content Sharing Guidelines forbid watermarks and logos on posted content


class Watermark(BaseModel):
    enabled: bool = False
    position: Position = "top-right"
    size: float = Field(0.16, ge=0.05, le=0.4)  # the logo's width as a share of the clip's width
    opacity: float = Field(0.85, ge=0.1, le=1.0)
    margin: float = Field(0.05, ge=0.0, le=0.2)  # from the edges, as a share of the clip's width
    downloads: bool = True  # on clips you download or export yourself
    platforms: PlatformSwitches = Field(default_factory=PlatformSwitches)


def load(raw: object) -> Watermark:
    try:
        return Watermark.model_validate(raw or {})
    except ValueError:
        return Watermark()


def wanted(w: Watermark, platform: Optional[str]) -> bool:
    """Whether a clip made for `platform` (None: a download) gets the logo by default."""
    if not w.enabled:
        return False
    if platform is None:
        return w.downloads
    return bool(getattr(w.platforms, platform, False))


def place(position: str, size: float, margin: float, logo_w: int, logo_h: int, canvas_w: int, canvas_h: int) -> tuple[float, float, float]:
    """(x, y) of the logo's centre as shares of the canvas, and its width in pixels. The margin is the same number of
    pixels from the side and from the top or bottom. Shared with the live preview (frontend/src/watermark.ts)."""
    w = size * canvas_w
    h = w * (logo_h / logo_w) if logo_w > 0 and logo_h > 0 else w
    m = margin * canvas_w
    col = "left" if position.endswith("left") else "right" if position.endswith("right") else "center"
    row = "top" if position.startswith("top") else "bottom" if position.startswith("bottom") else "middle"
    x = m + w / 2 if col == "left" else canvas_w - m - w / 2 if col == "right" else canvas_w / 2
    y = m + h / 2 if row == "top" else canvas_h - m - h / 2 if row == "bottom" else canvas_h / 2
    return _half_up(x / canvas_w, 4), _half_up(y / canvas_h, 4), _half_up(w, 1)


def _half_up(v: float, digits: int) -> float:
    """Rounded like JavaScript's Math.round (halves go up), so the preview and the export agree to the digit."""
    f = 10 ** digits
    return math.floor(v * f + 0.5) / f


def with_logo(doc: TimelineDoc, w: Watermark, asset: AssetRef, logo_w: int, logo_h: int) -> TimelineDoc:
    """The document with the logo over the whole clip, on top of everything else."""
    out = doc.model_copy(deep=True)
    out.tracks = [t for t in out.tracks if t.id != TRACK_ID]
    key = "watermark-logo"
    out.assets[key] = asset
    x, y, width = place(w.position, w.size, w.margin, logo_w, logo_h, out.canvas.width, out.canvas.height)
    item = ImageItem(id=ITEM_ID, asset_id=key, start=0.0, duration=out.duration, width=width,
                     transform=Transform(x=x, y=y, opacity=w.opacity))
    out.tracks.append(OverlayTrack(id=TRACK_ID, name="Watermark", locked=True, items=[item]))
    return TimelineDoc.model_validate(out.model_dump(by_alias=True))


def settings() -> Watermark:
    from backend import db

    return load(db.get_setting("watermark"))


def for_export(choice: Optional[bool], platform: Optional[str] = None) -> Optional[dict]:
    """What an export keeps in its params: the watermark settings as they are now, or None for no logo. `choice`
    is the export panel's switch (None: what the settings say for `platform`, or for downloads). Nothing without a
    logo in the brand kit."""
    from backend.services import brand

    w = settings()
    on = wanted(w, platform) if choice is None else choice
    if not on or brand.load().logo is None:
        return None
    return w.model_dump()


def apply(doc: TimelineDoc, saved: dict, project: dict) -> TimelineDoc:
    """Put the brand kit's logo on `doc` with the settings an export kept. The logo is copied into the project (once).
    Unchanged if the logo has since been removed from the brand kit."""
    from backend import db
    from backend.services import brand

    kit = brand.load()
    if kit.logo is None:
        return doc
    with db.db() as conn:
        s = brand.into_project(conn, project, kit.logo)
    ref = AssetRef(kind="image", source="library", library_id=s.id, name=s.name)
    return with_logo(doc, load(saved), ref, kit.logo.width, kit.logo.height)
