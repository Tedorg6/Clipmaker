"""Export filters for M10: hand-placed layouts, backgrounds, freeze, reverse, moving pieces and inset videos.

Kept apart from compiler.py, which calls these while it builds the graph. The geometry comes from
layouts.py and inset.py, which the preview shares (tests/golden/layout_cases.json, inset_cases.json), and
the motion from overlays.motion, the same keys the preview follows.
"""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

from backend.models import CropKey, CropPlan, CropSegment
from backend.timeline import inset, layouts
from backend.timeline import overlay_export as ox
from backend.timeline import overlays as ov
from backend.timeline.document import Layout, TimelineDoc, VideoItem

REVERSE_CHUNK = 2.0  # seconds of a reversed piece held in memory at once (1 s above 30 frames a second)


# --- layouts placed by hand -----------------------------------------------------------------------------


def placed_by_hand(layout: Layout) -> bool:
    return layout.mode == "side" or (layout.mode == "split" and bool(layout.regions))


def placed(layout: Layout, src_w: int, src_h: int, out_w: int, out_h: int, tag: str, inp: str, out: str) -> list[str]:
    """Two boxes of the picture, each filling its slot: stacked (split) or side by side."""
    slots = layouts.slots(layout.mode, layout.split, out_w, out_h)
    parts = []
    for side, region, (_, _, sw, sh) in zip("ab", layout.regions or [], slots):
        x, y, w, h = layouts.cover(region, src_w, src_h, sw, sh)
        parts.append(f"[p{side}{tag}]crop={w}:{h}:{x}:{y},scale={sw}:{sh}:flags=lanczos,setsar=1[q{side}{tag}]")
    stack = "vstack" if layout.mode == "split" else "hstack"
    return [f"{inp}split=2[pa{tag}][pb{tag}]", *parts, f"[qa{tag}][qb{tag}]{stack}=inputs=2,setsar=1{out}"]


# --- backgrounds ---------------------------------------------------------------------------------------


def gradient_png(color: str, color2: str, w: int, h: int) -> bytes:
    """Top to bottom, each row the mix at its middle (the preview's shader does the same sum)."""
    a = np.array(inset.hex_rgb(color), np.float64)
    b = np.array(inset.hex_rgb(color2), np.float64)
    f = (np.arange(h, dtype=np.float64) + 0.5) / h
    rows = np.floor(a[None, :] + (b - a)[None, :] * f[:, None] + 0.5).clip(0, 255).astype(np.uint8)
    img = np.repeat(rows[:, None, :], w, axis=1)
    return inset.png(np.concatenate([img, np.full((h, w, 1), 255, np.uint8)], axis=2))


def picture_background(kind: str, doc: TimelineDoc, files: dict, image_path, add_picture: Callable, length: float,
                       tag: str) -> tuple[list[str], str]:
    """A gradient or the user's own picture, filling the canvas (cut to its shape, kept in the middle)."""
    W, H = doc.canvas.width, doc.canvas.height
    bg = doc.canvas.background
    if kind == "gradient":
        name = f"background_{bg.color[1:]}_{bg.color2[1:]}.png"
        files[name] = gradient_png(bg.color, bg.color2, W, H)
        n = add_picture(name, length)
        return [f"[{n}:v:0]format=yuv420p[bgp{tag}]"], f"[bgp{tag}]"
    n = add_picture(str(image_path), length)
    return [f"[{n}:v:0]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1,"
            f"format=yuv420p[bgp{tag}]"], f"[bgp{tag}]"


# --- freeze and reverse ------------------------------------------------------------------------------


def first_segment(plan: CropPlan) -> CropPlan:
    """A held frame is framed the way its first moment is."""
    seg = plan.segments[0] if plan.segments else CropSegment(start=0, end=1, layout="track")
    return plan.model_copy(update={"segments": [seg.model_copy(update={"start": 0.0, "end": 1.0})]})


def chunks(length: float, fps: float) -> list[tuple[float, float]]:
    """Pieces of a reversed part, each turned around on its own and joined last to first."""
    size = REVERSE_CHUNK if fps <= 30.5 else REVERSE_CHUNK / 2
    n = max(1, math.ceil(length / size - 1e-6))
    return [(round(i * length / n, 6), round((i + 1) * length / n, 6)) for i in range(n)]


