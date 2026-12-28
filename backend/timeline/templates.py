"""Templates and Apply to all (brief section 5.6): the style of a clip, saved to use again.

A template is a fragment of a timeline document, made of parts that can each be left out:

- captions: the caption style (preset, colors, font, size, position);
- text: the style of the clip's text layers (font, colors, outline, shadow, box; each layer keeps its size);
- look: the color look and adjustments of the video;
- layout: the shape, the framing layout and the background behind the video;
- logo: a picture layer (usually the brand kit's logo) and where it sits;
- music: the music's volume settings (level, fades, lowering under speech), not the music itself;
- intro and outro: a title card over the first or last seconds.

Applying a template to a document changes only the parts it has. The same code applies a template to the
clip being edited and to every clip of a project (Apply to all), so both always agree.
"""

from __future__ import annotations

from typing import Iterable, Optional

from pydantic import Field

from backend.timeline.document import (
    HEX, Animation, Animations, AssetRef, Background, CaptionStyleDoc, Doc, Duck, ImageItem, Layout, Look, OverlayTrack,
    TextBox, TextItem, TextStyle, TimelineDoc, Transform,
)

PARTS = ("captions", "text", "look", "layout", "logo", "music", "intro", "outro")
PART_LABELS = {
    "captions": "Caption style", "text": "Text styles", "look": "Look", "layout": "Layout and shape",
    "logo": "Logo", "music": "Music volume", "intro": "Intro card", "outro": "Outro card",
}
LOGO_ID = "logo"
LOGO_TRACK = "logo-track"
CARD_TRACK = "cards-track"
CARD_IDS = {"intro": "card-intro", "outro": "card-outro"}


class LookPart(Doc):
    look: Optional[Look] = None
    adjust: dict[str, float] = Field(default_factory=dict)


class LayoutPart(Doc):
    width: int = Field(ge=240, le=4096)
    height: int = Field(ge=240, le=4096)
    layout: Layout = Field(default_factory=Layout)
    background: Background = Field(default_factory=Background)


class LogoPart(Doc):
    asset: AssetRef
    width: float = Field(220.0, ge=8, le=8000)
    transform: Transform = Field(default_factory=lambda: Transform(x=0.86, y=0.08, opacity=0.9))


class MusicPart(Doc):
    volume_db: float = Field(0.0, ge=-60, le=12)
    fade_in: float = Field(0.0, ge=0, le=10)
    fade_out: float = Field(0.0, ge=0, le=10)
    duck: Duck = Field(default_factory=Duck)


class CardPart(Doc):
    """A title card: big text in a box over the first (intro) or last (outro) seconds."""

    text: str = Field(min_length=1, max_length=200)
    duration: float = Field(2.0, ge=0.5, le=6)
    style: TextStyle = Field(default_factory=lambda: card_style())


class Fragment(Doc):
    captions: Optional[CaptionStyleDoc] = None
    text: Optional[TextStyle] = None
    look: Optional[LookPart] = None
    layout: Optional[LayoutPart] = None
    logo: Optional[LogoPart] = None
    music: Optional[MusicPart] = None
    intro: Optional[CardPart] = None
    outro: Optional[CardPart] = None
    assets: dict[str, AssetRef] = Field(default_factory=dict)  # imported fonts and pictures the parts name

    def parts(self) -> list[str]:
        return [p for p in PARTS if getattr(self, p) is not None]


def card_style(color: str = "#FFFFFF", box: str = "#000000", font: str = "anton") -> TextStyle:
    return TextStyle(font=font, size=110, fill=color, uppercase=True, width=0.8,
                     box=TextBox(color=box, opacity=0.85, padding=48, radius=28))




# --- saving -------------------------------------------------------------------------------------------------


def _layers(doc: TimelineDoc) -> Iterable:
    for t in doc.tracks:
        if isinstance(t, OverlayTrack) and t.id != CARD_TRACK:
            yield from t.items


def _keys_in(frag: Fragment) -> set[str]:
    keys = set()
    for style in (frag.text, frag.intro.style if frag.intro else None, frag.outro.style if frag.outro else None):
        if style is not None:
            keys.add(style.font)
    if frag.captions and frag.captions.font:
        keys.add(frag.captions.font)
    return keys


def extract(doc: TimelineDoc, parts: Iterable[str], intro: Optional[CardPart] = None,
            outro: Optional[CardPart] = None) -> Fragment:
    """The chosen parts of a clip's style. A part the clip doesn't have (no text layer, no music) is left out."""
    want = set(parts)
    frag = Fragment()
    main = doc.main().items
    first = main[0]
    if "captions" in want and doc.captions() is not None:
        frag.captions = doc.captions().style.model_copy(deep=True)
    if "text" in want:
        text = next((i for i in _layers(doc) if isinstance(i, TextItem) and i.id != "cover-title"), None)
        if text is not None:
            frag.text = text.style.model_copy(deep=True)
    if "look" in want:
        frag.look = LookPart(look=first.look, adjust=dict(first.adjust))
    if "layout" in want:
        src = next((i for i in main if i.asset_id == "src"), first)
        frag.layout = LayoutPart(width=doc.canvas.width, height=doc.canvas.height, layout=src.layout.model_copy(deep=True),
                                 background=doc.canvas.background.model_copy(deep=True))
    if "logo" in want:
        logo = next((i for i in _layers(doc) if isinstance(i, ImageItem) and doc.assets.get(i.asset_id)
                     and doc.assets[i.asset_id].source == "library"), None)
        if logo is not None:
            frag.logo = LogoPart(asset=doc.assets[logo.asset_id], width=logo.width, transform=logo.transform)
    if "music" in want:
        item = next((i for t in doc.tracks if getattr(t, "role", None) == "music" for i in t.items), None)
        if item is not None:
            frag.music = MusicPart(volume_db=item.volume_db, fade_in=item.fade_in, fade_out=item.fade_out, duck=item.duck)
    if "intro" in want and intro is not None:
        frag.intro = intro
    if "outro" in want and outro is not None:
        frag.outro = outro
    for key in _keys_in(frag):
        if key in doc.assets:
            frag.assets[key] = doc.assets[key]
    return frag


