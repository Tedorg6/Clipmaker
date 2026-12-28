"""Text, stickers, pictures, shapes and progress bars in the export.

Items are drawn in order, bottom to top. Runs of text, shapes and bars become one ASS file each (libass draws
them); an emoji or a picture is an ffmpeg overlay of its image file; a gradient text fill is painted through
a mask of its letters. Everything moves by the keys in overlays.py, which the preview follows too.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Union

import numpy as np

from backend.services import emoji, fonts
from backend.timeline import inset
from backend.timeline import keyframes as kfm
from backend.timeline import overlays as ov
from backend.timeline.document import (
    ImageItem, OverlayTrack, ProgressItem, ShapeItem, StickerItem, TextItem, TimelineDoc, VideoItem, VideoTrack,
)

HIGHLIGHT_OPACITY = 0.45  # a highlighter stroke is see-through


class OverlayError(ValueError):
    pass


# --- fonts ---------------------------------------------------------------------------------------------


def font_for(style_font: str, text: str, imported: dict[str, fonts.FontChoice]) -> fonts.FontChoice:
    """The font a text is drawn with: a Noto font when it's mostly in another script (as captions do),
    else the chosen video font or imported font."""
    sf = fonts.script_font(text)
    if sf is not None:
        return sf
    vf = fonts.VIDEO_FONTS.get(style_font)
    if vf is not None:
        return fonts.FontChoice(vf.family, vf.file, vf.bold)
    fc = imported.get(style_font)
    if fc is None:
        raise OverlayError(f"the font file for {style_font!r} is missing")
    return fc


def text_layout(item: TextItem, canvas_w: int, imported: dict[str, fonts.FontChoice]) -> tuple[ov.TextLayout, fonts.FontChoice]:
    shown = ov.display_text(item.text, item.style.uppercase)
    font = font_for(item.style.font, shown, imported)
    m = ov.Metrics.of(fonts.metrics(font))
    return ov.layout_text(item.text, item.style, canvas_w, m), font


# --- ASS writing ---------------------------------------------------------------------------------------


def ass_color(hex_color: str) -> str:
    return f"&H{hex_color[5:7]}{hex_color[3:5]}{hex_color[1:3]}&".upper()


def ass_alpha(opacity: float) -> str:
    return f"&H{max(0, min(255, math.floor(255 * (1 - opacity) + 0.5))):02X}&"


def ass_time(t: float) -> str:
    cs = math.floor(t * 100 + 0.5)
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def escape(text: str) -> str:
    """Typed text, shown exactly: braces would start ASS tags and a backslash could start \\N."""
    out = []
    for c in text:
        if c == "{":
            out.append("\\{")
        elif c == "}":
            out.append("\\}")
        elif c == "\\":
            out.append("\\\u200b")  # a zero-width space after it: never read as \N, \n or \h
        else:
            out.append(c)
    return "".join(out)


def n(v: float) -> str:
    """A number for ASS: two decimals, no trailing zeros."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def drawing(path: list[ov.Cmd]) -> str:
    return " ".join(c[0] + " " + " ".join(n(v) for v in c[1:]) for c in path)


def header(w: int, h: int) -> str:
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "Kerning: yes", "YCbCr Matrix: TV.709", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding",
        "Style: O,Anton,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]) + "\n"


def event(layer: int, sl: ov.Slice, tags: str, body: str, alphas: dict[str, float]) -> str:
    """One element over one slice: position, turn, scale and fade from the slice, plus its own tags.
    `alphas` gives each colour's own opacity (1: fill, 3: outline, 4: shadow), multiplied by the fade."""
    ms = math.floor((sl.t1 - sl.t0) * 1000 + 0.5)
    if sl.p0 == sl.p1:
        pos = f"\\pos({n(sl.p0[0])},{n(sl.p0[1])})"
    else:
        pos = f"\\move({n(sl.p0[0])},{n(sl.p0[1])},{n(sl.p1[0])},{n(sl.p1[1])},0,{ms})"
    start = [f"\\{k}a{ass_alpha(v * sl.a0)}" for k, v in alphas.items()]
    parts = [pos, f"\\org({n(sl.org[0])},{n(sl.org[1])})", tags, f"\\fscx{n(sl.s0 * 100)}\\fscy{n(sl.s0 * 100)}",
             f"\\frz{n(-sl.r0)}", *start]
    change = []
    if sl.s1 != sl.s0:
        change.append(f"\\fscx{n(sl.s1 * 100)}\\fscy{n(sl.s1 * 100)}")
    if sl.r1 != sl.r0:
        change.append(f"\\frz{n(-sl.r1)}")
    if sl.a1 != sl.a0:
        change += [f"\\{k}a{ass_alpha(v * sl.a1)}" for k, v in alphas.items()]
    if change:
        parts.append(f"\\t(0,{ms},{''.join(change)})")
    return f"Dialogue: {layer},{ass_time(sl.t0)},{ass_time(sl.t1)},O,,0,0,0,,{{{''.join(parts)}}}{body}\n"


