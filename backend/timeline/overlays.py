"""Where text, stickers, pictures, shapes and progress bars sit and how they move.

One model serves both renderers. The export turns it into ASS events (text, shapes, bars: libass draws them)
and ffmpeg overlay expressions (emoji and pictures). The editor's preview (frontend/src/studio/overlays.ts)
runs the same formulas, checked against the same cases (tests/fixtures/overlay_cases.json, written by
tests/test_overlays.py and read by overlays.test.ts), and then draws exactly what libass and ffmpeg draw.

Coordinates are canvas pixels, rotation is degrees clockwise. Times are seconds on the clip's timeline,
rounded to hundredths, the grid ASS events live on.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

from backend.timeline import keyframes as kfm

GRID = 100  # hundredths of a second
LOOP_STEPS = 8  # keys per bounce or wiggle cycle (straight lines between them, in both renderers)
DRAW_STEP = 0.04  # a shape drawing itself in changes every this many seconds
SLIDE_X, SLIDE_Y = 0.12, 0.06  # how far a slide travels, as a share of the canvas width or height
BOUNCE = 0.12  # how high a bounce hops, as a share of the item's height
WIGGLE = 6.0  # degrees either way
POP_FROM = 0.5  # a pop grows from half size
GRADIENT_BANDS = 32
BEZIER_K = 0.5522847498


def grid(t: float) -> float:
    """Round to the hundredth, halves up (the same in Python and JavaScript)."""
    return math.floor(t * GRID + 0.5) / GRID


# --- text --------------------------------------------------------------------------------------------

# Scripts written without spaces between words: a line may break after any character.
_NO_SPACES = re.compile("[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")


def chars(s: str) -> list[str]:
    return list(s)  # code points (JavaScript spreads a string the same way)


def tokens(line: str) -> list[tuple[str, str]]:
    """(separator, piece) pairs: words split at spaces; in scripts without spaces, single characters."""
    out: list[tuple[str, str]] = []
    for word in line.split(" "):
        if word == "":
            continue
        if _NO_SPACES.search(word):
            for n, c in enumerate(chars(word)):
                out.append((" " if n == 0 and out else "", c))
        else:
            out.append((" " if out else "", word))
    return out


class Metrics:
    """What wrapping needs from a font: advances per character (font units), as fonts.parse_font reads them."""

    def __init__(self, units_per_em: int, advances: dict[int, int], default_advance: int, em_scale: float, ascent: float):
        self.units_per_em = units_per_em
        self.advances = advances
        self.default_advance = default_advance
        self.em_scale = em_scale
        self.ascent = ascent

    @classmethod
    def of(cls, m) -> "Metrics":
        """From fonts._Metrics."""
        adv = {cp: m.advances[min(gid, len(m.advances) - 1)] for cp, gid in m.cmap.items()}
        return cls(m.units_per_em, adv, m.default_advance, m.em_scale, m.ascent_share)

    def width(self, text: str, size: float, spacing: float = 0.0) -> float:
        units = 0
        for c in chars(text):
            units += self.advances.get(ord(c), self.default_advance)
        return units * size * self.em_scale / self.units_per_em + spacing * len(chars(text))


def wrap(text: str, m: Metrics, size: float, spacing: float, max_width: float) -> list[str]:
    """Greedy line breaking at spaces (and between characters of Chinese, Japanese, Korean and Thai).
    A word wider than the line keeps a line of its own. Typed line breaks always break."""
    lines: list[str] = []
    for hard in text.split("\n"):
        toks = tokens(hard)
        if not toks:
            lines.append("")
            continue
        cur = toks[0][1]
        for sep, tok in toks[1:]:
            candidate = cur + sep + tok
            if m.width(candidate, size, spacing) <= max_width + 1e-6:
                cur = candidate
            else:
                lines.append(cur)
                cur = tok
        lines.append(cur)
    return lines


@dataclass
class TextLayout:
    lines: list[str]
    widths: list[float]  # each line's width by the font's advances (libass adds kerning; close enough to place)
    size: float  # font size (ASS) before the item's scale
    gap: float  # distance between line centres
    block_w: float
    block_h: float
    align: str
    ascent: float  # where the baseline sits in a line, as a share of the size
    em_scale: float

    def line_anchor(self, i: int) -> tuple[float, float]:
        """Where line i is anchored, from the block's centre, before scaling: its left edge, centre or right
        edge (by the alignment), vertically its middle."""
        y = (i - (len(self.lines) - 1) / 2) * self.gap
        x = {"left": -self.block_w / 2, "right": self.block_w / 2}.get(self.align, 0.0)
        return x, y


def display_text(text: str, uppercase: bool) -> str:
    return text.upper() if uppercase else text


def layout_text(text: str, style, canvas_w: int, m: Metrics) -> TextLayout:
    shown = display_text(text, style.uppercase)
    lines = wrap(shown, m, style.size, style.letter_spacing, style.width * canvas_w)
    widths = [m.width(line, style.size, style.letter_spacing) for line in lines]
    gap = style.size * style.line_height
    block_w = max(widths) if widths else 0.0
    block_h = (len(lines) - 1) * gap + style.size
    return TextLayout(lines, widths, style.size, gap, block_w, block_h, style.align, m.ascent, m.em_scale)


# --- paths (box, shapes, gradient bands) ---------------------------------------------------------------

Cmd = list  # ["m", x, y] | ["l", x, y] | ["b", x1, y1, x2, y2, x3, y3]


def rounded_rect(x0: float, y0: float, x1: float, y1: float, r: float, tail: bool = False) -> list[Cmd]:
    """A closed rounded rectangle (corners as the same cubic curves in both renderers), with an optional
    callout pointer under it."""
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    k = r * BEZIER_K
    path: list[Cmd] = [["m", x0 + r, y0], ["l", x1 - r, y0]]
    if r:
        path.append(["b", x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r])
    path.append(["l", x1, y1 - r])
    if r:
        path.append(["b", x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1])
    if tail:
        w = x1 - x0
        tw = min(w * 0.3, 90.0)
        th = tw * 0.7
        cx = x0 + w * 0.38
        path += [["l", cx + tw / 2, y1], ["l", cx - tw * 0.15, y1 + th], ["l", cx - tw / 2, y1]]
    path.append(["l", x0 + r, y1])
    if r:
        path.append(["b", x0 + r - k, y1, x0, y1 - r + k, x0, y1 - r])
    path.append(["l", x0, y0 + r])
    if r:
        path.append(["b", x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0])
    return path


def box_path(lay: TextLayout, box) -> list[Cmd]:
    """The text box around the block, from the block's centre, before scaling."""
    p = box.padding
    return rounded_rect(-lay.block_w / 2 - p, -lay.block_h / 2 - p, lay.block_w / 2 + p, lay.block_h / 2 + p,
                        box.radius, box.tail)


