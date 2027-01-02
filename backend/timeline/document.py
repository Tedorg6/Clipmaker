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

SCHEMA_VERSION = 2
SPEED_MIN, SPEED_MAX = 0.25, 4.0
REVERSE_MAX = 30.0  # seconds of source a reversed piece may use (ffmpeg holds all of it in memory)
FREEZE_MAX = 30.0  # seconds a frozen frame may be held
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


class Region(Doc):
    """A part of the source picture, as fractions of its width and height (x, y: the top left corner)."""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0.02, le=1)
    h: float = Field(gt=0.02, le=1)

    @model_validator(mode="after")
    def _inside(self) -> "Region":
        if self.x + self.w > 1 + 1e-6 or self.y + self.h > 1 + 1e-6:
            raise ValueError("a region must stay inside the picture")
        return self


class Layout(Doc):
    """How the picture fills the frame. "auto" lets the app choose per shot (crop to the speaker, both
    people stacked, or the whole picture over a blurred copy), which is what clips get at first.

    "split" stacks two parts of the source, "side" puts them side by side. With `regions` (the first on top
    or on the left) those two parts are exactly where I put them, as in Facecam + gameplay; without, a split
    follows the two people the face finder sees. `split` is the first part's share of the frame."""

    mode: Literal["auto", "full", "fit", "split", "side"] = "auto"
    crop: Crop = Field(default_factory=Crop)
    regions: Optional[Annotated[list[Region], Field(min_length=2, max_length=2)]] = None
    split: float = Field(0.5, ge=0.25, le=0.75)

    @model_validator(mode="after")
    def _side(self) -> "Layout":
        if self.mode == "side" and not self.regions:
            raise ValueError("side by side needs its two regions")
        return self


class Look(Doc):
    id: str
    strength: float = Field(1.0, ge=0, le=1)


class EffectRef(Doc):
    id: str
    start: float = Field(0.0, ge=0)  # seconds from the item's own start
    params: dict[str, float | str | bool] = Field(default_factory=dict)
    enabled: bool = True  # switched off in Advanced mode: kept, but not shown or exported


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
    fade_in: float = Field(0.0, ge=0, le=10)  # the piece's own sound, seconds
    fade_out: float = Field(0.0, ge=0, le=10)
    layout: Layout = Field(default_factory=Layout)
    look: Optional[Look] = None
    adjust: dict[str, float] = Field(default_factory=dict)
    effects: list[EffectRef] = Field(default_factory=list)
    transition_out: Optional[Transition] = None
    reverse: bool = False  # plays its part of the source backwards (at most REVERSE_MAX seconds of it)
    freeze: bool = False  # holds the frame at sourceIn, silent, for sourceOut - sourceIn seconds
    transform: "Transform" = Field(default_factory=lambda: Transform())
    keyframes: dict[Literal["x", "y", "scale", "rotation", "opacity"], list["Keyframe"]] = Field(default_factory=dict)
    pip: Optional["Pip"] = None  # on an overlay video track: how the inset picture looks

    @model_validator(mode="after")
    def _length(self) -> "VideoItem":
        if self.source_out - self.source_in <= EPS:
            raise ValueError(f"video {self.id!r} ends before it starts")
        if self.reverse and self.source_out - self.source_in > REVERSE_MAX + EPS:
            raise ValueError(f"video {self.id!r} is too long to play backwards (at most {REVERSE_MAX:g} seconds)")
        if self.freeze:
            if self.reverse or abs(self.speed - 1) > 1e-9:
                raise ValueError(f"a frozen frame ({self.id!r}) has no speed or direction")
            if self.source_out - self.source_in > FREEZE_MAX + EPS:
                raise ValueError(f"a frozen frame ({self.id!r}) is held for at most {FREEZE_MAX:g} seconds")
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
    ease: Literal["linear", "in", "out", "inOut", "bounce"] = "linear"  # the stretch to the next key


class Pip(Doc):
    """An inset picture (picture in picture): a part of the source, or another video, in a box. Where it
    sits and how big it is come from the item's transform (centre and scale); `width` is the box's width
    as a share of the canvas width at scale 1."""

    region: Optional[Region] = None  # the part of the video shown; empty: all of it
    width: float = Field(0.38, ge=0.05, le=1.0)
    radius: float = Field(28.0, ge=0, le=400)  # corner radius, canvas pixels
    border_width: float = Field(0.0, ge=0, le=40)
    border_color: str = Field("#FFFFFF", pattern=HEX)
    shadow: bool = True


