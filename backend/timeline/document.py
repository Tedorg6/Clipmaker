"""The timeline document: one clip's whole edit as a single JSON document.

It is the one source of truth for the editor, the preview and the export. The TypeScript types are
generated from these models (through the OpenAPI schema), so the two sides can't disagree. Field names
are camelCase in JSON, snake_case in Python.

All times are seconds on the clip's own timeline, except `sourceIn` and `sourceOut`, which are seconds in
the source file. Every change to the shape gets a new `schemaVersion` and an upgrade function in
`upgrade.py`.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

SCHEMA_VERSION = 1
SPEED_MIN, SPEED_MAX = 0.25, 4.0
EPS = 1e-3  # a thousandth of a second: closer than this counts as touching, not overlapping
HEX = r"^#[0-9A-Fa-f]{6}$"


class Doc(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


# --- canvas and assets -------------------------------------------------------------------------------


class Background(Doc):
    """What fills the frame behind a picture that doesn't cover it (Fit layout)."""

    type: Literal["blur", "color", "gradient", "image"] = "blur"
    color: str = Field("#000000", pattern=HEX)
    color2: str = Field("#000000", pattern=HEX)  # the gradient's second colour
    asset_id: Optional[str] = None  # for "image"


class Canvas(Doc):
    width: int = Field(ge=240, le=4096)
    height: int = Field(ge=240, le=4096)
    fps: float = Field(30.0, ge=10, le=60)  # old clips keep their source's rate (29.97 stays 29.97)
    background: Background = Field(default_factory=Background)

    @field_validator("width", "height")
    @classmethod
    def _even(cls, v: int) -> int:
        if v % 2:
            raise ValueError("width and height must be even numbers")
        return v


class AssetRef(Doc):
    """A file the timeline uses. "project": the video this clip came from. "library": something I
    imported (the assets table). "builtin": shipped with the app (emoji, fonts, sounds, looks)."""

    kind: Literal["video", "audio", "image", "font"]
    source: Literal["project", "library", "builtin"]
    library_id: Optional[int] = None
    name: Optional[str] = None

    @model_validator(mode="after")
    def _where(self) -> "AssetRef":
        if self.source == "library" and self.library_id is None:
            raise ValueError("an imported asset needs its libraryId")
        if self.source == "builtin" and not self.name:
            raise ValueError("a built-in asset needs its name")
        return self


# --- video ------------------------------------------------------------------------------------------


class Crop(Doc):
    """Which part of the source fills the frame. "face" follows the speaker, "center" stays in the middle,
    "manual" stays at x, y (the centre of the crop, as fractions of the source width and height)."""

    track: Literal["face", "center", "manual"] = "face"
    x: float = Field(0.5, ge=0, le=1)
    y: float = Field(0.5, ge=0, le=1)


class Layout(Doc):
    """How the picture fills the frame. "auto" lets the app choose per shot (crop to the speaker, both
    people stacked, or the whole picture over a blurred copy), which is what clips get at first."""

    mode: Literal["auto", "full", "fit", "split"] = "auto"
    crop: Crop = Field(default_factory=Crop)


class Look(Doc):
    id: str
    strength: float = Field(1.0, ge=0, le=1)


class EffectRef(Doc):
    id: str
    start: float = Field(0.0, ge=0)  # seconds from the item's own start
    params: dict[str, float | str | bool] = Field(default_factory=dict)


class Transition(Doc):
    id: str
    duration: float = Field(gt=0, le=2)


class VideoItem(Doc):
    id: str
    type: Literal["video"] = "video"
    asset_id: str
    start: float = Field(ge=0)
    source_in: float = Field(ge=0)
    source_out: float
    speed: float = Field(1.0, ge=SPEED_MIN, le=SPEED_MAX)
    keep_pitch: bool = True
    volume_db: float = Field(0.0, ge=-60, le=12)
    muted: bool = False
    layout: Layout = Field(default_factory=Layout)
    look: Optional[Look] = None
    adjust: dict[str, float] = Field(default_factory=dict)
    effects: list[EffectRef] = Field(default_factory=list)
    transition_out: Optional[Transition] = None

    @model_validator(mode="after")
    def _length(self) -> "VideoItem":
        if self.source_out - self.source_in <= EPS:
            raise ValueError(f"video {self.id!r} ends before it starts")
        return self

    @property
    def duration(self) -> float:
        return (self.source_out - self.source_in) / self.speed

    @property
    def end(self) -> float:
        return self.start + self.duration


# --- overlays ---------------------------------------------------------------------------------------


