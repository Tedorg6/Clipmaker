"""Stage 6: framing. Decide which part of the wide picture goes into the tall clip.

This version supports centre, fit (whole picture over a blurred copy) and manual framing. Following
faces comes with milestone 5 and uses the same CropPlan shape.
"""

from __future__ import annotations

from typing import Optional

from backend.models import CropKey, CropPlan, CropSegment, MediaInfo
from backend.services import proc


def crop_size(src_w: int, src_h: int, out_w: int, out_h: int) -> tuple[int, int]:
    """The biggest window of the source with the output's shape (even numbers, for the encoder)."""
    target = out_w / out_h
    if src_w / src_h > target:
        ch = src_h - src_h % 2
        cw = min(src_w, int(round(ch * target / 2)) * 2)
    else:
        cw = src_w - src_w % 2
        ch = min(src_h, int(round(cw / target / 2)) * 2)
    return max(2, cw), max(2, ch)


def clamp_center(x: float, y: float, cw: int, ch: int, src_w: int, src_h: int) -> tuple[float, float]:
    return (min(max(x, cw / 2), src_w - cw / 2), min(max(y, ch / 2), src_h - ch / 2))


def plan_crop(src, media: MediaInfo, start: float, end: float, out_w: int, out_h: int,
              mode: str = "auto", manual: Optional[dict] = None, cancel: proc.CancelToken = proc.NEVER) -> CropPlan:
    w, h = media.width, media.height
    cw, ch = crop_size(w, h, out_w, out_h)
    duration = max(0.1, end - start)
    plan = CropPlan(src_w=w, src_h=h, crop_w=cw, crop_h=ch)
    if mode == "fit":
        plan.segments = [CropSegment(start=0, end=duration, layout="fit")]
        return plan
    if mode == "manual" and manual:
        x = float(manual.get("x", 0.5)) * w
        y = float(manual.get("y", 0.5)) * h
    else:
        x, y = w / 2, h / 2
    x, y = clamp_center(x, y, cw, ch, w, h)
    plan.segments = [CropSegment(start=0, end=duration, layout="track", keys=[CropKey(t=0, x=round(x, 1), y=round(y, 1))])]
    return plan
