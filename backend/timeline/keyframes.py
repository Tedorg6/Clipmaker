"""Keyframes: a value that changes across an item's time, eased from each key to the next.

A key's `ease` shapes the stretch from that key to the next one (the last key's ease is never used). Before
the first key the value is the first key's; after the last, the last key's. Times are seconds from the item's
own start.

Both renderers draw an eased stretch as straight lines between points STEP seconds apart (the export moves
things in straight lines between keys), so frontend/src/studio/keyframes.ts samples at exactly the same
points; tests/test_keyframes.py writes cases to tests/golden/keyframe_cases.json for keyframes.test.ts.
"""

from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

EASES = ("linear", "in", "out", "inOut", "bounce")
STEP = 0.05  # seconds between the points an eased stretch is drawn through
CHANNELS = ("x", "y", "scale", "rotation", "opacity")


def ease(name: str, u: float) -> float:
    """How far along (0 to 1) an eased stretch is when u of its time has passed."""
    u = min(1.0, max(0.0, u))
    if name == "in":
        return u * u * u
    if name == "out":
        return 1 - (1 - u) ** 3
    if name == "inOut":
        return 4 * u * u * u if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2
    if name == "bounce":  # lands, bounces twice and settles (overshoot-free, so values stay inside the keys)
        n, d = 7.5625, 2.75
        if u < 1 / d:
            return n * u * u
        if u < 2 / d:
            u -= 1.5 / d
            return n * u * u + 0.75
        if u < 2.5 / d:
            u -= 2.25 / d
            return n * u * u + 0.9375
        u -= 2.625 / d
        return n * u * u + 0.984375
    return u


def _sorted(keys: Iterable) -> list:
    return sorted(keys, key=lambda k: k.t)


def value_at(keys: Sequence, t: float, default: float) -> float:
    """The keyed value at t (seconds from the item's start), eased exactly; `default` with no keys."""
    ks = _sorted(keys)
    if not ks:
        return default
    if t <= ks[0].t:
        return ks[0].v
    for a, b in zip(ks, ks[1:]):
        if t < b.t:
            span = b.t - a.t
            if span <= 1e-9:
                return b.v
            return a.v + (b.v - a.v) * ease(a.ease, (t - a.t) / span)
    return ks[-1].v


def points(keys: Sequence, total: float) -> list[float]:
    """The times (0..total) the value must be drawn through: each key, and every STEP inside eased stretches."""
    ks = _sorted(keys)
    out: set[float] = set()
    for k in ks:
        if 0 <= k.t <= total:
            out.add(round(k.t, 6))
    for a, b in zip(ks, ks[1:]):
        if a.ease == "linear" or abs(b.v - a.v) < 1e-9 or b.t - a.t <= 1e-9:
            continue
        n = max(2, math.ceil((b.t - a.t) / STEP - 1e-9))
        for i in range(1, n):
            t = a.t + (b.t - a.t) * i / n
            if 0 <= t <= total:
                out.add(round(t, 6))
    return sorted(out)


def keyed(keyframes: dict, channel: str) -> Optional[list]:
    """The keys of one channel, sorted, or None when it has none."""
    ks = keyframes.get(channel) if keyframes else None
    return _sorted(ks) if ks else None
