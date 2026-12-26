"""Where each part of the source goes in a split, side-by-side or picture-in-picture layout.

All in whole pixels, so the export (ffmpeg crop and scale) and the preview (frontend/src/studio/layouts.ts,
checked against tests/golden/layout_cases.json) cut exactly the same rectangles.
"""

from __future__ import annotations

Rect = tuple[int, int, int, int]  # x, y, width, height


def even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def slots(mode: str, split: float, out_w: int, out_h: int) -> tuple[Rect, Rect]:
    """The two places in the frame: top and bottom (split) or left and right (side), the first taking
    `split` of the frame."""
    if mode == "side":
        a = even(out_w * split)
        return (0, 0, a, out_h), (a, 0, out_w - a, out_h)
    a = even(out_h * split)
    return (0, 0, out_w, a), (0, a, out_w, out_h - a)


def region_px(region, src_w: int, src_h: int) -> Rect:
    """A region (fractions of the picture) in source pixels, inside the picture."""
    w = max(2, min(src_w, int(round(region.w * src_w))))
    h = max(2, min(src_h, int(round(region.h * src_h))))
    x = min(max(0, int(round(region.x * src_w))), src_w - w)
    y = min(max(0, int(round(region.y * src_h))), src_h - h)
    return x, y, w, h


def cover(region, src_w: int, src_h: int, slot_w: int, slot_h: int) -> Rect:
    """The part of a region that fills a slot of another shape: the region cut down to the slot's shape,
    keeping its middle (the editor keeps its boxes in the slot's shape, so normally nothing is cut)."""
    x, y, w, h = region_px(region, src_w, src_h)
    want = slot_w / slot_h
    if w / h > want:
        cw, ch = max(2, min(w, int(round(h * want)))), h
    else:
        cw, ch = w, max(2, min(h, int(round(w / want))))
    return x + (w - cw) // 2, y + (h - ch) // 2, cw, ch


def pip_size(pip, src_w: int, src_h: int, canvas_w: int) -> tuple[int, int, Rect]:
    """The inset's box on the canvas at scale 1 (width, height) and the part of the video in it."""
    part = region_px(pip.region, src_w, src_h) if pip.region is not None else (0, 0, src_w, src_h)
    bw = even(pip.width * canvas_w)
    bh = even(bw * part[3] / part[2])
    return bw, bh, part


def pip_pad(pip, canvas_w: int) -> int:
    """How far the shadow reaches past the box on every side (the inset picture is this much bigger)."""
    return int(round(SHADOW_BLUR * 3 * canvas_w / 1080 + SHADOW_Y * canvas_w / 1080)) if pip.shadow else 0


SHADOW_BLUR = 14.0  # pixels at 1080 wide
SHADOW_Y = 10.0  # the shadow falls this far down
SHADOW_OPACITY = 0.55