class Transform(Doc):
    x: float = 0.5  # centre, as fractions of the canvas
    y: float = 0.5
    scale: float = Field(1.0, gt=0, le=20)
    rotation: float = 0.0  # degrees
    opacity: float = Field(1.0, ge=0, le=1)
    flip_x: bool = False
    flip_y: bool = False


class Keyframe(Doc):
    t: float = Field(ge=0)  # seconds from the item's own start
    v: float
    ease: Literal["linear", "in", "out", "inOut", "bounce"] = "linear"


class Stroke(Doc):
    color: str = Field("#000000", pattern=HEX)
    width: float = Field(0.0, ge=0, le=40)


class TextStyle(Doc):
    font: str = "Anton"
    size: float = Field(96, ge=8, le=600)  # pixels on the canvas
    fill: str = Field("#FFFFFF", pattern=HEX)
    stroke: Stroke = Field(default_factory=Stroke)
    align: Literal["left", "center", "right"] = "center"
    bold: bool = False
    italic: bool = False


class Animation(Doc):
    id: str
    duration: float = Field(0.3, gt=0, le=5)


class Animations(Doc):
    in_: Optional[Animation] = Field(None, alias="in")
    out: Optional[Animation] = None


class OverlayBase(Doc):
    id: str
    start: float = Field(ge=0)
    duration: float = Field(gt=EPS)
    transform: Transform = Field(default_factory=Transform)
    keyframes: dict[Literal["x", "y", "scale", "rotation", "opacity"], list[Keyframe]] = Field(default_factory=dict)
    animation: Animations = Field(default_factory=Animations)

    @property
    def end(self) -> float:
        return self.start + self.duration


class TextItem(OverlayBase):
    type: Literal["text"] = "text"
    text: str = Field(min_length=1, max_length=500)
    style: TextStyle = Field(default_factory=TextStyle)


class StickerItem(OverlayBase):
    """An emoji. Always drawn as a picture, never as a font glyph (libass draws colour emoji as outlines)."""

    type: Literal["sticker"] = "sticker"
    emoji: str = Field(min_length=1, max_length=16)


class ImageItem(OverlayBase):
    type: Literal["image"] = "image"
    asset_id: str


OverlayItem = Annotated[Union[TextItem, StickerItem, ImageItem], Field(discriminator="type")]


# --- captions and audio -----------------------------------------------------------------------------


class CaptionStyleDoc(Doc):
    preset: Literal["bold", "clean", "box", "pop", "minimal", "none"] = "bold"  # the same names as captions.py
    text_color: str = Field("#FFFFFF", pattern=HEX)
    highlight_color: str = Field("#FFD60A", pattern=HEX)
    size: float = Field(1.0, ge=0.6, le=1.6)
    position: Literal["low", "middle", "high"] = "low"
    uppercase: bool = True


class Duck(Doc):
    enabled: bool = False
    amount_db: float = Field(-12, ge=-40, le=0)


class AudioItem(Doc):
    id: str
    type: Literal["audio"] = "audio"
    asset_id: str
    start: float = Field(ge=0)
    source_in: float = Field(ge=0)
    source_out: float
    volume_db: float = Field(0.0, ge=-60, le=12)
    fade_in: float = Field(0.0, ge=0, le=10)
    fade_out: float = Field(0.0, ge=0, le=10)
    duck: Duck = Field(default_factory=Duck)

    @model_validator(mode="after")
    def _length(self) -> "AudioItem":
        if self.source_out - self.source_in <= EPS:
            raise ValueError(f"sound {self.id!r} ends before it starts")
        return self

    @property
    def duration(self) -> float:
        return self.source_out - self.source_in

    @property
    def end(self) -> float:
        return self.start + self.duration


# --- tracks -----------------------------------------------------------------------------------------


class TrackBase(Doc):
    id: str
    name: str = ""
    hidden: bool = False
    locked: bool = False


class VideoTrack(TrackBase):
    kind: Literal["video"] = "video"
    main: bool = False
    muted: bool = False
    items: list[VideoItem] = Field(default_factory=list)


class OverlayTrack(TrackBase):
    kind: Literal["overlay"] = "overlay"
    items: list[OverlayItem] = Field(default_factory=list)


class CaptionsTrack(TrackBase):
    kind: Literal["captions"] = "captions"
    style: CaptionStyleDoc = Field(default_factory=CaptionStyleDoc)
    # Corrected words, by their index in the transcript. An empty text hides the word (it is still heard).
    word_edits: dict[str, str] = Field(default_factory=dict)

    @field_validator("word_edits")
    @classmethod
    def _indexes(cls, v: dict[str, str]) -> dict[str, str]:
        for k in v:
            if not k.isdigit():
                raise ValueError("caption word edits are keyed by word number")
        return v


