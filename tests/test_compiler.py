"""The export compiler is a pure function: the same document always gives the same command.

The golden files in tests/golden/ hold the whole command (arguments, filter graph and the files it reads)
for each case. If a change to the compiler is meant, regenerate them with UPDATE_GOLDEN=1 and read the
diff. The real renders are checked in tests/test_timeline_render.py.
"""

import json
import os
from pathlib import Path

import pytest

from backend.models import CropKey, CropPlan, CropSegment, MediaInfo, Transcript, Word
from backend.timeline import compiler, upgrade
from backend.timeline.compiler import CompileError, Context, Encoder, compile_export, tempo_chain, timeline_words

GOLDEN = Path(__file__).parent / "golden"
ENC = Encoder(["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high"])
MEDIA = MediaInfo(duration=600, width=1920, height=1080, coded_width=1920, coded_height=1080, fps=30, has_audio=True)
SONG = MediaInfo(duration=200, width=0, height=0, coded_width=0, coded_height=0, fps=0, has_video=False, has_audio=True)
MEASURED = {"input_i": "-23.10", "input_tp": "-6.20", "input_lra": "5.10", "input_thresh": "-33.40", "target_offset": "0.30"}
WORDS = "so the thing nobody tells you about cooking at home is that the sauce matters more than the meat".split()
TRANSCRIPT = Transcript(language="en", words=[Word(text=w, start=10 + i * 0.4, end=10 + i * 0.4 + 0.3) for i, w in enumerate(WORDS)])


def plan(*segments, crop=(608, 1080)):
    return CropPlan(src_w=1920, src_h=1080, crop_w=crop[0], crop_h=crop[1], segments=list(segments))


def still(start=0.0, end=99.0, x=960.0):
    return CropSegment(start=start, end=end, layout="track", keys=[CropKey(t=0, x=x, y=540)])


def single(**item):
    return upgrade.load({
        "schemaVersion": 1, "canvas": {"width": 1080, "height": 1920, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}},
        "tracks": [{"id": "t-main", "kind": "video", "main": True,
                    "items": [{"id": "v1", "assetId": "src", "start": 0, "sourceIn": 10, "sourceOut": 16, **item}]},
                   {"id": "t-capt", "kind": "captions", "style": {"preset": "bold"}, "wordEdits": {"2": "secret"}}],
    })


def multi():
    return upgrade.load({
        "schemaVersion": 1, "canvas": {"width": 1080, "height": 1920, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}, "song": {"kind": "audio", "source": "library", "libraryId": 1}},
        "tracks": [
            {"id": "t-main", "kind": "video", "main": True, "items": [
                {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 10, "sourceOut": 13, "transitionOut": {"id": "zoom-in", "duration": 0.5}},
                {"id": "v2", "assetId": "src", "start": 2.5, "sourceIn": 30, "sourceOut": 33, "speed": 1.5, "volumeDb": -3},
                {"id": "v3", "assetId": "src", "start": 4.5, "sourceIn": 13, "sourceOut": 16, "speed": 0.25, "muted": True}]},
            {"id": "t-capt", "kind": "captions"},
            {"id": "t-music", "kind": "audio", "items": [
                {"id": "m1", "assetId": "song", "start": 1, "sourceIn": 5, "sourceOut": 60, "volumeDb": -14, "fadeIn": 0.5, "fadeOut": 2}]}],
    })


def ctx(plans, **kw):
    base = dict(files={"src": Path("talk.mp4"), "song": Path("song.m4a")}, media={"src": MEDIA, "song": SONG}, plans=plans,
                transcript=TRANSCRIPT, fonts_dir=Path("fonts"))
    base.update(kw)
    return Context(**base)


