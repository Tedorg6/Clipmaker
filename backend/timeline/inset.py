"""The pictures around a picture-in-picture inset: its rounded corners, border and shadow.

Worked out pixel by pixel with plain formulas, so the preview (frontend/src/studio/inset.ts) makes the same
pictures; tests/golden/inset_cases.json holds sample pixels both sides are checked against. The inset is
put together as: shadow ("under", the box plus `pad` on every side), then the video with the corner mask,
then the border ("over", the size of the box) on top.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from backend.timeline.layouts import SHADOW_BLUR, SHADOW_OPACITY, SHADOW_Y


def erf(x: np.ndarray) -> np.ndarray:
    """The error function to about 1e-7 (Abramowitz and Stegun 7.1.26), the same steps as the preview's."""
    s = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-a * a)
    return s * y


def round_rect_distance(px: np.ndarray, py: np.ndarray, cx: float, cy: float, hw: float, hh: float, r: float) -> np.ndarray:
    """Signed distance from points to a rounded rectangle (negative inside)."""
    r = max(0.0, min(r, hw, hh))
    qx = np.abs(px - cx) - (hw - r)
    qy = np.abs(py - cy) - (hh - r)
    outside = np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))
    inside = np.minimum(np.maximum(qx, qy), 0.0)
    return outside + inside - r


def coverage(d: np.ndarray) -> np.ndarray:
    """How much of each pixel is inside, from its centre's distance: a one-pixel soft edge."""
    return np.clip(0.5 - d, 0.0, 1.0)


def to8(a: np.ndarray) -> np.ndarray:
    return np.floor(np.clip(a, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def _grid(w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    return xs + 0.5, ys + 0.5


@dataclass
class InsetPictures:
    mask: np.ndarray  # box size, 0-255: how much of the video shows
    over: Optional[np.ndarray]  # box size, RGBA: the border (None: no border)
    under: Optional[np.ndarray]  # box plus pad on every side, RGBA: the shadow (None: no shadow)
    pad: int


def hex_rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def pictures(bw: int, bh: int, radius: float, border_width: float, border_color: str, shadow: bool, canvas_w: int,
             pad: int) -> InsetPictures:
    """The pictures for a box bw x bh (canvas pixels, at the item's scale 1)."""
    xs, ys = _grid(bw, bh)
    d = round_rect_distance(xs, ys, bw / 2, bh / 2, bw / 2, bh / 2, radius)
    mask = to8(coverage(d))
    over = None
    if border_width > 0:
        b = min(border_width, bw / 2, bh / 2)
        inner = round_rect_distance(xs, ys, bw / 2, bh / 2, bw / 2 - b, bh / 2 - b, max(0.0, radius - b))
        ring = np.clip(coverage(d) - coverage(inner), 0.0, 1.0)
        over = np.zeros((bh, bw, 4), np.uint8)
        over[..., :3] = hex_rgb(border_color)
        over[..., 3] = to8(ring)
    under = None
    if shadow:
        k = canvas_w / 1080
        sigma = SHADOW_BLUR * k
        W, H = bw + 2 * pad, bh + 2 * pad
        xs2, ys2 = _grid(W, H)
        d2 = round_rect_distance(xs2, ys2, W / 2, H / 2 + SHADOW_Y * k, bw / 2, bh / 2, radius)
        a = SHADOW_OPACITY * 0.5 * (1.0 - erf(d2 / (sigma * np.sqrt(2.0))))
        under = np.zeros((H, W, 4), np.uint8)
        under[..., 3] = to8(a)
    return InsetPictures(mask, over, under, pad if shadow else 0)


def png(pixels: np.ndarray) -> bytes:
    """PNG bytes (grey, or RGBA given as RGB order)."""
    import cv2

    img = pixels if pixels.ndim == 2 else cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGRA)
    ok, data = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("couldn't make the inset picture")
    return data.tobytes()