def _key_at(keys: list[CropKey], t: float) -> tuple[float, float]:
    if t <= keys[0].t:
        return keys[0].x, keys[0].y
    for a, b in zip(keys, keys[1:]):
        if a.t <= t <= b.t:
            f = (t - a.t) / max(b.t - a.t, 1e-6)
            return a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f
    return keys[-1].x, keys[-1].y


def _shift(keys: list[CropKey], off: float) -> list[CropKey]:
    if not keys:
        return keys
    x, y = _key_at(keys, off)
    return [CropKey(t=0, x=round(x, 1), y=round(y, 1))] + [k.model_copy(update={"t": round(k.t - off, 3)}) for k in keys if k.t > off]


def sub_plan(plan: CropPlan, c0: float, c1: float) -> CropPlan:
    """The framing for c0..c1 of a piece, on that part's own clock."""
    segs = []
    for s in plan.segments:
        a, b = max(s.start, c0), min(s.end, c1)
        if b - a <= 1e-6:
            continue
        off = a - s.start
        segs.append(s.model_copy(update={"start": round(a - c0, 6), "end": round(b - c0, 6),
                                         "keys": _shift(s.keys, off), "keys_b": _shift(s.keys_b, off)}))
    return plan.model_copy(update={"segments": segs or [CropSegment(start=0, end=c1 - c0, layout="track")]})


# --- moving pieces of the main track ---------------------------------------------------------------------


def moves(item: VideoItem, mo: ov.Motion, W: int, H: int) -> bool:
    """Whether the piece is moved, grown, turned or see-through anywhere (a flip alone needs no background)."""
    tr = item.transform
    if abs(tr.scale - 1) > 1e-9 or abs(tr.x - 0.5) > 1e-9 or abs(tr.y - 0.5) > 1e-9:
        return True
    return any(abs(k.dx) > 1e-6 or abs(k.dy) > 1e-6 or abs(k.s - 1) > 1e-9 or abs(k.rot) > 1e-9 or k.alpha < 1 - 1e-9
               for k in mo.keys)


def piece_motion(item: VideoItem, doc: TimelineDoc, tag: str, inp: str, out: str, files: dict, fps: float,
                 background: Callable[[str, str], list[str]]) -> list[str]:
    """A main-track piece moved, grown, turned, faded or flipped by its position and keyframes, over the
    canvas background. `inp` is the finished piece (canvas size, its own clock from 0)."""
    W, H = doc.canvas.width, doc.canvas.height
    mo = ov.motion(item, W, H, H)
    flips = ox.flips(item.transform)
    if not moves(item, mo, W, H):
        return [f"{inp}{','.join(flips)}{out}"] if flips else []
    S = item.transform.scale
    size = [f"scale={layouts.even(W * S)}:{layouts.even(H * S)}:flags=lanczos"] if abs(S - 1) > 1e-9 else []
    # On timeline time while it moves, so the keys' times can be used as they are.
    steps = ["format=rgba", *flips, *size, *ox.opacity(mo, item, f"m{tag}", files, fps), *ox.turn_and_scale(mo)]
    chains = [f"{inp}setpts=PTS-STARTPTS+{item.start:.6f}/TB,split=2[mva{tag}][mvb{tag}]",
              *background(f"[mva{tag}]", f"m{tag}"),
              f"[mvb{tag}]{','.join(steps)}[mvf{tag}]"]
    centre = (item.transform.x * W, item.transform.y * H)
    chains.append(ox.place(mo, centre, f"[bgm{tag}]", f"[mvf{tag}]", f"mvo{tag}", always=True))
    chains.append(f"[mvo{tag}]setpts=PTS-STARTPTS,format=yuv420p,setsar=1{out}")
    return chains


# --- inset videos (picture in picture) ------------------------------------------------------------------


