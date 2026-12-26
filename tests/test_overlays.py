"""The overlay model (backend/timeline/overlays.py): wrapping, boxes, shapes, motion and slices.

These cases are also written to tests/golden/overlay_cases.json, which the frontend's overlays.test.ts
reads: the preview's copy of the formulas must give the same answers. Run this test after changing either
side (it rewrites the file; git shows whether anything moved).
"""

import json
from pathlib import Path

import pytest

from backend.services import fonts
from backend.timeline import overlays as ov
from backend.timeline.document import (
    Animation, Animations, Keyframe, ShapeItem, StickerItem, TextItem, TextStyle, Transform,
)

FIXTURE = Path(__file__).parent / "golden" / "overlay_cases.json"
CANVAS = (1080, 1920)


def metrics_for(file: str, family: str, text: str) -> tuple[ov.Metrics, dict]:
    m = fonts.metrics(fonts.FontChoice(family, file, False))
    full = ov.Metrics.of(m)
    # In character order, so the file is written the same way every run (a set's order changes between runs).
    used = {str(ord(c)): full.advances.get(ord(c), full.default_advance) for c in sorted(set(text) | set(text.upper()))}
    data = {"unitsPerEm": full.units_per_em, "advances": used, "defaultAdvance": full.default_advance,
            "emScale": full.em_scale, "ascent": full.ascent}
    return ov.Metrics(full.units_per_em, {int(k): v for k, v in used.items()}, full.default_advance, full.em_scale, full.ascent), data


WRAP_CASES = [
    ("Anton-Regular.ttf", "Anton", "WAIT FOR IT, this is a longer title that wraps", 110, 0, 0.84),
    ("Anton-Regular.ttf", "Anton", "Short", 110, 12, 0.84),
    ("Anton-Regular.ttf", "Anton", "Two\nlines typed", 96, 0, 0.5),
    ("Anton-Regular.ttf", "Anton", "Supercalifragilisticexpialidocious word", 200, 0, 0.3),
    ("PermanentMarker-Regular.ttf", "Permanent Marker", "Hand written  with   extra spaces", 80, 4, 0.6),
    ("DMSerifDisplay-Regular.ttf", "DM Serif Display", "A quote that goes on for a while, then ends.", 72, 0, 0.7),
    ("NotoSansJP-Bold.ttf", "Noto Sans JP", "これは日本語のテキストです。とても長い行になります", 90, 0, 0.6),
    ("Inter-Bold.ttf", "Inter", "Emoji in text 🔥 and ünïcödé", 64, 0, 0.5),
]


def anim(i=None, o=None, loop=None):
    return Animations(**{"in": Animation(id=i[0], duration=i[1]) if i else None,
                         "out": Animation(id=o[0], duration=o[1]) if o else None,
                         "loop": Animation(id=loop[0], duration=loop[1]) if loop else None})


MOTION_CASES = [
    ("none", dict(start=1.0, duration=2.0), anim(), 0),
    ("fade", dict(start=0.333, duration=2.0), anim(("fade", 0.3), ("fade-out", 0.3)), 0),
    ("pop", dict(start=1.005, duration=1.5), anim(("pop", 0.3), ("pop-out", 0.3)), 0),
    ("slides", dict(start=0.0, duration=3.0), anim(("slide-left", 0.4), ("slide-down-out", 0.4)), 0),
    ("slide-right-up", dict(start=2.0, duration=1.0), anim(("slide-right", 0.4), ("slide-up-out", 0.4)), 0),
    ("squeezed", dict(start=0.0, duration=0.5), anim(("pop", 0.4), ("fade-out", 0.4)), 0),
    ("typewriter", dict(start=0.5, duration=3.0), anim(("typewriter", 1.0)), 9),
    ("bounce", dict(start=0.0, duration=2.3), anim(("fade", 0.2), loop=("bounce", 0.8)), 0),
    ("wiggle", dict(start=1.0, duration=2.0, transform=Transform(rotation=-4, opacity=0.8)), anim(("slide-up", 0.4), loop=("wiggle", 0.6)), 0),
    ("keyframes", dict(start=0.5, duration=3.0, transform=Transform(x=0.3, y=0.6, scale=1.2), keyframes={
        "x": [Keyframe(t=0, v=0.3, ease="out"), Keyframe(t=1.2, v=0.7)],
        "y": [Keyframe(t=0.5, v=0.6, ease="inOut"), Keyframe(t=1.5, v=0.4)],
        "scale": [Keyframe(t=0.2, v=1.2, ease="bounce"), Keyframe(t=1.0, v=2.0, ease="inOut"), Keyframe(t=2.5, v=1.0)],
        "rotation": [Keyframe(t=0, v=0, ease="in"), Keyframe(t=2, v=30)],
        "opacity": [Keyframe(t=1, v=1), Keyframe(t=3, v=0.2)]}), anim(("fade", 0.3)), 0),
    ("keyframes-under-animation", dict(start=0.0, duration=2.0, transform=Transform(rotation=10), keyframes={
        "rotation": [Keyframe(t=0.4, v=-20, ease="out"), Keyframe(t=1.6, v=20)],
        "x": [Keyframe(t=1, v=0.5)]}), anim(("pop", 0.3), ("slide-left-out", 0.4), loop=("wiggle", 0.6)), 0),
]