def check(name: str, cmd: compiler.Command, c: Context) -> None:
    fonts = compiler.filter_path(c.fonts_dir)
    got = {"args": cmd.args, "graph": cmd.graph.replace(fonts, "{FONTS}").split(";\n"), "duration": cmd.duration,
           "files": {k: v.replace(fonts, "{FONTS}") for k, v in sorted(cmd.files.items()) if k != "graph.txt"}}
    assert cmd.files["graph.txt"] == cmd.graph + "\n"
    path = GOLDEN / f"{name}.json"
    if os.environ.get("UPDATE_GOLDEN"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    assert got == json.loads(path.read_text(encoding="utf-8")), f"{name} changed: rerun with UPDATE_GOLDEN=1 if that's meant"


def test_an_old_clip_still_crop_with_captions():
    c = ctx({"v1": plan(still())})
    check("single_still_captions", compile_export(single(), c, ENC, measured=MEASURED), c)


def test_a_moving_crop_writes_its_commands_file():
    keys = [CropKey(t=0, x=700, y=540), CropKey(t=2, x=1300, y=540), CropKey(t=6, x=1300, y=540)]
    d = single()
    d.captions().style.preset = "none"
    c = ctx({"v1": plan(CropSegment(start=0, end=6, layout="track", keys=keys))})
    cmd = compile_export(d, c, ENC, measured=None)
    assert "crop0.cmd" in cmd.files and "captions.ass" not in cmd.files
    check("single_moving_crop", cmd, c)


def test_auto_framing_with_three_shots():
    split = CropSegment(start=4, end=6, layout="split", keys=[CropKey(t=0, x=500, y=500)], keys_b=[CropKey(t=0, x=1400, y=520)])
    c = ctx({"v1": plan(still(0, 2), CropSegment(start=2, end=4, layout="fit"), split)})
    check("single_three_shots", compile_export(single(), c, ENC, measured=MEASURED), c)


def test_cuts_speed_a_transition_and_music():
    p = plan(still())
    c = ctx({"v1": p, "v2": p, "v3": p})
    d = multi()
    assert d.duration == 16.5  # 3 + 2 at 1.5x - 0.5 overlap + 12 at 0.25x
    check("multi", compile_export(d, c, ENC, measured=MEASURED), c)
    check("multi_measure", compile_export(d, c, ENC, measure=True), c)


def test_newer_ffmpeg_hdr_and_a_silent_video():
    hdr = MEDIA.model_copy(update={"is_hdr": True, "fps": 59.94, "has_audio": False, "coded_width": 1080, "coded_height": 1920, "rotation": 90})
    c = ctx({"v1": plan(still())}, media={"src": hdr}, ffmpeg_major=7, tonemap="zscale=t=linear,tonemap=hable,zscale=t=bt709")
    check("single_hdr_ffmpeg7", compile_export(single(), c, ENC, measured=None), c)


def test_fit_on_a_colour_background():
    d = single(layout={"mode": "fit"})
    d.canvas.background.type, d.canvas.background.color = "color", "#1E2024"
    c = ctx({"v1": plan(CropSegment(start=0, end=6, layout="fit"))})
    cmd = compile_export(d, c, ENC)
    assert "drawbox=c=#1E2024@1:t=fill" in cmd.graph and "gblur" not in cmd.graph


def test_what_this_version_cant_export_is_named():
    d = upgrade.load({**upgrade.dump(multi())})
    raw = upgrade.dump(d)
    raw["tracks"].append({"id": "t-text", "kind": "overlay", "items": [{"id": "x1", "type": "text", "start": 0, "duration": 1, "text": "Hi"}]})
    raw["tracks"][2]["items"][0]["duck"] = {"enabled": True}
    raw["tracks"][0]["items"][0]["look"] = {"id": "warm"}
    with pytest.raises(CompileError) as err:
        compile_export(upgrade.load(raw), ctx({}), ENC)
    assert str(err.value) == ("this version can't export looks and effects, music that gets quieter under speech, "
                              "text, stickers and pictures yet")
    with pytest.raises(CompileError, match="framing for 'v1'"):
        compile_export(single(), ctx({}), ENC)
    with pytest.raises(CompileError, match="file for 'src' is missing"):
        compile_export(single(), ctx({"v1": plan(still())}, files={}), ENC)


def test_speed_steps_and_words_on_the_timeline():
    assert tempo_chain(1.0) == []
    assert tempo_chain(1.5) == ["atempo=1.5"]
    assert tempo_chain(4.0) == ["atempo=2", "atempo=2"]
    assert tempo_chain(3.0) == ["atempo=2", "atempo=1.5"]
    assert tempo_chain(0.25) == ["atempo=0.5", "atempo=0.5"]
    assert tempo_chain(0.3) == ["atempo=0.5", "atempo=0.6"]

    words, origin = timeline_words(multi(), TRANSCRIPT, "src")
    words = words.words
    # v1 hears words 0-7 (10 s to 13 s); v2 (30 s to 33 s) hears none; v3 hears words 7 onwards again at a quarter speed.
    assert [origin[n] for n in range(8)] == list(range(8))
    assert words[0].start == 0 and words[1].start == pytest.approx(0.4)
    w = next(n for n, i in origin.items() if i == 8 and n >= 8)
    assert words[w].start == pytest.approx(4.5 + (13.2 - 13) / 0.25)
    assert compiler.ffmpeg_major("7.1-full_build") == 7 and compiler.ffmpeg_major("n6.1.1") == 6 and compiler.ffmpeg_major("") == 6