def inset_chains(item: VideoItem, media_w: int, media_h: int, k_in: int, pre: list[str], doc: TimelineDoc, fps: float,
                 files: dict, add_picture: Callable, base: str, out: str, tag: str) -> list[str]:
    """One inset video: its part of the picture, sized, with rounded corners, border and shadow, moved by its
    position and keyframes, over `base` while it plays."""
    W, H = doc.canvas.width, doc.canvas.height
    pip = item.pip
    if pip is None:
        from backend.timeline.document import Pip

        pip = Pip()
    length = item.duration
    bw, bh, (px, py, pw, ph) = layouts.pip_size(pip, media_w, media_h, W)
    pad = layouts.pip_pad(pip, W)
    pics = inset.pictures(bw, bh, pip.radius, pip.border_width, pip.border_color, pip.shadow, W, pad)
    speed = f"setpts=(PTS-STARTPTS)/{item.speed:.6g}" if abs(item.speed - 1) > 1e-6 else "setpts=PTS-STARTPTS"
    video = [*pre, f"crop={pw}:{ph}:{px}:{py}", speed, f"fps={fps:.6g}", f"scale={bw}:{bh}:flags=lanczos,setsar=1",
             *ox.flips(item.transform), "format=rgba", "tpad=stop_mode=clone:stop=-1", f"trim=end={length:.6f}",
             "setpts=PTS-STARTPTS"]
    chains = [f"[{k_in}:v:0]{','.join(video)}[iv{tag}]"]
    files[f"inset{tag}_mask.png"] = inset.png(pics.mask)
    m = add_picture(f"inset{tag}_mask.png", length + 0.5)
    chains += [f"[{m}:v:0]format=gray[im{tag}]", f"[iv{tag}][im{tag}]alphamerge[ia{tag}]"]
    cur = f"[ia{tag}]"
    if pics.over is not None:
        files[f"inset{tag}_border.png"] = inset.png(pics.over)
        o = add_picture(f"inset{tag}_border.png", length + 0.5)
        chains.append(f"{cur}[{o}:v:0]overlay=0:0:format=rgb:shortest=1[ib{tag}]")
        cur = f"[ib{tag}]"
    if pics.under is not None:
        files[f"inset{tag}_shadow.png"] = inset.png(pics.under)
        u = add_picture(f"inset{tag}_shadow.png", length + 0.5)
        chains.append(f"[{u}:v:0]format=rgba[iu{tag}]")
        chains.append(f"[iu{tag}]{cur}overlay={pics.pad}:{pics.pad}:format=rgb:shortest=1[ic{tag}]")
        cur = f"[ic{tag}]"
    mo = ov.motion(item, W, H, bh * item.transform.scale)
    S = item.transform.scale
    cw, ch = bw + 2 * pics.pad, bh + 2 * pics.pad
    size = [f"scale={max(2, round(cw * S))}:{max(2, round(ch * S))}:flags=lanczos"] if abs(S - 1) > 1e-9 else []
    steps = [f"setpts=PTS-STARTPTS+{mo.start:.2f}/TB", "format=rgba", *size, *ox.opacity(mo, item, f"i{tag}", files, fps),
             *ox.turn_and_scale(mo)]
    chains.append(f"{cur}{','.join(steps)}[ip{tag}]")
    chains.append(ox.place(mo, (item.transform.x * W, item.transform.y * H), base, f"[ip{tag}]", out))
    return chains


def inset_audio(item: VideoItem, k_in: int, n: int, speed_chain: list[str], total: float) -> tuple[str, str]:
    """The inset's own sound, placed at its start time. Returns the chain and its label."""
    length = min(item.duration, max(0.0, total - item.start))
    parts = ["asetpts=PTS-STARTPTS", "aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo", *speed_chain,
             f"apad=whole_dur={length:.6f}", f"atrim=end={length:.6f}"]
    if abs(item.volume_db) > 1e-6:
        parts.append(f"volume={item.volume_db:.2f}dB")
    if item.fade_in > 0:
        parts.append(f"afade=t=in:d={min(item.fade_in, length):.3f}")
    if item.fade_out > 0:
        d = min(item.fade_out, length)
        parts.append(f"afade=t=out:st={length - d:.3f}:d={d:.3f}")
    if item.start > 0:
        parts.append(f"adelay={int(round(item.start * 1000))}:all=1")
    # Silence to the end of the edit: amix drops the end of the mix when its inputs end at different times.
    parts.append(f"apad=whole_dur={total:.6f}")
    return f"[{k_in}:a:0]{','.join(parts)}[xi{n}]", f"[xi{n}]"
