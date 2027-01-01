"""Effects (backend/timeline/effects.py) and the export of looks, adjustments and effects.

The per-frame numbers are also written to tests/golden/effect_cases.json, which the frontend's effects.test.ts
reads: the preview must draw each effect with the same numbers. Run this test after changing either side (it
rewrites the file; git shows whether anything moved).
"""

import json
import subprocess
from pathlib import Path

import pytest

from backend.models import CropKey, CropPlan, CropSegment
from backend.pipeline import probe, render
from backend.services import ffmpeg
from backend.timeline import compiler, effects, upgrade
from backend.timeline.document import EffectRef
from tests.fixtures import make_video
from tests.test_compiler import check, ctx, plan, single, still

FIXTURE = Path(__file__).parent / "golden" / "effect_cases.json"
W, H, FPS, PIECE = 1080, 1920, 30, 4.0

CASES = [
    EffectRef(id="shake", start=0.5, params={"amount": 20, "length": 1.5}),
    EffectRef(id="zoom-pulse", start=0.2, params={"amount": 10, "every": 0.4}),
    EffectRef(id="slow-zoom", params={"direction": "out"}),
    EffectRef(id="blur-in", params={"amount": 30}),
    EffectRef(id="blur-out", start=3.4),
    EffectRef(id="rgb-split", start=1, params={"amount": 12}),
    EffectRef(id="flash", start=2, params={"amount": 80, "length": 0.5}),
    EffectRef(id="bw-pop", start=1.5),
    EffectRef(id="mirror", start=1, params={"length": 2}),
    EffectRef(id="vignette-pulse", start=0.5, params={"amount": 90, "every": 0.5}),
    EffectRef(id="punch-in", start=1.6, params={"amount": 20, "length": 1.2}),
    EffectRef(id="jump-zoom"),
    EffectRef(id="shake", start=0, enabled=False),
]
MOMENTS = [n / FPS for n in (0, 6, 12, 15, 24, 30, 45, 52, 60, 61, 75, 90, 102, 105, 119)]


def test_cases_and_fixture():
    out = []
    for e in CASES:
        out.append({"effect": e.model_dump(by_alias=True), "values": [effects.frame_values(e, PIECE, W, H, t) for t in MOMENTS]})
    data = {"about": "Written by tests/test_effects.py; read by frontend/src/studio/effects.test.ts.",
            "piece": PIECE, "width": W, "height": H, "moments": MOMENTS, "cases": out}
    FIXTURE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    assert out[-1]["values"] == [None] * len(MOMENTS)  # switched off


def test_windows_and_values():
    shake = CASES[0]
    assert effects.window(shake, PIECE) == (0.5, 2.0)
    assert effects.frame_values(shake, PIECE, W, H, 0.4) is None and effects.frame_values(shake, PIECE, W, H, 2.0) is None
    x, y, sw, sh = effects.frame_values(shake, PIECE, W, H, 1.0)["rect"]
    assert sw > W and sh > H and W - sw <= x <= 0 and H - sh <= y <= 0  # the bigger copy always covers the frame
    assert effects.window(CASES[2], PIECE) == (0.0, PIECE)  # length 0: to the end of the piece
    z0 = effects.frame_values(CASES[2], PIECE, W, H, 0)["rect"][2]
    z1 = effects.frame_values(CASES[2], PIECE, W, H, 3.9)["rect"][2]
    assert z0 > z1 >= W  # zooming out
    assert effects.frame_values(CASES[3], PIECE, W, H, 0)["sigma"] == 30 and effects.frame_values(CASES[3], PIECE, W, H, 0.6) is None
    assert effects.frame_values(CASES[6], PIECE, W, H, 2.0)["flash"] == 0.8
    assert effects.frame_values(CASES[5], PIECE, 540, 960, 1.0)["shift"] == 6  # pixels scale with the frame


def test_jump_cut_zoom_is_on_every_other_piece():
    mine = [EffectRef(id="flash")]
    assert effects.jump_effects(False, 1, mine) == mine
    assert effects.jump_effects(True, 0, mine) == mine and effects.jump_effects(True, 2, mine) == mine
    got = effects.jump_effects(True, 1, mine)
    assert [e.id for e in got] == ["jump-zoom", "flash"]  # first, so the flash works on the zoomed picture
    x, y, sw, sh = effects.frame_values(got[0], PIECE, W, H, 3.99)["rect"]
    assert (sw, sh) == (1166, 2072) and (x, y) == (-43, -76)  # 108%, centred, the whole piece
    doc = upgrade.load({
        "schemaVersion": 2, "canvas": {"width": 1080, "height": 1920, "fps": 30}, "jumpZoom": True,
        "assets": {"src": {"kind": "video", "source": "project"}},
        "tracks": [{"id": "t-main", "kind": "video", "main": True,
                    "items": [{"id": f"v{n}", "assetId": "src", "start": 2.0 * n, "sourceIn": 10 + 3.0 * n,
                               "sourceOut": 12 + 3.0 * n} for n in range(3)]}]})
    c = ctx({f"v{n}": plan(still()) for n in range(3)})
    g = compiler.compile_export(doc, c, compiler.Encoder(["-c:v", "libx264"])).graph
    assert "[fs1_0]scale=w='2*trunc(1080*1.08/2)'" in g and "[fs0_0]" not in g and "[fs2_0]" not in g


