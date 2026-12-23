"""Framing decisions from made-up face positions (no real faces needed), plus the face finder on a
generated picture that has no faces."""

import numpy as np
import pytest

from backend.pipeline import framing
from backend.pipeline.framing import Face, Samples, plan_from_faces

W, H = 1920, 1080
FPS = framing.SAMPLE_FPS


def _samples(seconds: float, faces_at) -> Samples:
    """faces_at(t) -> list of (x, y, height, mouth_level) for the faces visible at time t."""
    times = [round(i / FPS, 3) for i in range(int(seconds * FPS))]
    rng = np.random.default_rng(1)
    out = []
    for t in times:
        faces = []
        for x, y, h, talk in faces_at(t):
            mouth = (np.full((12, 24), 100) + rng.integers(0, 1 + int(talk * 120), size=(12, 24))).astype(np.uint8)
            faces.append(Face(x=x, y=y, w=h * 0.8, h=h, mouth=mouth))
        out.append(faces)
    return Samples(times=times, faces=out)


def _x_at(plan, t):
    for seg in plan.segments:
        if seg.start <= t <= seg.end:
            keys = seg.keys
            rel = t - seg.start
            x = keys[0].x
            for k in keys:
                if k.t <= rel:
                    x = k.x
            return x
    raise AssertionError(f"no segment at {t}")


def test_one_person_is_kept_in_frame_as_they_move():
    s = _samples(10, lambda t: [(500 + 100 * t, 500, 300, 0.5)])  # walks from x=500 to x=1500
    plan = plan_from_faces(s, W, H, 1080, 1920, 10, [])
    cw = plan.crop_w
    assert plan.faces_found and [seg.layout for seg in plan.segments] == ["track"]
    for t in (1, 3, 5, 7, 9):
        x = _x_at(plan, t)
        face_x = 500 + 100 * t
        assert x - cw / 2 <= face_x - 120 and face_x + 120 <= x + cw / 2, f"face out of frame at {t}s"


def test_small_movements_do_not_shake_the_frame():
    s = _samples(8, lambda t: [(960 + 12 * np.sin(t * 7), 500, 300, 0.5)])
    plan = plan_from_faces(s, W, H, 1080, 1920, 8, [])
    xs = [k.x for seg in plan.segments for k in seg.keys]
    assert max(xs) - min(xs) < 5


def test_no_faces_shows_the_whole_picture():
    s = _samples(6, lambda t: [])
    plan = plan_from_faces(s, W, H, 1080, 1920, 6, [])
    assert [seg.layout for seg in plan.segments] == ["fit"] and not plan.faces_found


def test_center_and_fit_modes_ignore_faces():
    s = _samples(4, lambda t: [(300, 500, 300, 0.5)])
    assert plan_from_faces(s, W, H, 1080, 1920, 4, [], mode="center").segments[0].keys[0].x == W / 2
    assert plan_from_faces(s, W, H, 1080, 1920, 4, [], mode="fit").segments[0].layout == "fit"


def test_two_people_far_apart_get_a_split_screen_left_on_top():
    s = _samples(8, lambda t: [(1500, 500, 320, 0.4), (420, 520, 300, 0.4)])
    plan = plan_from_faces(s, W, H, 1080, 1920, 8, [])
    seg = plan.segments[0]
    assert seg.layout == "split"
    assert seg.keys[0].x < W / 2 < seg.keys_b[0].x


def test_two_people_close_together_are_framed_together():
    s = _samples(6, lambda t: [(860, 500, 250, 0.4), (1100, 500, 250, 0.4)])
    plan = plan_from_faces(s, W, H, 1080, 1920, 6, [])
    assert plan.segments[0].layout == "track"
    assert abs(_x_at(plan, 3) - 980) < 40


def test_follows_the_person_talking_without_flicking():
    # Two people too far apart for one frame, and only one of them on screen half the time, so no split.
    def faces(t):
        a_talks = t < 6
        out = [(400, 500, 300, 0.9 if a_talks else 0.02)]
        if t < 2 or t > 4:
            out.append((1600, 500, 300, 0.02 if a_talks else 0.9))
        return out

    s = _samples(12, faces)
    plan = plan_from_faces(s, W, H, 1080, 1920, 12, [], mode="face")
    assert plan.segments[0].layout == "track"
    assert _x_at(plan, 5) < W / 2, "the first speaker is framed while they talk"
    assert _x_at(plan, 10) > W / 2, "then the second speaker"
    xs = [k.x for k in plan.segments[0].keys]
    switches = sum(1 for a, b in zip(xs, xs[1:]) if abs(a - b) > plan.crop_w * 0.4)
    assert switches <= 2


def test_scene_cuts_restart_the_framing():
    s = _samples(10, lambda t: [(400, 500, 300, 0.5)] if t < 5 else [(1500, 500, 300, 0.5)])
    plan = plan_from_faces(s, W, H, 1080, 1920, 10, [5.0])
    assert len(plan.segments) == 2
    first, second = plan.segments
    assert second.start == 5.0
    assert abs(second.keys[0].x - framing.clamp_center(1500, 0, plan.crop_w, plan.crop_h, W, H)[0]) < 1, \
        "after a cut the frame is right on the person, with no slow pan"


def test_square_output_and_portrait_source():
    s = _samples(4, lambda t: [(540, 600, 300, 0.5)])
    plan = plan_from_faces(s, 1080, 1920, 1080, 1080, 4, [])
    assert (plan.crop_w, plan.crop_h) == (1080, 1080)
    y = plan.segments[0].keys[0].y
    assert y - 540 <= 600 - 150 and 600 + 150 <= y + 540


def test_face_finder_on_a_picture_without_faces(tmp_path):
    from tests.fixtures import make_video

    video = make_video(tmp_path / "bars.mp4", duration=3, size="640x360")
    samples = framing.detect_faces(video, 0, 3, 1920, 1080)
    assert samples is not None, "the face finder model is bundled"
    assert len(samples.times) == pytest.approx(3 * FPS, abs=2)
    assert all(not f for f in samples.faces)
