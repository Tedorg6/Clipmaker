"""Looks and adjustments (backend/timeline/grade.py).

The cases are also written to tests/golden/grade_cases.json, which the frontend's grade.test.ts reads: the
preview's copy of the formulas must give the same colours. Run this test after changing either side (it
rewrites the file; git shows whether anything moved).
"""

import json
from pathlib import Path

import numpy as np

from backend.timeline import grade

FIXTURE = Path(__file__).parent / "golden" / "grade_cases.json"
COLOURS = [[0, 0, 0], [1, 1, 1], [0.5, 0.5, 0.5], [0.9, 0.6, 0.4], [0.1, 0.3, 0.8], [0.25, 0.75, 0.2], [0.98, 0.05, 0.4]]


def test_cases_and_fixture():
    x = np.array(COLOURS, dtype=float)
    cases = []
    for look in grade.LOOKS:
        for strength in (1.0, 0.5):
            cases.append({"look": look, "strength": strength, "adjust": {},
                          "out": grade.colour(x, look, strength, {}).round(9).tolist()})
    for key in grade.COLOUR_ADJUST:
        for v in (-0.6, 0.6):
            cases.append({"look": None, "strength": 0, "adjust": {key: v}, "out": grade.colour(x, None, 0, {key: v}).round(9).tolist()})
    mixed = {"brightness": 0.2, "contrast": 0.3, "saturation": -0.2, "temperature": 0.4, "shadows": -0.3}
    cases.append({"look": "film", "strength": 0.7, "adjust": mixed, "out": grade.colour(x, "film", 0.7, mixed).round(9).tolist()})
    noise = {f"{w}x{h}@{f}": grade.grain_noise(w, h, f).ravel().round(9).tolist() for w, h, f in [(7, 5, 0), (7, 5, 3), (3, 2, 1)]}
    data = {
        "about": "Written by tests/test_grade.py; read by frontend/src/studio/grade.test.ts.",
        "colours": COLOURS, "cases": cases, "noise": noise,
        "sharpen": {str(s): grade.sharpen_weight(s) for s in (0, 0.06, 0.5, 0.94, 1)},
        "grainSize": {"1080x1920": list(grade.grain_size(1080, 1920)), "1081x607": list(grade.grain_size(1081, 607))},
    }
    FIXTURE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    assert len(cases) == 2 * len(grade.LOOKS) + 2 * len(grade.COLOUR_ADJUST) + 1


def test_nothing_changes_nothing():
    grid = grade.lut_grid(9)
    assert np.allclose(grade.colour(grid, None, 1.0, {}), grid)
    assert np.allclose(grade.colour(grid, "film", 0.0, {}), grid)
    assert not grade.changes_colour(None, 1.0, {"sharpness": 0.5})
    assert grade.changes_colour("warm", 0.3, {})
    assert grade.changes_colour(None, 0, {"tint": -0.1})


def test_curves_keep_order_and_ends():
    v = np.linspace(0, 1, 101)
    x = np.stack([v, v, v], axis=-1)
    for key in ("contrast", "brightness", "highlights", "shadows"):
        for amount in (-1.0, 1.0):
            y = grade.colour(x, None, 0, {key: amount})[:, 0]
            assert np.all(np.diff(y) >= -1e-12), f"{key} {amount} must not turn tones around"
            if key != "brightness" or amount < 1:
                assert abs(y[0]) < 1e-9 and abs(y[-1] - 1) < 1e-9


def test_mono_is_grey_and_looks_differ():
    out = grade.colour(np.array(COLOURS[3:], float), "mono", 1.0, {})
    assert np.allclose(out[:, 0], out[:, 1]) and np.allclose(out[:, 1], out[:, 2])
    samples = {k: grade.colour(np.array(COLOURS[3:], float), k, 1.0, {}) for k in grade.LOOKS}
    names = list(samples)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert np.abs(samples[a] - samples[b]).max() > 0.02, f"{a} and {b} look the same"


def test_cube_file():
    text = grade.cube("warm", 0.5, {"contrast": 0.2}, size=5)
    lines = text.strip().split("\n")
    assert lines[1] == "LUT_3D_SIZE 5" and len(lines) == 2 + 125
    first, second = (list(map(float, lines[i].split())) for i in (2, 3))
    assert second[0] > first[0] and second[1:] == first[1:]  # red changes fastest


def test_grain():
    a = grade.grain_noise(64, 32, 0)
    assert a.shape == (32, 64) and -1 <= a.min() and a.max() <= 1 and abs(a.mean()) < 0.05
    assert not np.allclose(a, grade.grain_noise(64, 32, 1))
    levels = grade.grain_levels(a, 1.0)
    assert levels.dtype == np.uint8 and levels.min() >= 96 and levels.max() <= 160
    assert (grade.grain_levels(a, 0.0) == 128).all()