@dataclass
class TextParts:
    """What drawing one text item needs, worked out once."""

    item: TextItem
    lay: ov.TextLayout
    font: fonts.FontChoice
    mo: ov.Motion
    centre: tuple[float, float]


def text_parts(item: TextItem, doc: TimelineDoc, imported: dict[str, fonts.FontChoice]) -> TextParts:
    lay, font = text_layout(item, doc.canvas.width, imported)
    scale = item.transform.scale
    mo = ov.motion(item, doc.canvas.width, doc.canvas.height, lay.block_h * scale, ov.text_chars(lay))
    centre = (item.transform.x * doc.canvas.width, item.transform.y * doc.canvas.height)
    return TextParts(item, lay, font, mo, centre)


def _line_body(line: str, shown: int) -> str:
    """The line with only its first `shown` characters visible (typewriter); the rest keep their room."""
    cs = ov.chars(line)
    if shown < 0 or shown >= len(cs):
        return escape(line)
    hidden = "{\\1a&HFF&\\3a&HFF&\\4a&HFF&}"
    return escape("".join(cs[:shown])) + hidden + escape("".join(cs[shown:]))


def text_events(tp: TextParts, layer: int, mode: str = "main") -> list[str]:
    """mode "main": box, shadow, outline and fill (the fill left out when it's a gradient, painted later).
    "mask": the letters alone in white, for painting a gradient through."""
    it, lay, st = tp.item, tp.lay, tp.item.style
    S = it.transform.scale
    out: list[str] = []
    an = {"left": 4, "right": 6}.get(lay.align, 5)
    family = tp.font.family.replace(",", " ")
    if mode == "main" and st.box is not None:
        path = ov.scale_path(ov.box_path(lay, st.box), S)
        for sl in ov.slices(tp.mo, tp.centre, (0.0, 0.0), S):
            out.append(event(layer, sl, f"\\an7\\bord0\\shad0\\1c{ass_color(st.box.color)}\\p1", drawing(path) + "{\\p0}",
                             {"1": st.box.opacity}))
    base = f"\\an{an}\\fn{family}\\b{1 if tp.font.bold else 0}\\fs{n(lay.size * S)}\\fsp{n(st.letter_spacing * S)}"
    if mode == "mask":
        tags = base + "\\bord0\\shad0\\1c&HFFFFFF&"
        alphas = {"1": 1.0}
    else:
        sh = st.shadow
        tags = (base + f"\\bord{n(st.stroke.width * S)}\\1c{ass_color(st.fill)}\\3c{ass_color(st.stroke.color)}"
                + (f"\\xshad{n(sh.x * S)}\\yshad{n(sh.y * S)}\\4c{ass_color(sh.color)}" if sh else "\\shad0"))
        alphas = {"1": 0.0 if st.fill2 else 1.0, "3": 1.0, "4": sh.opacity if sh else 0.0}
    before = 0
    for i, line in enumerate(lay.lines):
        count = len(ov.chars(line))
        if line.strip():
            off = lay.line_anchor(i)
            for sl in ov.slices(tp.mo, tp.centre, off, S):
                shown = -1 if sl.chars < 0 else max(0, min(count, sl.chars - before))
                if shown == 0:
                    continue
                out.append(event(layer + 1, sl, tags, _line_body(line, shown), alphas))
        before += count
    return out