def scale_path(path: list[Cmd], k: float) -> list[Cmd]:
    return [[c[0], *(v * k for v in c[1:])] for c in path]


def shape_lines(shape: str, w: float, h: float) -> list[list[tuple[float, float]]]:
    """A shape as polylines around its centre: each is stroked with round ends and joins."""
    hw, hh = w / 2, h / 2
    if shape == "rect":
        return [[(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh), (-hw, -hh)]]
    if shape == "circle":
        n = 64
        return [[(hw * math.cos(2 * math.pi * i / n - math.pi / 2), hh * math.sin(2 * math.pi * i / n - math.pi / 2))
                 for i in range(n + 1)]]
    if shape in ("underline", "highlight"):
        return [[(-hw, 0.0), (hw, 0.0)]]
    if shape == "arrow":
        head = min(w * 0.3, h)
        return [[(-hw, 0.0), (hw, 0.0)], [(hw - head, -hh), (hw, 0.0), (hw - head, hh)]]
    if shape == "check":
        return [[(-hw, 0.0), (-w / 6, hh), (hw, -hh)]]
    if shape == "cross":
        return [[(-hw, -hh), (hw, hh)], [(hw, -hh), (-hw, hh)]]
    raise ValueError(f"unknown shape {shape!r}")


def flip_lines(lines: list[list[tuple[float, float]]], flip_x: bool, flip_y: bool) -> list[list[tuple[float, float]]]:
    """A shape mirrored about its centre, before it is turned (frontend/src/studio/overlays.ts flipLines)."""
    if not (flip_x or flip_y):
        return lines
    sx, sy = (-1.0 if flip_x else 1.0), (-1.0 if flip_y else 1.0)
    return [[(x * sx, y * sy) for x, y in line] for line in lines]