class Stroke(Doc):
    color: str = Field("#000000", pattern=HEX)
    width: float = Field(0.0, ge=0, le=40)


class Shadow(Doc):
    """A hard shadow under the text and its outline, offset in canvas pixels."""

    color: str = Field("#000000", pattern=HEX)
    opacity: float = Field(0.6, ge=0, le=1)
    x: float = Field(0.0, ge=-60, le=60)
    y: float = Field(6.0, ge=-60, le=60)


class TextBox(Doc):
    """A box behind the whole text block, with padding and rounded corners. `tail` adds a callout pointer."""

    color: str = Field("#000000", pattern=HEX)
    opacity: float = Field(0.75, ge=0, le=1)
    padding: float = Field(24.0, ge=0, le=200)
    radius: float = Field(16.0, ge=0, le=200)
    tail: bool = False


class TextStyle(Doc):
    font: str = "anton"  # a built-in video font id (fonts.VIDEO_FONTS) or the id of a font asset
    size: float = Field(96, ge=8, le=600)  # ASS font size on the canvas, before the item's scale
    fill: str = Field("#FFFFFF", pattern=HEX)
    fill2: Optional[str] = Field(None, pattern=HEX)  # set: the fill is a gradient from `fill` (top) to this
    stroke: Stroke = Field(default_factory=Stroke)
    shadow: Optional[Shadow] = None
    box: Optional[TextBox] = None
    letter_spacing: float = Field(0.0, ge=-20, le=100)  # extra pixels after every character
    line_height: float = Field(1.1, ge=0.7, le=3)  # line distance as a share of the font size
    align: Literal["left", "center", "right"] = "center"
    width: float = Field(0.84, ge=0.1, le=1.0)  # lines wrap at this share of the canvas width
    uppercase: bool = False


class Animation(Doc):
    id: str  # a registry entry of kind "animation"; its slot (in, out, loop) must match where it is used
    duration: float = Field(0.3, gt=0, le=5)  # for a loop: the length of one cycle


class Animations(Doc):
    in_: Optional[Animation] = Field(None, alias="in")
    out: Optional[Animation] = None
    loop: Optional[Animation] = None  # while showing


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
    size: float = Field(240.0, ge=8, le=4000)  # width and height on the canvas, before the item's scale


class ImageItem(OverlayBase):
    type: Literal["image"] = "image"
    asset_id: str
    width: float = Field(432.0, ge=8, le=8000)  # on the canvas, before the item's scale; the height keeps the picture's shape


class ShapeItem(OverlayBase):
    """A drawn shape: lines with round ends, `thickness` pixels wide. `drawOn` draws it in over that many seconds."""

    type: Literal["shape"] = "shape"
    shape: Literal["arrow", "circle", "rect", "underline", "highlight", "check", "cross"]
    width: float = Field(360.0, ge=4, le=8000)
    height: float = Field(120.0, ge=4, le=8000)
    color: str = Field("#FFD60A", pattern=HEX)
    thickness: float = Field(12.0, ge=1, le=200)
    draw_on: float = Field(0.0, ge=0, le=5)


class ProgressItem(OverlayBase):
    """A thin bar along the top or bottom edge that fills from left to right while the item shows."""

    type: Literal["progress"] = "progress"
    position: Literal["top", "bottom"] = "bottom"
    color: str = Field("#FFD60A", pattern=HEX)
    thickness: float = Field(12.0, ge=2, le=80)
    track_color: str = Field("#FFFFFF", pattern=HEX)
    track_opacity: float = Field(0.25, ge=0, le=1)


OverlayItem = Annotated[Union[TextItem, StickerItem, ImageItem, ShapeItem, ProgressItem], Field(discriminator="type")]


# --- captions and audio -----------------------------------------------------------------------------