def test_export_steps_are_named_and_files_written():
    doc = single(look={"id": "film", "strength": 0.6},
                 adjust={"contrast": 0.2, "sharpness": 0.5, "blur": 0.1, "vignette": 0.5, "grain": 0.4},
                 effects=[e.model_dump(by_alias=True) for e in CASES[:-1] if e.id != "jump-zoom"])
    c = ctx({"v1": plan(still())})
    cmd = compiler.compile_export(doc, c, compiler.Encoder(["-c:v", "libx264"]))
    g = cmd.graph
    for step in ("format=gbrp", "lut3d=file=look0.cube:interp=trilinear", "convolution=", "gblur=sigma=2.16:steps=3",
                 "vignette=angle=0.5:dither=0", "blend=all_mode=grainmerge", "rgbashift=rh=-12:bh=12", "colorchannelmixer=",
                 "hflip", "sendcmd=f=blur0_3.cmd", "colorlevels@f0_6", "eval=frame", "format=yuv420p[v0]"):
        assert step in g, step
    assert cmd.files["look0.cube"].startswith("# ClipMaker look film at 0.60\nLUT_3D_SIZE 33\n")
    assert all(isinstance(cmd.files[f"grain0_{k}.png"], bytes) for k in range(4))
    assert "grain0_%d.png" in cmd.args
    check("single_looks_effects", cmd, c)


def test_unknown_looks_and_effects_are_named():
    doc = single(look={"id": "sepia"}, effects=[{"id": "spin"}, {"id": "melt", "enabled": False}])
    with pytest.raises(compiler.CompileError, match="the effect 'spin', the look 'sepia'"):
        compiler.compile_export(doc, ctx({"v1": plan(still())}), compiler.Encoder([]))


@pytest.mark.slow
def test_a_real_export_with_every_effect(tmp_path):
    src = make_video(tmp_path / "talk.mp4", duration=8, size="640x360")
    media = probe.probe(src)
    doc = upgrade.load({
        "schemaVersion": 2, "canvas": {"width": 360, "height": 640, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}},
        "tracks": [{"id": "t-main", "kind": "video", "main": True, "items": [
            {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 1, "sourceOut": 4,
             "look": {"id": "teal-orange", "strength": 0.8},
             "adjust": {"brightness": 0.1, "sharpness": 0.4, "blur": 0.05, "vignette": 0.6, "grain": 0.5},
             "effects": [e.model_dump(by_alias=True) for e in CASES[:5]],
             "transitionOut": {"id": "pixelate", "duration": 0.5}},
            {"id": "v2", "assetId": "src", "start": 2.5, "sourceIn": 5, "sourceOut": 7.5,
             "effects": [e.model_dump(by_alias=True) for e in CASES[5:] if e.id != "jump-zoom"]}]},
            {"id": "t-capt", "kind": "captions", "style": {"preset": "none"}}],
    })
    plans = {i: CropPlan(src_w=640, src_h=360, crop_w=202, crop_h=360,
                         segments=[CropSegment(start=0, end=99, layout="track", keys=[CropKey(t=0, x=320, y=180)])])
             for i in ("v1", "v2")}
    c = compiler.Context(files={"src": src}, media={"src": media}, plans=plans, transcript=None, fonts_dir=tmp_path / "fonts",
                         **compiler.ffmpeg_facts(ffmpeg.tools().version))
    out = render.render_timeline(doc, c, tmp_path, encoder=["-c:v", "libx264", "-preset", "ultrafast"])
    r = subprocess.run([ffmpeg.tools().ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames,width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True)
    w, h, frames = r.stdout.strip().split(",")
    assert (w, h) == ("360", "640") and abs(int(frames) - 150) <= 1


def test_transitions_follow_this_computers_ffmpeg(monkeypatch):
    """The transition list is read from ffmpeg's own help, and one it doesn't have is not offered."""
    from backend.services import ffmpeg
    from backend.timeline import registry

    found = ffmpeg.find_tools()
    assert found is not None and {"fade", "slideleft", "hblur", "squeezeh"} <= found.transitions
    assert "custom" not in found.transitions
    without = ffmpeg.Tools(found.ffmpeg, found.ffprobe, found.source, found.filters, found.version, found.transitions - {"pixelize"})
    monkeypatch.setattr(ffmpeg, "find_tools", lambda *a, **k: without)
    shown = {e.id: e.hidden for e in registry.public() if e.kind == "transition"}
    assert shown["pixelate"] is True
    assert registry.get("pixelate", "transition") is not None  # an old document that uses it can still be read
    monkeypatch.setattr(ffmpeg, "find_tools", lambda *a, **k: None)
    assert all(not e.hidden for e in registry.public() if e.kind == "transition" and registry.passes(e))