def shape_events(item: ShapeItem, doc: TimelineDoc, layer: int) -> list[str]:
    S = item.transform.scale
    w, h = item.width * S, item.height * S
    mo = ov.motion(item, doc.canvas.width, doc.canvas.height, h)
    centre = (item.transform.x * doc.canvas.width, item.transform.y * doc.canvas.height)
    lines = ov.flip_lines(ov.shape_lines(item.shape, w, h), item.transform.flip_x, item.transform.flip_y)
    stroke = ov.shape_width(item.shape, item.thickness * S, h)
    opacity = HIGHLIGHT_OPACITY if item.shape == "highlight" else 1.0
    out = []
    for sl in ov.slices(mo, centre, (0.0, 0.0), 1.0):
        segs = ov.segments(ov.partial(lines, sl.draw))
        if not segs:
            continue
        path = " ".join(f"m {n(a[0])} {n(a[1])} l {n(b[0])} {n(b[1])}" for a, b in segs)
        tags = f"\\an7\\shad0\\bord{n(stroke / 2)}\\3c{ass_color(item.color)}\\p1"
        out.append(event(layer, sl, tags, path + "{\\p0}", {"1": 0.0, "3": opacity}))
    return out


def progress_events(item: ProgressItem, doc: TimelineDoc, layer: int) -> list[str]:
    """The track, then the bar growing from nothing to the full width over the item's time."""
    W, H = doc.canvas.width, doc.canvas.height
    th = item.thickness
    y = 0.0 if item.position == "top" else H - th
    t0, t1 = ov.grid(item.start), ov.grid(item.start + item.duration)
    ms = math.floor((t1 - t0) * 1000 + 0.5)
    rect = f"m 0 0 l {W} 0 l {W} {n(th)} l 0 {n(th)}"
    op = item.transform.opacity
    common = f"\\an7\\pos(0,{n(y)})\\bord0\\shad0\\p1"
    track = (f"Dialogue: {layer},{ass_time(t0)},{ass_time(t1)},O,,0,0,0,,"
             f"{{{common}\\1c{ass_color(item.track_color)}\\1a{ass_alpha(item.track_opacity * op)}}}{rect}{{\\p0}}\n")
    bar = (f"Dialogue: {layer + 1},{ass_time(t0)},{ass_time(t1)},O,,0,0,0,,"
           f"{{{common}\\1c{ass_color(item.color)}\\1a{ass_alpha(op)}\\fscx0\\t(0,{ms},\\fscx100)}}{rect}{{\\p0}}\n")
    return [track, bar]


# --- pictures (emoji and images) ------------------------------------------------------------------------


@dataclass
class Picture:
    item: Union[StickerItem, ImageItem]
    file: Path
    width: float  # on the canvas, at rest (after the item's own scale)
    height: Optional[float]  # None: keep the picture's shape
    mo: ov.Motion
    centre: tuple[float, float]


def picture(item: Union[StickerItem, ImageItem], doc: TimelineDoc, files: dict[str, Path],
            sizes: dict[str, tuple[int, int]]) -> Picture:
    S = item.transform.scale
    centre = (item.transform.x * doc.canvas.width, item.transform.y * doc.canvas.height)
    if isinstance(item, StickerItem):
        f = emoji.file_for(item.emoji)
        if f is None:
            raise OverlayError(f"the picture for the emoji in {item.id!r} is missing")
        w = h = item.size * S
        return Picture(item, f, w, h, ov.motion(item, doc.canvas.width, doc.canvas.height, h), centre)
    f = files.get(item.asset_id)
    if f is None:
        raise OverlayError(f"the file for {item.asset_id!r} is missing")
    iw, ih = sizes.get(item.asset_id, (1, 1))
    w = item.width * S
    h = w * ih / iw
    return Picture(item, f, w, None, ov.motion(item, doc.canvas.width, doc.canvas.height, h), centre)


def piecewise(keys: list[tuple[float, float]]) -> str:
    """A straight-line-between-keys value of t, as an ffmpeg expression (a flat sum: no deep nesting)."""
    if all(abs(v - keys[0][1]) < 1e-9 for _, v in keys):
        return f"{keys[0][1]:.6g}"
    terms = [f"{keys[0][1]:.6g}*lt(t,{keys[0][0]:.2f})"]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t1 <= t0:
            continue
        slope = (v1 - v0) / (t1 - t0)
        line = f"{v0:.6g}" if abs(slope) < 1e-6 else f"{v0:.6g}+(t-{t0:.2f})*{slope:.6g}"
        terms.append(f"gte(t,{t0:.2f})*lt(t,{t1:.2f})*({line})")
    terms.append(f"{keys[-1][1]:.6g}*gte(t,{keys[-1][0]:.2f})")
    return "+".join(terms)


