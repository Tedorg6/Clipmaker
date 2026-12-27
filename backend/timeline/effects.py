"""The effects: what each does at every frame, and the ffmpeg steps that do it.

frontend/src/studio/effects.ts works out the same numbers for the preview; tests/test_effects.py writes them for
a set of moments to tests/golden/effect_cases.json and effects.test.ts checks the preview gets the same.

Times are seconds from the start of the piece (the effect's own `start` is counted from there too), at whole
frames: the export works frame by frame, and the preview shows the frame the export would. Sizes are pixels of
the export frame; the preview scales them to its own size. Moving pictures (shake and zooms) are a bigger copy
laid over the frame (scale + overlay, both bilinear, which sample as the preview's textures do); blur is gblur
with steps=3, within 0.3% SSIM of a true Gaussian, which is what the preview draws.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from backend.timeline.document import EffectRef

EPS = 1e-6  # so that a frame exactly on a boundary falls the same side of it in ffmpeg, Python and TypeScript


@dataclass(frozen=True)
class Param:
    key: str
    label: str
    default: float | str
    min: float = 0
    max: float = 1
    step: float = 0.01
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Effect:
    id: str
    name: str
    description: str
    length: float  # default length in seconds; 0: to the end of the piece
    params: tuple[Param, ...] = ()


def _length(default: float) -> Param:
    return Param("length", "Length (seconds)", default, 0, 30, 0.1)


EFFECTS: dict[str, Effect] = {e.id: e for e in [
    Effect("shake", "Shake", "The picture shakes, like a hand-held camera bumped.", 1.0,
           (Param("amount", "Strength (pixels)", 16, 2, 60, 1), _length(1.0))),
    Effect("zoom-pulse", "Zoom pulse", "Quick zooms in, again and again, like a beat.", 2.0,
           (Param("amount", "Zoom (%)", 8, 2, 30, 1), Param("every", "Every (seconds)", 0.5, 0.2, 2, 0.05), _length(2.0))),
    Effect("slow-zoom", "Slow zoom", "A slow push in (or out) across the piece.", 0,
           (Param("amount", "Zoom (%)", 12, 2, 40, 1), Param("direction", "Direction", "in", choices=("in", "out")), _length(0))),
    Effect("punch-in", "Punch in", "A quick zoom in and back out, on a word that matters.", 0.6,
           (Param("amount", "Zoom (%)", 15, 4, 40, 1), _length(0.6))),
    Effect("blur-in", "Blur in", "Starts blurred and comes into focus.", 0.6,
           (Param("amount", "Blur (pixels)", 24, 2, 60, 1), _length(0.6))),
    Effect("blur-out", "Blur out", "Goes out of focus at the end.", 0.6,
           (Param("amount", "Blur (pixels)", 24, 2, 60, 1), _length(0.6))),
    Effect("rgb-split", "RGB split", "Red and blue drift apart, a glitchy look.", 1.0,
           (Param("amount", "Distance (pixels)", 8, 1, 40, 1), _length(1.0))),
    Effect("flash", "Flash", "A white flash that fades.", 0.3,
           (Param("amount", "Brightness (%)", 100, 10, 100, 5), _length(0.3))),
    Effect("bw-pop", "Black-and-white pop", "Black and white for a moment, then the color pops back.", 1.0,
           (_length(1.0),)),
    Effect("mirror", "Mirror", "The right half shows the left half, mirrored.", 0,
           (_length(0),)),
    Effect("vignette-pulse", "Vignette pulse", "Dark edges that breathe in and out.", 2.0,
           (Param("amount", "Strength (%)", 80, 10, 100, 5), Param("every", "Every (seconds)", 0.6, 0.2, 2, 0.05), _length(2.0))),
]}


# Not in the Effects list: put on every other piece by the clip's "Jump-cut zoom" switch (see jump_effects).
JUMP_ZOOM = Effect("jump-zoom", "Jump-cut zoom", "A slight zoom on every other piece, so cuts feel deliberate.", 0,
                   (Param("amount", "Zoom (%)", 8, 2, 20, 1), _length(0)))
ALL = {**EFFECTS, JUMP_ZOOM.id: JUMP_ZOOM}


def jump_effects(on: bool, index: int, effects: list[EffectRef]) -> list[EffectRef]:
    """A piece's effects with the jump-cut zoom first when it's on: pieces 2, 4, 6... are 8% bigger, so the
    picture changes size at every cut (100%, 108%, 100%...). The other effects work on the zoomed picture."""
    if not on or index % 2 == 0:
        return effects
    return [EffectRef(id=JUMP_ZOOM.id), *effects]


def param(e: EffectRef, key: str):
    spec = next(p for p in ALL[e.id].params if p.key == key)
    v = e.params.get(key, spec.default)
    if spec.choices:
        return v if v in spec.choices else spec.default
    try:
        return min(spec.max, max(spec.min, float(v)))
    except (TypeError, ValueError):
        return float(spec.default)


def window(e: EffectRef, piece: float) -> tuple[float, float]:
    """Start and end, in seconds from the start of the piece."""
    length = float(param(e, "length"))
    end = piece if length <= 0 else min(piece, e.start + length)
    return e.start, max(e.start, end)


def active(e: EffectRef, piece: float, t: float) -> bool:
    s, end = window(e, piece)
    return s - EPS <= t < end - EPS


def progress(e: EffectRef, piece: float, t: float) -> float:
    s, end = window(e, piece)
    return min(1.0, max(0.0, (t - s) / max(end - s, 1e-9)))


def _scale(v: float, width: int) -> float:
    return v * width / 1080.0


# --- what each effect does at a moment ------------------------------------------------------------------


def shake_size(e: EffectRef, w: int, h: int) -> tuple[int, int]:
    a = _scale(param(e, "amount"), w)
    sw = w + 2 * math.ceil(a) + 2
    return sw, 2 * round(h * sw / w / 2)


def shake_offset(e: EffectRef, w: int, h: int, t: float) -> tuple[int, int]:
    a = _scale(param(e, "amount"), w)
    sw, sh = shake_size(e, w, h)
    dx = a * (0.6 * math.sin(2 * math.pi * 7.3 * t) + 0.4 * math.sin(2 * math.pi * 3.1 * t + 1.3))
    dy = a * (0.6 * math.sin(2 * math.pi * 6.1 * t + 0.7) + 0.4 * math.sin(2 * math.pi * 2.3 * t + 2.1))
    return math.trunc((w - sw) / 2 + dx), math.trunc((h - sh) / 2 + dy)


ZOOMS = ("zoom-pulse", "slow-zoom", "punch-in", "jump-zoom")  # a bigger copy laid over the frame, centred


def zoom(e: EffectRef, piece: float, t: float) -> float:
    s, _ = window(e, piece)
    a = param(e, "amount") / 100
    if e.id == "zoom-pulse":
        x = (t - s + EPS) / param(e, "every")
        return 1 + a * (1 - (x - math.floor(x))) ** 3
    if e.id == "jump-zoom":
        return 1 + a
    u = progress(e, piece, t)
    if e.id == "punch-in":
        return 1 + a * min(_smooth(u / PUNCH_EDGE), _smooth((1 - u) / PUNCH_EDGE))
    return 1 + a * (u if param(e, "direction") == "in" else 1 - u)


PUNCH_EDGE = 0.3  # a punch-in zooms in over the first 30% of its length and out over the last 30%


def _smooth(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def zoom_size(z: float, w: int, h: int) -> tuple[int, int]:
    return 2 * math.trunc(w * z / 2), 2 * math.trunc(h * z / 2)


def blur_sigma(e: EffectRef, piece: float, w: int, t: float) -> float:
    u = progress(e, piece, t)
    s = _scale(param(e, "amount"), w)
    return round(s * ((1 - u) ** 2 if e.id == "blur-in" else u ** 2), 3)


def shift(e: EffectRef, w: int) -> int:
    return max(1, round(_scale(param(e, "amount"), w)))


def flash_alpha(e: EffectRef, piece: float, t: float) -> float:
    return round(param(e, "amount") / 100 * (1 - progress(e, piece, t)), 4)


def vignette_angle(e: EffectRef, piece: float, t: float) -> float:
    s, _ = window(e, piece)
    return param(e, "amount") / 100 * (0.55 + 0.45 * (0.5 - 0.5 * math.cos(2 * math.pi * (t - s) / param(e, "every"))))


def frame_values(e: EffectRef, piece: float, w: int, h: int, t: float) -> Optional[dict]:
    """What the effect does at time t (None when it isn't on): the numbers the preview draws with."""
    if not e.enabled or e.id not in ALL or not active(e, piece, t):
        return None
    if e.id == "shake":
        sw, sh = shake_size(e, w, h)
        x, y = shake_offset(e, w, h, t)
        return {"rect": [x, y, sw, sh]}
    if e.id in ZOOMS:
        sw, sh = zoom_size(zoom(e, piece, t), w, h)
        return {"rect": [(w - sw) // 2, (h - sh) // 2, sw, sh]}
    if e.id in ("blur-in", "blur-out"):
        return {"sigma": blur_sigma(e, piece, w, t)}
    if e.id == "rgb-split":
        return {"shift": shift(e, w)}
    if e.id == "flash":
        return {"flash": flash_alpha(e, piece, t)}
    if e.id == "bw-pop":
        return {"mono": True}
    if e.id == "mirror":
        return {"mirror": True}
    return {"vignette": round(vignette_angle(e, piece, t), 6)}


# --- export --------------------------------------------------------------------------------------------


def _expr(v: float) -> str:
    return f"{v:.9g}"


def _gate(e: EffectRef, piece: float) -> str:
    s, end = window(e, piece)
    return f"enable='gte(t,{_expr(s - EPS)})*lt(t,{_expr(end - EPS)})'"


def _cmds(e: EffectRef, piece: float, fps: float, target: str, values) -> str:
    """sendcmd lines that set `target` once a frame inside the effect's window, and back to rest after it."""
    s, end = window(e, piece)
    first = math.ceil((s - EPS) * fps)
    last = math.ceil((end - EPS) * fps)  # the first frame after the window
    lines = []
    for n in range(first, last + 1):
        t = n / fps
        a, b = max(0.0, t - 0.5 / fps), t + 0.5 / fps
        lines.append(f"{a:.6f}-{b:.6f} [enter] {target} {values(t, n == last)};")
    return "\n".join(lines) + "\n"


def export_chain(effects: list[EffectRef], piece: float, w: int, h: int, fps: float, tag: str,
                 inp: str, out: str, files: dict) -> list[str]:
    """Filter chains taking `inp` (planar RGB, time from 0 at the piece's start) to `out`, effects in order."""
    chains: list[str] = []
    cur = inp
    for k, e in enumerate(x for x in effects if x.enabled and x.id in ALL):
        nxt = f"[fx{tag}_{k}]"
        name = f"{tag}_{k}"
        if e.id == "shake":
            sw, sh = shake_size(e, w, h)
            a = _expr(_scale(param(e, "amount"), w))
            x = (f"{_expr((w - sw) / 2)}+{a}*(0.6*sin(2*PI*7.3*t)+0.4*sin(2*PI*3.1*t+1.3))")
            y = (f"{_expr((h - sh) / 2)}+{a}*(0.6*sin(2*PI*6.1*t+0.7)+0.4*sin(2*PI*2.3*t+2.1))")
            chains.append(f"{cur}split[fb{name}][fs{name}];[fs{name}]scale={sw}:{sh}:flags=bilinear[fz{name}];"
                          f"[fb{name}][fz{name}]overlay=x='{x}':y='{y}':eval=frame:format=gbrp:{_gate(e, piece)}{nxt}")
        elif e.id in ZOOMS:
            s, end = window(e, piece)
            a = _expr(param(e, "amount") / 100)
            if e.id == "jump-zoom":
                z = _expr(1 + param(e, "amount") / 100)
            elif e.id == "zoom-pulse":
                every = _expr(param(e, "every"))
                z = f"(1+{a}*pow(1-((t-{_expr(s)}+{EPS})/{every}-floor((t-{_expr(s)}+{EPS})/{every})),3))"
            elif e.id == "punch-in":
                u = f"clip((t-{_expr(s)})/{_expr(max(end - s, 1e-9))},0,1)"
                up, down = f"clip({u}/{PUNCH_EDGE},0,1)", f"clip((1-{u})/{PUNCH_EDGE},0,1)"
                z = f"(1+{a}*min({up}*{up}*(3-2*{up}),{down}*{down}*(3-2*{down})))"
            else:
                u = f"clip((t-{_expr(s)})/{_expr(max(end - s, 1e-9))},0,1)"
                z = f"(1+{a}*{u if param(e, 'direction') == 'in' else '(1-' + u + ')'})"
            chains.append(f"{cur}split[fb{name}][fs{name}];"
                          f"[fs{name}]scale=w='2*trunc({w}*{z}/2)':h='2*trunc({h}*{z}/2)':eval=frame:flags=bilinear[fz{name}];"
                          f"[fb{name}][fz{name}]overlay=x='(W-w)/2':y='(H-h)/2':eval=frame:format=gbrp:{_gate(e, piece)}{nxt}")
        elif e.id in ("blur-in", "blur-out"):
            cmd = f"blur{name}.cmd"
            files[cmd] = _cmds(e, piece, fps, f"gblur@b{name} sigma",
                               lambda t, after: "0" if after else _expr(blur_sigma(e, piece, w, t)))
            start_sigma = blur_sigma(e, piece, w, 0.0) if active(e, piece, 0.0) else 0
            chains.append(f"{cur}sendcmd=f={cmd},gblur@b{name}=sigma={_expr(start_sigma)}:steps=3{nxt}")
        elif e.id == "rgb-split":
            d = shift(e, w)
            chains.append(f"{cur}rgbashift=rh={-d}:bh={d}:edge=smear:{_gate(e, piece)}{nxt}")
        elif e.id == "flash":
            cmd = f"flash{name}.cmd"
            files[cmd] = _flash_cmds(e, piece, fps, name)
            start = flash_alpha(e, piece, 0.0) if active(e, piece, 0.0) else 0
            chains.append(f"{cur}sendcmd=f={cmd},colorlevels@f{name}=romin={_expr(start)}:gomin={_expr(start)}:bomin={_expr(start)}{nxt}")
        elif e.id == "bw-pop":
            m = "rr=0.2126:rg=0.7152:rb=0.0722:gr=0.2126:gg=0.7152:gb=0.0722:br=0.2126:bg=0.7152:bb=0.0722"
            chains.append(f"{cur}colorchannelmixer={m}:{_gate(e, piece)}{nxt}")
        elif e.id == "mirror":
            chains.append(f"{cur}split[fb{name}][fs{name}];[fs{name}]crop={w // 2}:{h}:0:0,hflip[fz{name}];"
                          f"[fb{name}][fz{name}]overlay=x={w - w // 2}:y=0:format=gbrp:{_gate(e, piece)}{nxt}")
        else:  # vignette-pulse
            s, _ = window(e, piece)
            a = _expr(param(e, "amount") / 100)
            angle = f"{a}*(0.55+0.45*(0.5-0.5*cos(2*PI*(t-{_expr(s)})/{_expr(param(e, 'every'))})))"
            chains.append(f"{cur}format=rgb24,vignette=angle='{angle}':eval=frame:dither=0:{_gate(e, piece)},format=gbrp{nxt}")
        cur = nxt
    chains.append(f"{cur}null{out}")
    return chains


def _flash_cmds(e: EffectRef, piece: float, fps: float, name: str) -> str:
    s, end = window(e, piece)
    first = math.ceil((s - EPS) * fps)
    last = math.ceil((end - EPS) * fps)
    lines = []
    for n in range(first, last + 1):
        t = n / fps
        v = "0" if n == last else _expr(flash_alpha(e, piece, t))
        a, b = max(0.0, t - 0.5 / fps), t + 0.5 / fps
        lines.append(f"{a:.6f}-{b:.6f} [enter] colorlevels@f{name} romin {v}, colorlevels@f{name} gomin {v}, "
                     f"colorlevels@f{name} bomin {v};")
    return "\n".join(lines) + "\n"