def shape_width(shape: str, thickness: float, h: float) -> float:
    """The stroke width: a highlighter is a band as tall as the shape."""
    return h if shape == "highlight" else thickness


def partial(lines: list[list[tuple[float, float]]], frac: float) -> list[list[tuple[float, float]]]:
    """The first `frac` of the shape by length, for drawing it in."""
    if frac >= 1:
        return lines
    total = sum(math.dist(a, b) for pl in lines for a, b in zip(pl, pl[1:]))
    left = total * max(0.0, frac)
    out: list[list[tuple[float, float]]] = []
    for pl in lines:
        if left <= 0:
            break
        part = [pl[0]]
        for a, b in zip(pl, pl[1:]):
            d = math.dist(a, b)
            if d <= left:
                part.append(b)
                left -= d
            else:
                f = left / d if d else 0.0
                part.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
                left = 0
                break
        if len(part) > 1:
            out.append(part)
    return out


def segments(lines: list[list[tuple[float, float]]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Every straight piece on its own: libass strokes each as a capsule, and the joins come out round."""
    return [(a, b) for pl in lines for a, b in zip(pl, pl[1:])]


def gradient_bands(lay: TextLayout, top: str, bottom: str) -> list[tuple[float, float, str]]:
    """Horizontal bands across the text block (from its centre, before scaling): y0, y1, colour."""
    out = []
    y0 = -lay.block_h / 2
    step = lay.block_h / GRADIENT_BANDS
    for k in range(GRADIENT_BANDS):
        out.append((y0 + k * step, y0 + (k + 1) * step, mix_hex(top, bottom, (k + 0.5) / GRADIENT_BANDS)))
    return out


def mix_hex(a: str, b: str, f: float) -> str:
    ca = [int(a[i: i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i: i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{math.floor(x + (y - x) * f + 0.5):02X}" for x, y in zip(ca, cb))


# --- motion -------------------------------------------------------------------------------------------


@dataclass
class Key:
    t: float  # timeline seconds, on the grid
    dx: float = 0.0
    dy: float = 0.0
    s: float = 1.0  # animation scale (the item's own scale is separate)
    rot: float = 0.0  # degrees clockwise, the item's own rotation included
    alpha: float = 1.0  # the item's opacity included
    chars: int = -1  # typewriter: characters shown from this key on (-1: all)
    draw: float = 1.0  # shapes: how much is drawn from this key on


@dataclass
class Motion:
    start: float
    end: float
    keys: list[Key]
    fade_in: Optional[tuple[float, float]] = None  # (from, to) timeline seconds: opacity rises from 0 to full
    fade_out: Optional[tuple[float, float]] = None

    def at(self, t: float) -> Key:
        """The values at time t: straight lines between keys; typewriter and drawing step at keys."""
        ks = self.keys
        if t <= ks[0].t:
            return ks[0]
        for a, b in zip(ks, ks[1:]):
            if t < b.t:
                f = (t - a.t) / (b.t - a.t)
                return Key(t, *(getattr(a, n) + (getattr(b, n) - getattr(a, n)) * f for n in ("dx", "dy", "s", "rot", "alpha")),
                           chars=a.chars, draw=a.draw)
        return ks[-1]


def _interp(pts: list[tuple[float, float]], u: float) -> float:
    if u <= pts[0][0]:
        return pts[0][1]
    for (u0, v0), (u1, v1) in zip(pts, pts[1:]):
        if u <= u1:
            return v0 if u1 == u0 else v0 + (v1 - v0) * (u - u0) / (u1 - u0)
    return pts[-1][1]


class _NoAnimation:
    in_ = out = loop = None


def motion(item, canvas_w: int, canvas_h: int, height: float, n_chars: int = 0) -> Motion:
    """Keys for an overlay item: in, out and while-showing animations, typewriter and drawing in.
    `height` is the item's height on the canvas (for how high it bounces)."""
    t0, t1 = grid(item.start), grid(item.start + item.duration)
    total = max(t1 - t0, 1 / GRID)
    anim = getattr(item, "animation", None) or _NoAnimation  # video items move by keyframes only
    d_in = anim.in_.duration if anim.in_ else 0.0
    d_out = anim.out.duration if anim.out else 0.0
    if d_in + d_out > total:
        f = total / (d_in + d_out)
        d_in, d_out = d_in * f, d_out * f
    parts: dict[str, list[list[tuple[float, float]]]] = {"dx": [], "dy": [], "s": [], "rot": [], "alpha": []}
    breaks: set[float] = {0.0, total}
    fade_in = fade_out = None

    def add(channel: str, pts: list[tuple[float, float]]) -> None:
        parts[channel].append(pts)
        breaks.update(u for u, _ in pts)

    sx, sy = SLIDE_X * canvas_w, SLIDE_Y * canvas_h
    slide = {"slide-left": (sx, 0.0), "slide-right": (-sx, 0.0), "slide-up": (0.0, sy), "slide-down": (0.0, -sy)}
    typing = 0.0
    if anim.in_:
        a = anim.in_.id
        if a == "pop":
            add("s", [(0.0, POP_FROM), (d_in, 1.0)])
            fade_in = (0.0, d_in / 2)
        elif a in slide:
            dx, dy = slide[a]
            add("dx", [(0.0, dx), (d_in, 0.0)])
            add("dy", [(0.0, dy), (d_in, 0.0)])
            fade_in = (0.0, d_in)
        elif a == "typewriter":
            typing = d_in
        else:  # fade
            fade_in = (0.0, d_in)
    if anim.out:
        a = anim.out.id.removesuffix("-out")
        b = total - d_out
        if a == "pop":
            add("s", [(b, 1.0), (total, POP_FROM)])
            fade_out = (b + d_out / 2, total)
        elif a in slide:
            dx, dy = slide[a]
            add("dx", [(b, 0.0), (total, -dx)])
            add("dy", [(b, 0.0), (total, -dy)])
            fade_out = (b, total)
        else:
            fade_out = (b, total)
    if fade_in:
        add("alpha", [(fade_in[0], 0.0), (fade_in[1], 1.0)])
    if fade_out:
        add("alpha", [(fade_out[0], 1.0), (fade_out[1], 0.0)])
    if anim.loop:
        period = anim.loop.duration
        n = int(math.floor(total / period * LOOP_STEPS + 1e-9))
        us = [k * period / LOOP_STEPS for k in range(n + 1)] + [total]
        if anim.loop.id == "bounce":
            hop = BOUNCE * height
            add("dy", [(u, -hop * abs(math.sin(math.pi * u / period))) for u in us])
        else:  # wiggle
            add("rot", [(u, WIGGLE * math.sin(2 * math.pi * u / period)) for u in us])
    draw_on = getattr(item, "draw_on", 0.0) or 0.0
    if draw_on > 0:
        k = 1
        while k * DRAW_STEP < min(draw_on, total):
            breaks.add(k * DRAW_STEP)
            k += 1
    if typing > 0 and n_chars > 1:
        for i in range(1, n_chars):
            breaks.add(typing * i / n_chars)

    # Keyframes (Advanced mode) set the item's own position, size, turn and opacity over time; the animations
    # above still play on top of them.
    kf = getattr(item, "keyframes", None) or {}
    kx, ky, kscale, krot, kop = (kfm.keyed(kf, c) for c in kfm.CHANNELS)
    for ch in (kx, ky, kscale, krot, kop):
        if ch:
            breaks.update(kfm.points(ch, total))

    times = sorted({grid(t0 + u) for u in breaks if 0 <= u <= total + 1e-9} | {t0, t1})
    times = [t for t in times if t0 <= t <= t1]
    tr = item.transform
    keys: list[Key] = []
    for t in times:
        u = t - t0
        key = Key(t)
        key.dx = sum(_interp(p, u) for p in parts["dx"])
        key.dy = sum(_interp(p, u) for p in parts["dy"])
        key.s = math.prod(_interp(p, u) for p in parts["s"]) if parts["s"] else 1.0
        if kx:
            key.dx += (kfm.value_at(kx, u, tr.x) - tr.x) * canvas_w
        if ky:
            key.dy += (kfm.value_at(ky, u, tr.y) - tr.y) * canvas_h
        if kscale:
            key.s *= kfm.value_at(kscale, u, tr.scale) / tr.scale
        rotation = kfm.value_at(krot, u, tr.rotation) if krot else tr.rotation
        opacity = kfm.value_at(kop, u, tr.opacity) if kop else tr.opacity
        key.rot = rotation + sum(_interp(p, u) for p in parts["rot"])
        key.alpha = opacity * (math.prod(_interp(p, u) for p in parts["alpha"]) if parts["alpha"] else 1.0)
        if typing > 0 and n_chars > 0:
            key.chars = n_chars if u >= typing - 1e-9 else min(n_chars, int(math.floor(n_chars * u / typing + 1e-9)) + 1)
        if draw_on > 0:
            key.draw = min(1.0, (math.floor(u / DRAW_STEP + 1e-9) + 1) * DRAW_STEP / draw_on)
        keys.append(key)

    def absolute(span):
        return (grid(t0 + span[0]), grid(t0 + span[1])) if span else None

    return Motion(t0, t1, keys, absolute(fade_in), absolute(fade_out))


# --- slices: what libass draws between two keys ------------------------------------------------------------


@dataclass
class Slice:
    """One element (a text line, the box, a shape) between two keys, as one ASS event: it moves in a
    straight line from p0 to p1, turns around `org`, and scales and fades evenly."""

    t0: float
    t1: float
    p0: tuple[float, float]
    p1: tuple[float, float]
    org: tuple[float, float]
    s0: float
    s1: float
    r0: float
    r1: float
    a0: float
    a1: float
    chars: int = -1
    draw: float = 1.0


def slices(mo: Motion, centre: tuple[float, float], offset: tuple[float, float], scale: float) -> list[Slice]:
    """An element `offset` from the item's centre (before scaling by `scale`, the item's own scale).

    Between two keys libass moves an element in a straight line while turning it around a fixed point.
    The element's position is corrected by the turn at the slice's start, so a turned item slides along its
    path instead of swinging around the fixed point. While the turn itself changes (a wiggle), that
    correction is approximate; both renderers make the same one, so they still agree."""
    out: list[Slice] = []
    cx, cy = centre
    for a, b in zip(mo.keys, mo.keys[1:]):
        org = (cx + a.dx, cy + a.dy)
        rad = math.radians(a.rot)
        cos, sin = math.cos(rad), math.sin(rad)

        # The element's own offset turns with it inside libass, so only the centre's travel is corrected.
        def anchor(k: Key) -> tuple[float, float]:
            mx, my = cx + k.dx, cy + k.dy
            vx, vy = mx - org[0], my - org[1]
            bx, by = org[0] + vx * cos + vy * sin, org[1] - vx * sin + vy * cos
            return (bx + offset[0] * scale * k.s, by + offset[1] * scale * k.s)

        out.append(Slice(a.t, b.t, anchor(a), anchor(b), org, a.s, b.s, a.rot, b.rot, a.alpha, b.alpha, a.chars, a.draw))
    return out


def text_chars(lay: TextLayout) -> int:
    return sum(len(chars(line)) for line in lay.lines)