def key_dict(k: ov.Key) -> dict:
    return {"t": k.t, "dx": k.dx, "dy": k.dy, "s": k.s, "rot": k.rot, "alpha": k.alpha, "chars": k.chars, "draw": k.draw}


def slice_dict(s: ov.Slice) -> dict:
    return {"t0": s.t0, "t1": s.t1, "p0": list(s.p0), "p1": list(s.p1), "org": list(s.org), "s0": s.s0, "s1": s.s1,
            "r0": s.r0, "r1": s.r1, "a0": s.a0, "a1": s.a1, "chars": s.chars, "draw": s.draw}


def build_cases() -> dict:
    out: dict = {"wrap": [], "motion": [], "shapes": [], "boxes": [], "grid": [], "scripts": [], "mix": []}
    for file, family, text, size, spacing, width in WRAP_CASES:
        m, data = metrics_for(file, family, text)
        style = TextStyle(font="anton", size=size, letter_spacing=spacing, width=width, uppercase=False)
        lay = ov.layout_text(text, style, CANVAS[0], m)
        for line, w in zip(lay.lines, lay.widths):
            assert w <= width * CANVAS[0] + 1e-6 or len(ov.tokens(line)) == 1, (text, line)
        out["wrap"].append({"text": text, "metrics": data, "style": {"size": size, "letterSpacing": spacing, "lineHeight": 1.1,
                            "width": width, "align": "center", "uppercase": False},
                            "lines": lay.lines, "widths": lay.widths, "blockW": lay.block_w, "blockH": lay.block_h,
                            "anchors": [list(lay.line_anchor(i)) for i in range(len(lay.lines))],
                            "box": ov.box_path(lay, type("B", (), {"padding": 24, "radius": 16, "tail": True})()),
                            "bands": [list(b) for b in ov.gradient_bands(lay, "#FFD60A", "#FF4D00")[:4]]})
    for name, timing, animations, n_chars in MOTION_CASES:
        item = TextItem(id=name, text="x", animation=animations, **timing)
        mo = ov.motion(item, *CANVAS, 220.0, n_chars)
        times = [k.t for k in mo.keys]
        assert times == sorted(times) and len(set(times)) == len(times)
        assert mo.keys[0].t == ov.grid(item.start) and mo.keys[-1].t == ov.grid(item.start + item.duration)
        sl = ov.slices(mo, (540.0, 700.0), (-120.0, 60.0), 1.3)
        for a, b in zip(sl, sl[1:]):
            assert a.t1 == b.t0
        probes = [mo.start + f * (mo.end - mo.start) for f in (0.0, 0.07, 0.31, 0.5, 0.77, 0.99)]
        out["motion"].append({
            "name": name, "item": {"start": item.start, "duration": item.duration,
                                   "transform": {"x": item.transform.x, "y": item.transform.y, "scale": item.transform.scale,
                                                 "rotation": item.transform.rotation, "opacity": item.transform.opacity},
                                   "keyframes": {c: [k.model_dump() for k in ks] for c, ks in item.keyframes.items()},
                                   "animation": {"in": animations.in_.model_dump() if animations.in_ else None,
                                                 "out": animations.out.model_dump() if animations.out else None,
                                                 "loop": animations.loop.model_dump() if animations.loop else None}},
            "height": 220.0, "nChars": n_chars, "keys": [key_dict(k) for k in mo.keys],
            "fadeIn": list(mo.fade_in) if mo.fade_in else None, "fadeOut": list(mo.fade_out) if mo.fade_out else None,
            "probes": [[t, key_dict(mo.at(t))] for t in probes], "slices": [slice_dict(s) for s in sl[:6]],
        })
    shape_item = ShapeItem(id="s", shape="arrow", start=0.2, duration=2, draw_on=0.5)
    mo = ov.motion(shape_item, *CANVAS, 120.0)
    out["drawOn"] = {"item": {"start": 0.2, "duration": 2, "transform": {"rotation": 0, "opacity": 1},
                              "animation": {"in": None, "out": None, "loop": None}, "drawOn": 0.5},
                     "keys": [key_dict(k) for k in mo.keys]}
    for shape in ("arrow", "circle", "rect", "underline", "highlight", "check", "cross"):
        lines = ov.shape_lines(shape, 360, 120)
        out["shapes"].append({"shape": shape, "lines": [[list(p) for p in pl] for pl in lines],
                              "partial": {str(f): [[list(p) for p in pl] for pl in ov.partial(lines, f)] for f in (0.0, 0.2, 0.55, 1.0)},
                              "width": ov.shape_width(shape, 12, 120)})
    out["boxes"].append(ov.rounded_rect(-100, -40, 100, 40, 16))
    out["boxes"].append(ov.rounded_rect(-100, -40, 100, 40, 500, True))
    out["boxes"].append(ov.rounded_rect(-10, -10, 10, 10, 0))
    out["grid"] = [[t, ov.grid(t)] for t in (0.0, 0.004, 0.005, 0.015, 1.005, 2.675, 3.3333, 7.999)]
    for text in ("Hello there", "שלום עולם", "مرحبا بالعالم", "こんにちは世界", "中文字幕测试", "한국어 자막", "Mostly English with 一 char", "สวัสดี"):
        sf = fonts.script_font(text)
        out["scripts"].append([text, {"family": sf.family, "file": sf.file} if sf else None])
    out["mix"] = [[a, b, f, ov.mix_hex(a, b, f)] for a, b, f in (("#000000", "#FFFFFF", 0.5), ("#FFD60A", "#FF4D00", 0.015625), ("#123456", "#ABCDEF", 0.9))]
    return out


