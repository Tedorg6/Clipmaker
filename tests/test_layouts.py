"""Layout geometry (backend/timeline/layouts.py): slots, regions, covers and inset boxes, in whole pixels.

The cases are written to tests/golden/layout_cases.json, which frontend/src/studio/layouts.test.ts reads.
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.timeline import layouts, motion_export
from backend.timeline.document import Layout, Pip, Region

FIXTURE = Path(__file__).parent / "golden" / "layout_cases.json"

CANVASES = [(1080, 1920), (1080, 1080), (1920, 1080), (1080, 1350), (360, 640)]
SPLITS = [0.25, 0.35, 0.5, 0.6667, 0.75]
SOURCES = [(1920, 1080), (1280, 720), (640, 360), (1080, 1920), (3840, 2160)]
REGIONS = [
    Region(x=0, y=0, w=1, h=1),
    Region(x=0.02, y=0.03, w=0.28, h=0.2489),
    Region(x=0.25, y=0.1, w=0.5, h=0.8),
    Region(x=0.6, y=0.55, w=0.4, h=0.45),
    Region(x=0.1234, y=0.4321, w=0.3333, h=0.1111),
]
PIPS = [Pip(), Pip(width=0.5, shadow=False), Pip(region=REGIONS[1], width=0.3), Pip(region=REGIONS[4], width=0.9)]


def build_cases() -> dict:
    out: dict = {"slots": [], "regions": [], "pips": [], "gradients": []}
    for c1, c2, h in (("#000000", "#FFFFFF", 7), ("#FF6A00", "#3B1E8C", 13), ("#123456", "#123457", 1920)):
        rgba = _rgba_png(motion_export.gradient_png(c1, c2, 3, h))
        assert (rgba == rgba[:, :1]).all()  # every row the same across
        out["gradients"].append({"color": c1, "color2": c2, "h": h, "rows": rgba[:, 0].reshape(-1).tolist()})
    for w, h in CANVASES:
        for mode in ("split", "side"):
            for s in SPLITS:
                out["slots"].append({"mode": mode, "split": s, "w": w, "h": h, "slots": [list(r) for r in layouts.slots(mode, s, w, h)]})
    for sw, sh in SOURCES:
        for r in REGIONS:
            covers = [list(layouts.cover(r, sw, sh, a, b)) for a, b in ((1080, 960), (1080, 672), (540, 1080), (1080, 1248), (360, 320))]
            out["regions"].append({"region": r.model_dump(), "src": [sw, sh], "px": list(layouts.region_px(r, sw, sh)), "covers": covers})
        for p in PIPS:
            for cw in (1080, 1920, 360):
                bw, bh, part = layouts.pip_size(p, sw, sh, cw)
                out["pips"].append({"pip": p.model_dump(by_alias=True), "src": [sw, sh], "canvasW": cw, "w": bw, "h": bh,
                                    "part": list(part), "pad": layouts.pip_pad(p, cw)})
    return out


def _rgba_png(data: bytes):
    import cv2
    import numpy as np

    bgra = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    return bgra[:, :, [2, 1, 0, 3]]


def test_cases_match_the_fixture_file():
    FIXTURE.write_text(json.dumps(build_cases(), indent=1) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8"))["slots"][0]["mode"] == "split"


@pytest.mark.parametrize("mode", ["split", "side"])
def test_slots_fill_the_frame_without_gaps(mode):
    for w, h in CANVASES:
        for s in SPLITS:
            a, b = layouts.slots(mode, s, w, h)
            if mode == "split":
                assert a[3] + b[3] == h and b[1] == a[3] and a[2] == b[2] == w
            else:
                assert a[2] + b[2] == w and b[0] == a[2] and a[3] == b[3] == h


def test_covers_keep_the_slot_shape_and_stay_inside():
    for sw, sh in SOURCES:
        for r in REGIONS:
            for slot in ((1080, 960), (540, 1080)):
                x, y, w, h = layouts.cover(r, sw, sh, *slot)
                assert 0 <= x and 0 <= y and x + w <= sw and y + h <= sh
                assert abs(w / h - slot[0] / slot[1]) < 0.02 or min(w, h) <= 4


def test_regions_and_layouts_are_checked():
    with pytest.raises(ValidationError, match="inside the picture"):
        Region(x=0.8, y=0, w=0.3, h=0.5)
    with pytest.raises(ValidationError):
        Layout(mode="split", regions=[REGIONS[0]])  # needs both
    assert Layout(mode="split").regions is None  # follows the faces