class AudioTrack(TrackBase):
    kind: Literal["audio"] = "audio"
    role: Literal["music", "effects", "voice"] = "music"
    muted: bool = False
    items: list[AudioItem] = Field(default_factory=list)


Track = Annotated[Union[VideoTrack, OverlayTrack, CaptionsTrack, AudioTrack], Field(discriminator="kind")]


class Marker(Doc):
    t: float = Field(ge=0)
    note: str = Field("", max_length=200)


# --- the document -----------------------------------------------------------------------------------


class TimelineDoc(Doc):
    schema_version: Literal[1] = SCHEMA_VERSION
    canvas: Canvas
    duration: float = 0.0  # set from the main track when the document is checked
    assets: dict[str, AssetRef]
    tracks: list[Track]
    markers: list[Marker] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "TimelineDoc":
        """Turn away documents that can't be played or exported (see `problems`)."""
        found = problems(self)
        if found:
            raise ValueError("; ".join(found))
        self.duration = round(main_track(self).items[-1].end, 6)
        return self

    # Helpers that read better at the call site.
    def main(self) -> VideoTrack:
        return main_track(self)

    def captions(self) -> Optional[CaptionsTrack]:
        return next((t for t in self.tracks if isinstance(t, CaptionsTrack)), None)


def main_track(doc: TimelineDoc) -> VideoTrack:
    return next(t for t in doc.tracks if isinstance(t, VideoTrack) and t.main)


def problems(doc: TimelineDoc) -> list[str]:
    """Everything that makes a document impossible, in plain words. Empty means it's fine."""
    out: list[str] = []
    mains = [t for t in doc.tracks if isinstance(t, VideoTrack) and t.main]
    if len(mains) != 1:
        out.append("there must be exactly one main video track")
        return out
    main = mains[0]
    if not main.items:
        out.append("the main video track is empty")
    items = sorted(main.items, key=lambda i: i.start)
    if [i.id for i in items] != [i.id for i in main.items]:
        out.append("main track items must be in order")
    for a, b in zip(items, items[1:]):
        # A transition overlaps the two clips by its length, so the next one starts that much earlier and
        # timeline time stays the same as time in the exported video.
        if a.transition_out:
            if abs(b.start - (a.end - a.transition_out.duration)) > EPS:
                out.append(f"{b.id!r} must start {a.transition_out.duration:g} s before {a.id!r} ends, for the transition")
            if a.transition_out.duration > min(a.duration, b.duration) / 2 + EPS:
                out.append(f"the transition after {a.id!r} is longer than half of a clip next to it")
        elif a.end > b.start + EPS:
            out.append(f"main track items {a.id!r} and {b.id!r} overlap")
    if items and items[-1].transition_out:
        out.append(f"the last clip {items[-1].id!r} can't have a transition after it")
    if items and items[0].start > EPS:
        out.append("the main track must start at 0")

    ids: set[str] = set()
    track_ids: set[str] = set()
    captions = 0
    for t in doc.tracks:
        if t.id in track_ids:
            out.append(f"two tracks share the id {t.id!r}")
        track_ids.add(t.id)
        if isinstance(t, CaptionsTrack):
            captions += 1
            continue
        for it in t.items:
            if it.id in ids:
                out.append(f"two items share the id {it.id!r}")
            ids.add(it.id)
            aid = getattr(it, "asset_id", None)
            if aid is not None:
                ref = doc.assets.get(aid)
                want = {"video": "video", "audio": ("audio", "video"), "image": "image"}[it.type]
                if ref is None:
                    out.append(f"{it.id!r} uses an unknown asset {aid!r}")
                elif ref.kind not in (want if isinstance(want, tuple) else (want,)):
                    out.append(f"{it.id!r} needs a {it.type} asset, but {aid!r} is a {ref.kind}")
            for prop, keys in getattr(it, "keyframes", {}).items():
                times = [k.t for k in keys]
                if times != sorted(times):
                    out.append(f"{it.id!r}: {prop} keyframes must be in time order")
            for n in (getattr(it, "start", 0.0), getattr(it, "duration", 1.0)):
                if not math.isfinite(n):
                    out.append(f"{it.id!r} has a time that isn't a number")
    if captions > 1:
        out.append("there can be only one captions track")
    if doc.canvas.background.type == "image":
        bg = doc.canvas.background.asset_id
        if not bg or bg not in doc.assets or doc.assets[bg].kind != "image":
            out.append("the background picture is missing")
    return out