def test_cases_match_the_fixture_file():
    """Writes the shared cases; the frontend test compares its own answers with these."""
    cases = build_cases()
    FIXTURE.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8"))["motion"][0]["name"] == "none"


def test_wrap_keeps_typed_breaks_and_long_words():
    m, _ = metrics_for("Anton-Regular.ttf", "Anton", "Two\n\nlines Supercalifragilistic")
    assert ov.wrap("Two\n\nlines", m, 100, 0, 1000) == ["Two", "", "lines"]
    assert ov.wrap("a Supercalifragilistic b", m, 100, 0, 50) == ["a", "Supercalifragilistic", "b"]


def test_motion_values():
    pop = ov.motion(TextItem(id="p", text="x", start=1.0, duration=2.0, animation=anim(("pop", 0.4))), *CANVAS, 100)
    assert pop.at(1.0).s == pytest.approx(0.5) and pop.at(1.2).s == pytest.approx(0.75) and pop.at(2.0).s == pytest.approx(1)
    assert pop.at(1.1).alpha == pytest.approx(0.5) and pop.fade_in == (1.0, 1.2)
    slide = ov.motion(TextItem(id="s", text="x", start=0, duration=2.0, animation=anim(("slide-left", 0.4), ("slide-up-out", 0.4))), *CANVAS, 100)
    assert slide.at(0).dx == pytest.approx(0.12 * 1080) and slide.at(0.4).dx == 0
    assert slide.at(2.0).dy == pytest.approx(-0.06 * 1920)
    tw = ov.motion(TextItem(id="t", text="x", start=0, duration=2.0, animation=anim(("typewriter", 1.0))), *CANVAS, 100, 4)
    assert [tw.at(t).chars for t in (0, 0.24, 0.25, 0.5, 0.99, 1.0, 1.5)] == [1, 1, 2, 3, 4, 4, 4]
    drawn = ov.motion(ShapeItem(id="d", shape="check", start=0, duration=1, draw_on=0.2), *CANVAS, 100)
    assert [round(drawn.at(t).draw, 2) for t in (0, 0.05, 0.12, 0.2, 0.5)] == [0.2, 0.4, 0.8, 1.0, 1.0]
    sticker = ov.motion(StickerItem(id="e", emoji="🔥", start=0, duration=1, transform=Transform(opacity=0.5)), *CANVAS, 100)
    assert sticker.at(0.5).alpha == 0.5


def test_partial_paths():
    lines = ov.shape_lines("cross", 100, 100)
    half = ov.partial(lines, 0.5)
    assert half == [lines[0]]
    assert ov.partial(lines, 0) == []
    assert ov.partial(lines, 0.25)[0][-1] == pytest.approx((0, 0))


def test_slices_turn_around_the_centre_and_slide_straight():
    item = TextItem(id="r", text="x", start=0, duration=1, transform=Transform(rotation=30),
                    animation=anim(("slide-left", 0.5)))
    mo = ov.motion(item, *CANVAS, 100)
    sl = ov.slices(mo, (500.0, 500.0), (0.0, 0.0), 1.0)[0]
    # libass turns p around org; the result must be the centre's true position at both ends
    import math

    def turned(p, org, deg):
        r = math.radians(deg)
        vx, vy = p[0] - org[0], p[1] - org[1]
        return (org[0] + vx * math.cos(r) - vy * math.sin(r), org[1] + vx * math.sin(r) + vy * math.cos(r))

    assert turned(sl.p0, sl.org, sl.r0) == pytest.approx((500 + 0.12 * 1080, 500))
    assert turned(sl.p1, sl.org, sl.r0) == pytest.approx((500, 500))
