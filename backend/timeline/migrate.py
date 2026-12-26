"""Turning a clip from before the editor into a timeline document, and back again for the parts the old
clip fields still hold (so nothing that reads them breaks during the move).

One main video item (the clip's part of the source), its framing as the layout, and the caption track
with its style and corrected words. The proof that nothing changed is the old-versus-new render
comparison in tests/test_timeline_render.py.
"""

from __future__ import annotations

import json

from typing import Any, Optional

from backend import config, db
from backend.models import CaptionStyle, FramingMode, MediaInfo
from backend.timeline.document import (
    AssetRef, Canvas, CaptionStyleDoc, CaptionsTrack, Crop, Layout, TimelineDoc, VideoItem, VideoTrack,
)

SOURCE = "src"  # the asset id of the project's own video in every document

# Old framing choice -> layout, and back (the face finder still works from the old names).
_LAYOUTS: dict[str, tuple[str, str]] = {
    "auto": ("auto", "face"),
    "face": ("full", "face"),
    "center": ("full", "center"),
    "manual": ("full", "manual"),
    "fit": ("fit", "face"),
    "split": ("split", "face"),
}


def output_fps(media: MediaInfo) -> float:
    """The frame rate clips have always been made at: the source's, steadied if it varies, at most 60."""
    if media.fps > config.MAX_FPS + 0.5:
        fps = float(config.MAX_FPS)
    elif media.vfr:
        fps = float(min(config.MAX_FPS, max(1, round(media.fps))))
    else:
        fps = float(media.fps or 30.0)
    return min(60.0, max(10.0, round(fps, 3)))


def layout_for(framing_mode: str, manual: Optional[dict] = None) -> Layout:
    mode, track = _LAYOUTS.get(framing_mode, ("auto", "face"))
    crop = Crop(track=track)  # type: ignore[arg-type]
    if track == "manual":
        m = manual or {}
        crop = Crop(track="manual", x=min(1.0, max(0.0, float(m.get("x", 0.5)))), y=min(1.0, max(0.0, float(m.get("y", 0.5)))))
    return Layout(mode=mode, crop=crop)  # type: ignore[arg-type]


def framing_of(layout: Layout) -> tuple[FramingMode, Optional[dict]]:
    """The face finder's name for a layout, and the manual crop centre if there is one."""
    if layout.mode == "side" or (layout.mode == "split" and layout.regions):
        return "center", None  # placed by hand: no faces to find, and its crop plan isn't drawn
    if layout.mode in ("auto", "fit", "split"):
        return layout.mode, None  # type: ignore[return-value]
    if layout.crop.track == "manual":
        return "manual", {"x": layout.crop.x, "y": layout.crop.y}
    return ("center" if layout.crop.track == "center" else "face"), None


def from_clip(clip: dict[str, Any], media: MediaInfo) -> TimelineDoc:
    """A clip row (with its old fields) as a timeline document."""
    w, h = config.SHAPES[clip.get("shape") or "9:16"]
    style = CaptionStyle(**(db.loads(clip.get("caption_style"), {}) or {}))
    edits = {str(k): str(v) for k, v in (db.loads(clip.get("caption_words"), {}) or {}).items() if str(k).isdigit()}
    start = float(clip["start"])
    end = min(float(clip["end"]), media.duration or float(clip["end"]))
    return TimelineDoc(
        canvas=Canvas(width=w, height=h, fps=output_fps(media)),
        assets={SOURCE: AssetRef(kind="video", source="project")},
        tracks=[
            VideoTrack(id="t-main", name="Video", main=True, items=[
                VideoItem(id="v1", asset_id=SOURCE, start=0.0, source_in=start, source_out=end,
                          layout=layout_for(clip.get("framing_mode") or "auto", db.loads(clip.get("manual_crop")))),
            ]),
            CaptionsTrack(id="t-capt", name="Captions", style=CaptionStyleDoc(**style.model_dump()), word_edits=edits),
        ],
    )


def caption_style(track: Optional[CaptionsTrack]) -> CaptionStyle:
    """The captions module's style object for a document's captions track."""
    if track is None or track.hidden:
        return CaptionStyle(preset="none")
    return CaptionStyle(**track.style.model_dump())


_FIRST_FIELDS = {"preset", "text_color", "highlight_color", "size", "position", "uppercase"}


def _style_json(style: CaptionStyle) -> str:
    """The clip's caption style: the first version's fields always, the editor's own only when they're set."""
    return json.dumps({**style.model_dump(include=_FIRST_FIELDS),
                       **style.model_dump(exclude=_FIRST_FIELDS, exclude_defaults=True)}, separators=(",", ":"))


def clip_fields(doc: TimelineDoc) -> dict[str, Any]:
    """The old clip fields a document implies, kept up to date so older code still reads them."""
    main = doc.main()
    first, last = main.items[0], main.items[-1]
    framing, manual = framing_of(first.layout)
    shape = next((k for k, v in config.SHAPES.items() if v == (doc.canvas.width, doc.canvas.height)), "9:16")
    capt = doc.captions()
    return {
        "start": first.source_in,
        "end": last.source_out if len(main.items) == 1 else first.source_in + doc.duration,
        "shape": shape,
        "framing_mode": framing,
        "manual_crop": db.dumps(manual) if manual else None,
        "caption_style": _style_json(caption_style(capt)),
        "caption_words": db.dumps(capt.word_edits) if capt and capt.word_edits else None,
    }