def only(frag: Fragment, parts: Iterable[str]) -> Fragment:
    """The fragment with just these parts."""
    keep = set(parts)
    data = frag.model_copy(deep=True)
    for p in PARTS:
        if p not in keep:
            setattr(data, p, None)
    return data


# --- applying -----------------------------------------------------------------------------------------------


def _font_asset(doc: TimelineDoc, frag: Fragment, key: Optional[str]) -> None:
    if key and key in frag.assets and key not in doc.assets:
        doc.assets[key] = frag.assets[key]


def _card(doc: TimelineDoc, which: str, card: CardPart) -> TextItem:
    length = min(card.duration, doc.duration)
    start = 0.0 if which == "intro" else max(0.0, doc.duration - length)
    return TextItem(id=CARD_IDS[which], start=round(start, 3), duration=round(length, 3), text=card.text,
                    style=card.style.model_copy(deep=True), transform=Transform(x=0.5, y=0.45),
                    animation=Animations(**{"in": Animation(id="pop", duration=0.3)}, out=Animation(id="fade-out", duration=0.3)))


def apply(doc: TimelineDoc, frag: Fragment) -> TimelineDoc:
    """A copy of `doc` with every part the fragment has."""
    out = doc.model_copy(deep=True)
    if frag.captions is not None and out.captions() is not None:
        out.captions().style = frag.captions.model_copy(deep=True)
        _font_asset(out, frag, frag.captions.font)
    if frag.text is not None:
        for item in _layers(out):
            if isinstance(item, TextItem) and item.id != "cover-title":
                size, width = item.style.size, item.style.width
                item.style = frag.text.model_copy(deep=True)
                item.style.size, item.style.width = size, width
        _font_asset(out, frag, frag.text.font)
    if frag.look is not None:
        for item in out.main().items:
            item.look = frag.look.look.model_copy() if frag.look.look else None
            item.adjust = dict(frag.look.adjust)
    if frag.layout is not None:
        out.canvas.width, out.canvas.height = frag.layout.width, frag.layout.height
        out.canvas.background = frag.layout.background.model_copy(deep=True)
        for item in out.main().items:
            if item.asset_id == "src":  # the framing is of the project's own video
                item.layout = frag.layout.layout.model_copy(deep=True)
    if frag.logo is not None:
        key = next((k for k, a in out.assets.items() if a.kind == "image" and a.source == frag.logo.asset.source
                    and a.library_id == frag.logo.asset.library_id), None)
        if key is None:
            key = f"img-{frag.logo.asset.library_id}" if frag.logo.asset.library_id is not None else "logo-image"
            out.assets[key] = frag.logo.asset
        out.tracks = [t for t in out.tracks if t.id != LOGO_TRACK]
        for t in out.tracks:  # a logo already on the clip is replaced, not doubled
            if isinstance(t, OverlayTrack):
                t.items = [i for i in t.items if not (isinstance(i, ImageItem) and i.asset_id == key)]
        logo = ImageItem(id=LOGO_ID, asset_id=key, start=0.0, duration=out.duration, width=frag.logo.width,
                         transform=frag.logo.transform.model_copy())
        out.tracks.append(OverlayTrack(id=LOGO_TRACK, name="Logo", items=[logo]))
    if frag.music is not None:
        for t in out.tracks:
            if getattr(t, "role", None) == "music":
                for item in t.items:
                    item.volume_db, item.fade_in, item.fade_out = frag.music.volume_db, frag.music.fade_in, frag.music.fade_out
                    item.duck = frag.music.duck.model_copy()
    if frag.intro is not None or frag.outro is not None:
        cards = next((t for t in out.tracks if t.id == CARD_TRACK), None)
        if cards is None:
            cards = OverlayTrack(id=CARD_TRACK, name="Cards")
            out.tracks.append(cards)
        for which in ("intro", "outro"):
            card = getattr(frag, which)
            if card is not None:
                cards.items = [i for i in cards.items if i.id != CARD_IDS[which]]
                cards.items.append(_card(out, which, card))
                _font_asset(out, frag, card.style.font)
    # Checked again as a whole: the result must be a document the editor and the export both accept.
    return TimelineDoc.model_validate(out.model_dump(by_alias=True))


def changed_parts(before: TimelineDoc, after: TimelineDoc) -> bool:
    return before.model_dump(by_alias=True) != after.model_dump(by_alias=True)