def turn_and_scale(mo: ov.Motion) -> list[str]:
    """Filters that turn and grow a picture by its keys (it stays centred: the overlay places its middle). The
    corners a turn uncovers are filled with transparent black: rotate's c=none leaves them unpainted, so a
    reused frame buffer shows earlier frames there while the angle changes."""
    chain = []
    rots = [(k.t, math.radians(k.rot)) for k in mo.keys]
    if any(abs(r) > 1e-9 for _, r in rots):
        chain.append(f"rotate=a='{piecewise(rots)}':ow='hypot(iw,ih)':oh='hypot(iw,ih)':c=black@0")
    scales = [(k.t, k.s) for k in mo.keys]
    if any(abs(s - 1) > 1e-9 for _, s in scales):
        chain.append(f"scale=w='max(2,iw*({piecewise(scales)}))':h=-1:eval=frame")
    return chain


def opacity(mo: ov.Motion, item, name: str, files: dict, fps: float) -> list[str]:
    """Filters for how see-through a picture is: a fixed level and fades, or, when its opacity has keyframes,
    the level at every frame (sent to the filter as the frames pass). Chain it before turn_and_scale: in ffmpeg
    6.1 a frame-by-frame scale that comes before a sendcmd stops changing size (fading and resizing commute)."""
    if kfm.keyed(item.keyframes, "opacity"):
        step = 1.0 / fps
        lines, last, n = [], None, 0
        while mo.start + n * step <= mo.end + step:
            t = mo.start + n * step
            a = round(min(1.0, max(0.0, mo.at(t).alpha)), 4)
            if a != last:
                lines.append(f"{math.floor(t * 10000) / 10000:.4f} [enter] colorchannelmixer@{name} aa {a:.4f};")
                last = a
            n += 1
        files[f"{name}.cmd"] = "\n".join(lines) + "\n"
        return [f"sendcmd=f={name}.cmd", f"colorchannelmixer@{name}=aa={round(mo.at(mo.start).alpha, 4):.4f}"]
    chain = []
    op = item.transform.opacity
    if op < 1:
        chain.append(f"colorchannelmixer=aa={op:.4f}")
    if mo.fade_in and mo.fade_in[1] > mo.fade_in[0]:
        a, b = mo.fade_in
        chain.append(f"fade=t=in:st={a:.2f}:d={b - a:.2f}:alpha=1")
    if mo.fade_out and mo.fade_out[1] > mo.fade_out[0]:
        a, b = mo.fade_out
        chain.append(f"fade=t=out:st={a:.2f}:d={b - a:.2f}:alpha=1")
    return chain


def flips(transform) -> list[str]:
    return (["hflip"] if transform.flip_x else []) + (["vflip"] if transform.flip_y else [])


def place(mo: ov.Motion, centre: tuple[float, float], base: str, pic: str, out: str, always: bool = False) -> str:
    """Put a picture's middle where its keys say, over `base`, while the item shows (`always`: the base is
    the item's own time, so no limit is needed)."""
    cx = piecewise([(k.t, centre[0] + k.dx) for k in mo.keys])
    cy = piecewise([(k.t, centre[1] + k.dy) for k in mo.keys])
    when = "" if always else f":enable='between(t,{mo.start:.2f},{mo.end - 0.001:.3f})'"
    return f"{base}{pic}overlay=x='{cx}-w/2':y='{cy}-h/2':eval=frame:eof_action=pass{when}[{out}]"


def picture_chain(p: Picture, inp: str, out: str, base: str, fps: float, files: Optional[dict] = None,
                  from_t: Optional[float] = None) -> list[str]:
    """Filters that size, turn, fade and place one picture over `base`. `from_t`: only part of the video is made
    (a quick preview), so the picture's frames before then are dropped before anything else is done to them."""
    size = f"{max(2, round(p.width))}:{max(2, round(p.height)) if p.height else -1}"
    early = [f"trim=start={from_t:.6f}"] if from_t is not None and from_t > p.mo.start else []
    chain = [f"setpts=PTS-STARTPTS+{p.mo.start:.2f}/TB", *early, "format=rgba", f"scale={size}:flags=lanczos",
             *flips(p.item.transform), *opacity(p.mo, p.item, f"a{out}", files if files is not None else {}, fps), *turn_and_scale(p.mo)]
    return [f"{inp}{','.join(chain)}[pic{out}]", place(p.mo, p.centre, base, f"[pic{out}]", out)]


# --- the passes ---------------------------------------------------------------------------------------


@dataclass
class AssPass:
    name: str  # file name in the job folder
    text: str


@dataclass
class PicturePass:
    pic: Picture


