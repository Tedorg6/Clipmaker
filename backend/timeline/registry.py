"""The list of looks, effects, transitions, text animations, caption styles, fonts and stickers, each with
its settings and how it is exported. The editor reads the same list (GET /api/registry) for names, settings
and which preview code to run.

Preview matches export: e2e/parity.spec.ts renders a fixture for every entry in the editor's preview and
with the real export, compares them at several moments (tests/parity_compare.py: SSIM of the brightness, and
how far apart the colours are), and writes the results to parity.json next to this file. An entry is offered
only when its lowest SSIM reaches its threshold (written down per entry: lower for text, whose edges are
smoothed a little differently) and its colours stay within COLOUR_LIMIT. Fonts and stickers are files, not
effects, and need no measurement. What looks, adjustments and effects do is in grade.py and effects.py.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

PARITY_FILE = Path(__file__).with_name("parity.json")
TEXT_THRESHOLD = 0.88  # text: libass and the browser smooth glyph edges a little differently
PICTURE_THRESHOLD = 0.92
# The largest colour difference allowed: CIELAB chroma (delta C*ab), 99th percentile, after smoothing
# (tests/parity_compare.py). 2 is about the least anyone notices; matching pictures measure under 15 (mostly
# the edge of a wipe that falls a pixel apart), a word or picture in the wrong colour 60 and more.
COLOUR_LIMIT = 20.0  # frontend/e2e/parity.spec.ts too
# Where the editor blows its small preview copy (480 px high) up more than 2x, as a facecam box or a moved full
# picture of a small video does, it shows less detail than the export, which reads the original. Those checks
# are compared at the copy's own detail (the job's "detail"), and the browser smooths the copy's colour at
# sharp edges its own way, which comes to 20 to 35 on a test pattern; a frame three frames off scores 70 and
# more. frontend/e2e/motion.spec.ts.
MAGNIFIED_COLOUR_LIMIT = 40.0


class Setting(BaseModel):
    key: str
    label: str
    kind: Literal["number", "color", "choice", "toggle"]
    default: float | str | bool
    min: Optional[float] = None
    max: Optional[float] = None
    step: Optional[float] = None
    choices: list[str] = Field(default_factory=list)


class RegistryEntry(BaseModel):
    id: str
    kind: Literal["transition", "look", "adjust", "effect", "animation", "caption", "font", "sticker"]
    name: str
    description: str = ""
    settings: list[Setting] = Field(default_factory=list)
    hidden: bool = False
    # Export: for transitions, the ffmpeg xfade transition name.
    xfade: Optional[str] = None
    # Animations: where they go (in, out or while showing).
    slot: Optional[Literal["in", "out", "loop"]] = None
    # The SSIM the preview must reach against the export; None: nothing to measure (fonts, stickers).
    parity_threshold: Optional[float] = None
    measured: Optional[float] = None  # the lowest SSIM measured, from parity.json
    # Fonts: family, file, emScale, ascent. Stickers: char, cp, group.
    meta: dict[str, str | float | bool] = Field(default_factory=dict)


def _speed(default: float, label: str = "Speed (seconds)") -> list[Setting]:
    return [Setting(key="duration", label=label, kind="number", default=default, min=0.1, max=3, step=0.05)]


TRANSITIONS: list[RegistryEntry] = [
    RegistryEntry(id="crossfade", kind="transition", name="Crossfade", xfade="fade"),
    RegistryEntry(id="dip-black", kind="transition", name="Dip to black", xfade="fadeblack"),
    RegistryEntry(id="dip-white", kind="transition", name="Dip to white", xfade="fadewhite"),
    RegistryEntry(id="slide-left", kind="transition", name="Slide left", xfade="slideleft"),
    RegistryEntry(id="slide-right", kind="transition", name="Slide right", xfade="slideright"),
    RegistryEntry(id="slide-up", kind="transition", name="Slide up", xfade="slideup"),
    RegistryEntry(id="slide-down", kind="transition", name="Slide down", xfade="slidedown"),
    RegistryEntry(id="smooth-left", kind="transition", name="Smooth slide", xfade="smoothleft"),
    RegistryEntry(id="wipe-left", kind="transition", name="Wipe", xfade="wipeleft"),
    RegistryEntry(id="zoom-in", kind="transition", name="Zoom in", xfade="zoomin"),
    RegistryEntry(id="blur", kind="transition", name="Blur", xfade="hblur"),
    RegistryEntry(id="pixelate", kind="transition", name="Pixelate", xfade="pixelize"),
    RegistryEntry(id="circle-open", kind="transition", name="Circle", xfade="circleopen"),
    RegistryEntry(id="squeeze", kind="transition", name="Squeeze", xfade="squeezeh"),
]
for _t in TRANSITIONS:
    _t.parity_threshold = PICTURE_THRESHOLD

# The motion itself is in backend/timeline/overlays.py and frontend/src/studio/overlays.ts (one formula each,
# checked against the same cases).
ANIMATIONS: list[RegistryEntry] = [
    RegistryEntry(id="fade", kind="animation", slot="in", name="Fade", description="Fades in.", settings=_speed(0.3)),
    RegistryEntry(id="pop", kind="animation", slot="in", name="Pop", description="Grows into place.", settings=_speed(0.3)),
    RegistryEntry(id="slide-left", kind="animation", slot="in", name="Slide left", description="Slides in from the right.", settings=_speed(0.4)),
    RegistryEntry(id="slide-right", kind="animation", slot="in", name="Slide right", description="Slides in from the left.", settings=_speed(0.4)),
    RegistryEntry(id="slide-up", kind="animation", slot="in", name="Slide up", description="Slides up into place.", settings=_speed(0.4)),
    RegistryEntry(id="slide-down", kind="animation", slot="in", name="Slide down", description="Slides down into place.", settings=_speed(0.4)),
    RegistryEntry(id="typewriter", kind="animation", slot="in", name="Typewriter", description="Types itself in, letter by letter.", settings=_speed(1.0)),
    RegistryEntry(id="fade-out", kind="animation", slot="out", name="Fade", description="Fades out.", settings=_speed(0.3)),
    RegistryEntry(id="pop-out", kind="animation", slot="out", name="Shrink", description="Shrinks away.", settings=_speed(0.3)),
    RegistryEntry(id="slide-left-out", kind="animation", slot="out", name="Slide left", description="Slides out to the left.", settings=_speed(0.4)),
    RegistryEntry(id="slide-right-out", kind="animation", slot="out", name="Slide right", description="Slides out to the right.", settings=_speed(0.4)),
    RegistryEntry(id="slide-up-out", kind="animation", slot="out", name="Slide up", description="Slides up and out.", settings=_speed(0.4)),
    RegistryEntry(id="slide-down-out", kind="animation", slot="out", name="Slide down", description="Slides down and out.", settings=_speed(0.4)),
    RegistryEntry(id="bounce", kind="animation", slot="loop", name="Bounce", description="Hops up and down.", settings=_speed(0.8, "One hop (seconds)")),
    RegistryEntry(id="wiggle", kind="animation", slot="loop", name="Wiggle", description="Tilts from side to side.", settings=_speed(0.8, "One wiggle (seconds)")),
]
for _a in ANIMATIONS:
    _a.parity_threshold = TEXT_THRESHOLD

CAPTION_STYLES: list[RegistryEntry] = [
    RegistryEntry(id="bold", kind="caption", name="Bold", description="Big words, the spoken one highlighted."),
    RegistryEntry(id="clean", kind="caption", name="Clean", description="Smaller, two lines, easy to read."),
    RegistryEntry(id="box", kind="caption", name="Box", description="Words on a dark box."),
    RegistryEntry(id="pop", kind="caption", name="Pop", description="Two words at a time, the spoken one grows."),
    RegistryEntry(id="karaoke", kind="caption", name="Karaoke", description="Each word fills with colour as it is spoken."),
    RegistryEntry(id="typewriter", kind="caption", name="Typewriter", description="Words appear as they are spoken."),
    RegistryEntry(id="minimal", kind="caption", name="Minimal", description="Small and quiet."),
    RegistryEntry(id="none", kind="caption", name="None", description="No captions.", parity_threshold=None),
]
for _c in CAPTION_STYLES:
    if _c.id != "none":
        _c.parity_threshold = TEXT_THRESHOLD


def _looks() -> list[RegistryEntry]:
    from backend.timeline import grade

    return [RegistryEntry(id=k, kind="look", name=name, description=desc, parity_threshold=PICTURE_THRESHOLD,
                          settings=[Setting(key="strength", label="Strength", kind="number", default=100, min=0, max=100, step=1)])
            for k, (name, desc, _) in grade.LOOKS.items()]


def _adjustments() -> list[RegistryEntry]:
    from backend.timeline import grade

    out = []
    for k in [*grade.COLOUR_ADJUST, *grade.DETAIL_ADJUST]:
        low = 0 if k in grade.DETAIL_ADJUST else -100
        out.append(RegistryEntry(id=k, kind="adjust", name=grade.ADJUST_LABELS[k], parity_threshold=PICTURE_THRESHOLD,
                                 settings=[Setting(key="value", label=grade.ADJUST_LABELS[k], kind="number", default=0, min=low, max=100, step=1)]))
    return out


def _effects() -> list[RegistryEntry]:
    from backend.timeline import effects

    out = []
    for e in effects.EFFECTS.values():
        settings = [Setting(key=p.key, label=p.label, kind="choice" if p.choices else "number", default=p.default,
                            min=None if p.choices else p.min, max=None if p.choices else p.max,
                            step=None if p.choices else p.step, choices=list(p.choices)) for p in e.params]
        out.append(RegistryEntry(id=e.id, kind="effect", name=e.name, description=e.description, settings=settings,
                                 parity_threshold=PICTURE_THRESHOLD, meta={"length": e.length}))
    return out


def _fonts() -> list[RegistryEntry]:
    from backend.services import fonts

    out = []
    for f in fonts.VIDEO_FONTS.values():
        m = fonts.metrics(fonts.FontChoice(f.family, f.file, f.bold))
        out.append(RegistryEntry(id=f.id, kind="font", name=f.name, meta={
            "family": f.family, "file": f.file, "emScale": round(m.em_scale, 6), "ascent": round(m.ascent_share, 6)}))
    return out


def _stickers() -> list[RegistryEntry]:
    from backend.services import emoji

    return [RegistryEntry(id=e["cp"], kind="sticker", name=e["name"], meta={"char": e["char"], "group": e["group"]})
            for e in emoji.index()]


ENTRIES: dict[str, RegistryEntry] = {}
for _e in [*TRANSITIONS, *_looks(), *_adjustments(), *_effects(), *ANIMATIONS, *CAPTION_STYLES]:
    ENTRIES[f"{_e.kind}:{_e.id}"] = _e


@lru_cache(maxsize=1)
def _results() -> dict[str, tuple[float, float]]:
    """kind:id -> (lowest SSIM, largest colour difference) measured for it (parity.json, from the parity test)."""
    try:
        data = json.loads(PARITY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for k, v in data.get("entries", {}).items():
        if isinstance(v, dict) and isinstance(v.get("ssim"), (int, float)) and isinstance(v.get("colour"), (int, float)):
            out[k] = (float(v["ssim"]), float(v["colour"]))
    return out


def measured() -> dict[str, float]:
    """kind:id -> the lowest SSIM measured for it."""
    return {k: v[0] for k, v in _results().items()}


def passes(entry: RegistryEntry) -> bool:
    if entry.parity_threshold is None:
        return True
    got = _results().get(f"{entry.kind}:{entry.id}")
    return got is not None and got[0] >= entry.parity_threshold and got[1] <= COLOUR_LIMIT


def get(entry_id: str, kind: str) -> Optional[RegistryEntry]:
    """Any entry, offered or not: the export can still make an old document that uses a hidden one."""
    return ENTRIES.get(f"{kind}:{entry_id}")


def _ffmpeg_has(entry: RegistryEntry) -> bool:
    """False for a transition the ffmpeg on this computer doesn't have (xfade gained transitions over versions)."""
    if entry.kind != "transition" or not entry.xfade:
        return True
    from backend.services import ffmpeg  # here, not at the top: the registry is also used without ffmpeg

    found = ffmpeg.find_tools()
    return found is None or not found.transitions or entry.xfade in found.transitions


def public() -> list[RegistryEntry]:
    out = []
    for e in [*ENTRIES.values(), *_fonts(), *_stickers()]:
        got = measured().get(f"{e.kind}:{e.id}")
        out.append(e.model_copy(update={"hidden": e.hidden or not passes(e) or not _ffmpeg_has(e), "measured": got}))
    return out