class CaptionStyleDoc(Doc):
    # The same names as captions.PRESETS.
    preset: Literal["bold", "clean", "box", "pop", "karaoke", "typewriter", "minimal", "none"] = "bold"
    text_color: str = Field("#FFFFFF", pattern=HEX)
    highlight_color: str = Field("#FFD60A", pattern=HEX)
    keyword_color: str = Field("#4ADE80", pattern=HEX)  # the key words (CaptionsTrack.keywords) when not being said
    size: float = Field(1.0, ge=0.6, le=1.6)
    position: Literal["low", "middle", "high"] = "low"
    uppercase: bool = True
    font: Optional[str] = None  # a built-in video font id or a font asset; empty: the preset's font
    outline: Optional[float] = Field(None, ge=0, le=30)  # pixels at 1080; empty: the preset's
    outline_color: str = Field("#000000", pattern=HEX)
    background: Optional[str] = Field(None, pattern=HEX)  # set: a box of this colour behind the words
    background_opacity: float = Field(0.75, ge=0, le=1)
    y: Optional[float] = Field(None, ge=0.05, le=1.0)  # dragged on the preview: the captions' bottom edge, share of the height
    words_per_group: Optional[int] = Field(None, ge=1, le=12)  # empty: the preset's
    speaker_names: bool = False  # the speaker's name above their captions (when the voices were told apart)


class Duck(Doc):
    enabled: bool = False
    amount_db: float = Field(-12, ge=-40, le=0)


class AudioItem(Doc):
    """Music, a sound effect, or a piece's own sound moved off the video ("Detach audio"). With `loop`, the part
    from source_in to source_out plays again and again for `length` seconds of the timeline."""

    id: str
    type: Literal["audio"] = "audio"
    asset_id: str
    start: float = Field(ge=0)
    source_in: float = Field(ge=0)
    source_out: float
    speed: float = Field(1.0, ge=SPEED_MIN, le=SPEED_MAX)  # a detached piece keeps its piece's speed
    volume_db: float = Field(0.0, ge=-60, le=12)
    muted: bool = False
    fade_in: float = Field(0.0, ge=0, le=10)
    fade_out: float = Field(0.0, ge=0, le=10)
    duck: Duck = Field(default_factory=Duck)
    loop: bool = False
    length: Optional[float] = Field(None, gt=0, le=4 * 3600)

    @model_validator(mode="after")
    def _length(self) -> "AudioItem":
        if self.source_out - self.source_in <= EPS:
            raise ValueError(f"sound {self.id!r} ends before it starts")
        if self.loop and self.length is None:
            raise ValueError(f"looping sound {self.id!r} needs a length")
        return self

    @property
    def duration(self) -> float:
        if self.loop and self.length is not None:
            return self.length
        return (self.source_out - self.source_in) / self.speed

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


class TranslatedLine(Doc):
    """One caption group in a second language: it shows while transcript words `first` to `last` are heard."""

    first: int = Field(ge=0)
    last: int = Field(ge=0)
    source: str = Field("", max_length=300)  # the words as they were when translated, to show next to it
    text: str = Field("", max_length=300)  # empty: not shown

    @model_validator(mode="after")
    def _order(self) -> "TranslatedLine":
        if self.last < self.first:
            raise ValueError("a translated line ends before it starts")
        return self


class CaptionTranslation(Doc):
    """A second caption language (brief section 5.5), on screen and as its own .srt file."""

    lang: str = Field(pattern=r"^[a-z]{2,3}$")
    source: Literal["ai", "offline", "typed"] = "typed"  # who made the first draft
    on_screen: bool = True
    position: Literal["top", "bottom"] = "top"
    lines: list[TranslatedLine] = Field(default_factory=list, max_length=400)


class CaptionsTrack(TrackBase):
    kind: Literal["captions"] = "captions"
    style: CaptionStyleDoc = Field(default_factory=CaptionStyleDoc)
    # Corrected words, by their index in the transcript. An empty text hides the word (it is still heard).
    word_edits: dict[str, str] = Field(default_factory=dict)
    # Retimed words: index -> [start, end] in seconds of the source video.
    word_times: dict[str, Annotated[list[float], Field(min_length=2, max_length=2)]] = Field(default_factory=dict)  # [start, end], source seconds
    breaks: list[int] = Field(default_factory=list)  # words that always start a new caption
    joins: list[int] = Field(default_factory=list)  # words that never start one
    emoji: dict[str, str] = Field(default_factory=dict)  # word index -> emoji shown above its caption from that word on
    keywords: list[Annotated[int, Field(ge=0)]] = Field(default_factory=list)  # words shown in the keyword colour
    translation: Optional[CaptionTranslation] = None

    @field_validator("word_edits", "word_times", "emoji")
    @classmethod
    def _indexes(cls, v: dict) -> dict:
        for k in v:
            if not k.isdigit():
                raise ValueError("caption word changes are keyed by word number")
        return v

    @field_validator("word_times")
    @classmethod
    def _times(cls, v: dict[str, list[float]]) -> dict[str, list[float]]:
        for k, (a, b) in v.items():
            if not (math.isfinite(a) and math.isfinite(b)) or a < 0 or b <= a:
                raise ValueError(f"word {k} ends before it starts")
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


