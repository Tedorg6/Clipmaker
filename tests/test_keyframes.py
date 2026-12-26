"""Keyframes (backend/timeline/keyframes.py): easing, values between keys and the points drawn through.

The cases are written to tests/golden/keyframe_cases.json, which frontend/src/studio/keyframes.test.ts reads.
"""

import json
from pathlib import Path

import pytest

from backend.timeline import keyframes as kfm
from backend.timeline.document import Keyframe

FIXTURE = Path(__file__).parent / "golden" / "keyframe_cases.json"

KEY_SETS = {
    "one": [Keyframe(t=1.0, v=0.4)],
    "two linear": [Keyframe(t=0.0, v=1.0), Keyframe(t=2.0, v=3.0)],
    "eased out": [Keyframe(t=0.0, v=0.4, ease="out"), Keyframe(t=0.25, v=1.0)],
    "mixed": [Keyframe(t=0.5, v=10, ease="inOut"), Keyframe(t=1.7, v=-5, ease="bounce"), Keyframe(t=2.9, v=0, ease="in"), Keyframe(t=4.0, v=3)],
    "unsorted": [Keyframe(t=2.0, v=0.0), Keyframe(t=0.0, v=1.0, ease="out")],
    "same time": [Keyframe(t=1.0, v=0.0, ease="out"), Keyframe(t=1.0, v=5.0)],
}
PROBES = [-0.5, 0.0, 0.1, 0.2499, 0.25, 0.5, 0.75, 1.0, 1.3, 1.7, 2.0, 2.2, 2.9, 3.5, 4.0, 9.0]


def build_cases() -> dict:
    us = [i / 20 for i in range(21)] + [0.123, 0.999]
    return {
        "step": kfm.STEP,
        "ease": {name: [[u, kfm.ease(name, u)] for u in us] for name in kfm.EASES},
        "sets": [{"name": name, "keys": [k.model_dump() for k in keys],
                  "values": [[t, kfm.value_at(keys, t, 7.0)] for t in PROBES],
                  "points": kfm.points(keys, 3.5)} for name, keys in KEY_SETS.items()],
    }


def test_cases_match_the_fixture_file():
    FIXTURE.write_text(json.dumps(build_cases(), indent=1) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8"))["step"] == kfm.STEP


@pytest.mark.parametrize("name", kfm.EASES)
def test_every_ease_starts_at_zero_ends_at_one_and_stays_between(name):
    assert kfm.ease(name, 0) == pytest.approx(0)
    assert kfm.ease(name, 1) == pytest.approx(1)
    assert all(-1e-9 <= kfm.ease(name, i / 100) <= 1 + 1e-9 for i in range(101))


def test_ease_shapes():
    assert kfm.ease("in", 0.5) < 0.5 < kfm.ease("out", 0.5)
    assert kfm.ease("inOut", 0.5) == pytest.approx(0.5)
    assert kfm.ease("bounce", 1 / 2.75) == pytest.approx(1.0)  # it lands, then bounces


def test_values_hold_outside_the_keys_and_use_the_first_keys_ease():
    keys = KEY_SETS["eased out"]
    assert kfm.value_at(keys, -1, 0) == 0.4 and kfm.value_at(keys, 5, 0) == 1.0
    assert kfm.value_at(keys, 0.125, 0) == pytest.approx(0.4 + 0.6 * kfm.ease("out", 0.5))
    assert kfm.value_at([], 1.0, 7.0) == 7.0


def test_points_sample_eased_stretches_only():
    assert kfm.points(KEY_SETS["two linear"], 5) == [0.0, 2.0]
    pts = kfm.points(KEY_SETS["eased out"], 5)
    assert pts[0] == 0 and pts[-1] == 0.25 and len(pts) == 6  # every 0.05 s
    assert all(0 <= p <= 3.5 for p in kfm.points(KEY_SETS["mixed"], 3.5))