@dataclass
class GradientPass:
    """A gradient fill: a picture of the bands moves, grows and turns like the text, and shows through the
    letters (the mask, an ASS file of the letters alone in white)."""
    mask: str
    picture: str  # file name of the bands, already at their size on the canvas
    mo: ov.Motion
    centre: tuple[float, float]


def band_picture(tp: TextParts) -> bytes:
    """The gradient's 32 bands as a picture the size of the text block (and its margin) on the canvas: the
    same bands the preview paints, row by row, so they meet without seams. The first and last bands reach
    into the margin, so a letter that pokes out of the block keeps the end colours."""
    lay, st, S = tp.lay, tp.item.style, tp.item.transform.scale
    margin = lay.size * 0.5
    w = max(2, round((lay.block_w + 2 * margin) * S))
    h = max(2, round((lay.block_h + 2 * margin) * S))
    bands = ov.gradient_bands(lay, st.fill, st.fill2 or st.fill)
    y = (np.arange(h) + 0.5) / S - margin - lay.block_h / 2  # each row's middle, from the block's centre
    step = lay.block_h / len(bands)
    k = np.clip(np.floor((y + lay.block_h / 2) / step), 0, len(bands) - 1).astype(int)
    colors = np.array([inset.hex_rgb(c) for _, _, c in bands], np.uint8)[k]
    img = np.repeat(colors[:, None, :], w, axis=1)
    return inset.png(np.concatenate([img, np.full((h, w, 1), 255, np.uint8)], axis=2))


@dataclass
class VideoPass:
    item: VideoItem  # an inset video (picture in picture), cut to the end of the edit


@dataclass
class Plan:
    passes: list[Union[AssPass, PicturePass, GradientPass, VideoPass]] = field(default_factory=list)
    files: dict[str, str | bytes] = field(default_factory=dict)  # name -> ASS text, or a picture's bytes
    fonts: set[Path] = field(default_factory=set)


def items_in_order(doc: TimelineDoc) -> list:
    """Overlay items bottom to top: tracks in order, items in order. Hidden tracks are left out."""
    return [it for t in doc.tracks if isinstance(t, OverlayTrack) and not t.hidden for it in t.items
            if ov.grid(it.start) < ov.grid(min(it.start + it.duration, doc.duration))]


def plan(doc: TimelineDoc, files: dict[str, Path], sizes: dict[str, tuple[int, int]],
         imported: dict[str, fonts.FontChoice]) -> Plan:
    """The passes that draw every overlay track and inset video track, bottom to top, in track order."""
    out = Plan()
    W, H = doc.canvas.width, doc.canvas.height
    batch: list[str] = []
    layer = 0

    def flush() -> None:
        nonlocal batch
        if batch:
            name = f"overlay{len(out.files)}.ass"
            out.files[name] = header(W, H) + "".join(batch)
            out.passes.append(AssPass(name, out.files[name]))
            batch = []

    shown = {id(it) for it in items_in_order(doc)}
    for track in doc.tracks:
        if isinstance(track, VideoTrack) and not track.main and not track.hidden:
            for v in track.items:
                if v.start < doc.duration - 0.01:
                    flush()
                    if v.end > doc.duration:  # cut its end off, keeping its speed
                        v = v.model_copy(update={"source_out": v.source_in + (doc.duration - v.start) * v.speed})
                    out.passes.append(VideoPass(v))
            continue
        if not isinstance(track, OverlayTrack) or track.hidden:
            continue
        for it in track.items:
            if id(it) not in shown:
                continue
            if it.start + it.duration > doc.duration:
                it = it.model_copy(update={"duration": max(0.01, doc.duration - it.start)})
            layer += 3
            if isinstance(it, TextItem):
                tp = text_parts(it, doc, imported)
                out.fonts.add(tp.font.path)
                batch += text_events(tp, layer)
                if it.style.fill2:
                    flush()
                    k = len(out.files)
                    mask, bands = f"mask{k}.ass", f"gradient{k}.png"
                    out.files[mask] = header(W, H) + "".join(text_events(tp, 1, "mask"))
                    out.files[bands] = band_picture(tp)  # type: ignore[assignment]  # pictures are bytes
                    out.passes.append(GradientPass(mask, bands, tp.mo, tp.centre))
            elif isinstance(it, ShapeItem):
                batch += shape_events(it, doc, layer)
            elif isinstance(it, ProgressItem):
                batch += progress_events(it, doc, layer)
            else:
                flush()
                out.passes.append(PicturePass(picture(it, doc, files, sizes)))
    flush()
    return out