class Voice(Doc):
    """Clean up voice: the people talking in the clip (the main track's sound and detached pieces). 0 is off."""

    clean: float = Field(0.0, ge=0, le=1)


class CleanChoice(Doc):
    """Swear words in a clip (brief section 6.5): left, muted or bleeped in the sound, and starred in the captions."""
    audio: Literal["leave", "mute", "bleep"] = "leave"
    stars: bool = False


class TimelineDoc(Doc):
    schema_version: Literal[2] = SCHEMA_VERSION
    canvas: Canvas
    duration: float = 0.0  # set from the main track when the document is checked
    assets: dict[str, AssetRef]
    tracks: list[Track]
    markers: list[Marker] = Field(default_factory=list)
    voice: Voice = Field(default_factory=Voice)
    jump_zoom: bool = False  # every other piece of the main track 8% bigger, so each cut changes the size
    clean: Optional[CleanChoice] = None  # this clip's own choice for swear words; None: the settings decide

    @model_validator(mode="after")
    def _check(self) -> "TimelineDoc":
        """Turn away documents that can't be played or exported (see `problems`)."""
        found = problems(self)
        if found:
            more = f"; and {len(found) - 3} more" if len(found) > 3 else ""
            raise ValueError("; ".join(found[:3]) + more)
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
    for it in items:
        if it.pip is not None:
            out.append(f"{it.id!r} is on the main track, so it can't be an inset picture")
    for t in doc.tracks:
        if isinstance(t, VideoTrack) and not t.main:
            for it in t.items:
                if it.transition_out:
                    out.append(f"{it.id!r}: only pieces on the main track have transitions")
                if it.reverse or it.freeze:
                    out.append(f"{it.id!r}: only pieces on the main track can play backwards or hold a frame")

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
    out += _overlay_problems(doc)
    if doc.canvas.background.type == "image":
        bg = doc.canvas.background.asset_id
        if not bg or bg not in doc.assets or doc.assets[bg].kind != "image":
            out.append("the background picture is missing")
    return out


def _font_known(doc: TimelineDoc, font: str) -> bool:
    from backend.services import fonts

    if font in fonts.VIDEO_FONTS:
        return True
    ref = doc.assets.get(font)
    return ref is not None and ref.kind == "font"


def _overlay_problems(doc: TimelineDoc) -> list[str]:
    """Fonts, emoji and animations that this version doesn't have, and animations in the wrong place."""
    from backend.services import emoji
    from backend.timeline import registry

    out: list[str] = []
    for t in doc.tracks:
        if isinstance(t, CaptionsTrack):
            if t.style.font and not _font_known(doc, t.style.font):
                out.append(f"the captions use an unknown font {t.style.font!r}")
            for k, e in t.emoji.items():
                if e and not emoji.known(e):
                    out.append(f"caption word {k} has an emoji this version doesn't have")
            continue
        if not isinstance(t, OverlayTrack):
            continue
        for it in t.items:
            if isinstance(it, TextItem) and not _font_known(doc, it.style.font):
                out.append(f"{it.id!r} uses an unknown font {it.style.font!r}")
            if isinstance(it, StickerItem) and not emoji.known(it.emoji):
                out.append(f"{it.id!r} is an emoji this version doesn't have")
            for slot in ("in_", "out", "loop"):
                anim = getattr(it.animation, slot)
                if anim is None:
                    continue
                entry = registry.get(anim.id, "animation")
                want = slot.rstrip("_")
                if entry is None or entry.slot != want:
                    out.append(f"{it.id!r} has an unknown {want} animation {anim.id!r}")
                elif entry.id == "typewriter" and not isinstance(it, TextItem):
                    out.append(f"{it.id!r}: only text can type itself in")
    return out
