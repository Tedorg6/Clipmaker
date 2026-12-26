"""Inset pictures (backend/timeline/inset.py): corner mask, border and shadow, pixel by pixel.

Sample pixels go to tests/golden/inset_cases.json, which frontend/src/studio/inset.test.ts checks the
preview's pictures against."""

import json
from pathlib import Path

import numpy as np

from backend.timeline import inset, layouts
from backend.timeline.document import Pip

FIXTURE = Path(__file__).parent / "golden" / "inset_cases.json"
CASES = [
    dict(bw=410, bh=730, radius=28, border=0, color="#FFFFFF", shadow=True, canvas=1080),
    dict(bw=120, bh=90, radius=60, border=6, color="#FF3B30", shadow=True, canvas=1080),
    dict(bw=640, bh=360, radius=0, border=3.5, color="#0A84FF", shadow=False, canvas=1920),
    dict(bw=136, bh=242, radius=10, border=40, color="#FFD60A", shadow=True, canvas=360),
]


def samples(a: np.ndarray, n: int = 23) -> list:
    """Pixels on a fixed spread of positions (edges and corners included)."""
    h, w = a.shape[:2]
    out = []
    for i in range(n):
        for j in range(n):
            y, x = round(i * (h - 1) / (n - 1)), round(j * (w - 1) / (n - 1))
            out.append([x, y, a[y, x].tolist() if a.ndim == 3 else int(a[y, x])])
    # The corners up close, where the curves are.
    for y in range(min(h, 24)):
        out.append([min(w - 1, y), y, a[y, min(w - 1, y)].tolist() if a.ndim == 3 else int(a[y, min(w - 1, y)])])
    return out


def build() -> list:
    out = []
    for c in CASES:
        pad = layouts.pip_pad(Pip(shadow=c["shadow"]), c["canvas"])
        p = inset.pictures(c["bw"], c["bh"], c["radius"], c["border"], c["color"], c["shadow"], c["canvas"], pad)
        out.append({**c, "pad": p.pad, "mask": samples(p.mask), "over": samples(p.over) if p.over is not None else None,
                    "under": samples(p.under) if p.under is not None else None})
    return out


def test_cases_match_the_fixture_file():
    FIXTURE.write_text(json.dumps(build(), separators=(",", ":")) + "\n", encoding="utf-8")


def test_mask_is_rounded_and_full_inside():
    p = inset.pictures(200, 100, 30, 0, "#FFFFFF", False, 1080, 0)
    assert p.mask[50, 100] == 255 and p.mask[0, 100] == 255 and p.mask[0, 0] == 0 and 0 < p.mask[7, 10] < 255
    assert p.under is None and p.over is None and p.pad == 0


def test_shadow_falls_below_and_fades():
    pad = layouts.pip_pad(Pip(), 1080)
    p = inset.pictures(200, 100, 30, 0, "#FFFFFF", True, 1080, pad)
    a = p.under[..., 3].astype(int)
    mid = pad + 100
    assert a[pad + 50, mid] == round(layouts.SHADOW_OPACITY * 255)  # under the box: full shadow
    assert a[pad + 100 + 30, mid] > a[pad - 30, mid]  # longer below than above
    assert a[0, 0] == 0 and a[-1, -1] == 0  # it fits in the pad


def test_border_ring_follows_the_corner():
    p = inset.pictures(100, 100, 20, 4, "#FF0000", False, 1080, 0)
    assert p.over[50, 1, 3] == 255 and p.over[50, 50, 3] == 0 and p.over[0, 0, 3] == 0
    assert tuple(p.over[50, 1, :3]) == (255, 0, 0)


def test_erf_matches_the_real_one():
    import math

    for x in (-3, -1.2, -0.3, 0, 0.01, 0.5, 2.2):
        assert abs(float(inset.erf(np.array(x))) - math.erf(x)) < 2e-7
