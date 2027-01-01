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


def _golden_file(name: str, v: str | bytes, fonts: str) -> str:
    """Pictures and LUT tables go in as a fingerprint: the golden file holds what can be read in a diff."""
    if isinstance(v, bytes) or name.endswith(".cube"):
        import hashlib

        data = v if isinstance(v, bytes) else v.encode()
        return f"{len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()[:16]}"
    return v.replace(fonts, "{FONTS}")


def check(name: str, cmd: compiler.Command, c: Context) -> None:
    fonts = compiler.filter_path(c.fonts_dir)
    got = {"args": cmd.args, "graph": cmd.graph.replace(fonts, "{FONTS}").split(";\n"), "duration": cmd.duration,
           "files": {k: _golden_file(k, v, fonts) for k, v in sorted(cmd.files.items()) if k != "graph.txt"}}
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


def test_ffmpeg_7_0_gets_its_frame_rate_back():
    """ffmpeg 7.0's setpts forgets the frame rate: the rate is named again before each transition and at the end,
    and the length given is that of the frames kept. Every other ffmpeg gets the same graph as before."""
    assert [compiler.forgets_rate(v) for v in ("7.0", "7.0.2", "n7.0.2-6-g7e69129d2f-20240831", "7.1", "7.1.1", "n8.0.1",
                                               "6.1.1-3ubuntu5", "70.0", "")] == [True] * 3 + [False] * 6
    assert compiler.ffmpeg_facts("7.0") == {"ffmpeg_major": 7, "restore_rate": True}
    p = plan(still())
    d = multi()
    plain = compile_export(d, ctx({"v1": p, "v2": p, "v3": p}, ffmpeg_major=7), ENC, measured=MEASURED)
    fixed = compile_export(d, ctx({"v1": p, "v2": p, "v3": p}, ffmpeg_major=7, restore_rate=True), ENC, measured=MEASURED)
    assert "fps=30:eof_action=pass" not in plain.graph
    assert "[v0]fps=30:eof_action=pass[xa1];\n[v1]fps=30:eof_action=pass[xb1];\n[xa1][xb1]xfade=" in fixed.graph
    assert fixed.graph.rstrip().endswith("format=yuv420p,fps=30:eof_action=pass[vout]")
    assert plain.graph.replace(",fps=30:eof_action=pass[vout]", "[vout]") != fixed.graph  # the joins changed too
    t = lambda c: c.args[c.args.index("-t", len(c.args) - 12) + 1]
    assert d.duration == 16.5 and t(plain) == t(fixed) == "16.500"  # whole frames already
    raw = upgrade.dump(d)
    raw["tracks"][0]["items"][-1]["sourceOut"] -= 0.01  # at a quarter speed: 16.46 s, 493.8 frames, so 494 kept
    d = upgrade.load(raw)
    assert d.duration == pytest.approx(16.46)
    assert (t(compile_export(d, ctx({"v1": p, "v2": p, "v3": p}), ENC, measured=MEASURED)),
            t(compile_export(d, ctx({"v1": p, "v2": p, "v3": p}, restore_rate=True), ENC, measured=MEASURED))) == ("16.460", "16.467")


def test_sound_fades_ducking_loops_effects_and_a_cleaner_voice():
    """Milestone 9: the pieces fade in and out, the voice is cleaned up, a looping song gets quieter under speech,
    a built-in sound plays at 2 s, and the second piece's sound was moved to its own track (Detach audio)."""
    raw = upgrade.dump(multi())
    main = raw["tracks"][0]["items"]
    main[0]["fadeIn"] = 0.4
    main[1]["fadeOut"] = 0.3
    main[1]["muted"] = True
    raw["voice"] = {"clean": 0.5}
    raw["assets"]["pop"] = {"kind": "audio", "source": "builtin", "name": "sound:pop"}
    song = raw["tracks"][2]["items"][0]
    song.update({"sourceIn": 5, "sourceOut": 9, "loop": True, "length": 16, "duck": {"enabled": True, "amountDb": -12}})
    raw["tracks"][2]["items"].append({"id": "m2", "assetId": "song", "start": 3, "sourceIn": 0, "sourceOut": 4, "muted": True})
    raw["tracks"].append({"id": "t-fx", "kind": "audio", "role": "effects", "items": [
        {"id": "s1", "assetId": "pop", "start": 2, "sourceIn": 0, "sourceOut": 0.16, "volumeDb": -6}]})
    raw["tracks"].append({"id": "t-voice", "kind": "audio", "role": "voice", "items": [
        {"id": "a1", "assetId": "src", "start": 2.5, "sourceIn": 30, "sourceOut": 33, "speed": 1.5, "volumeDb": -3}]})
    d = upgrade.load(raw)
    p = plan(still())
    c = ctx({"v1": p, "v2": p, "v3": p}, files={"src": Path("talk.mp4"), "song": Path("song.m4a"), "pop": Path("sounds/pop.wav")})
    cmd = compile_export(d, c, ENC, measured=MEASURED)
    g = cmd.graph
    assert "afade=t=in:d=0.4[a0]" in g  # the first piece's own fade
    assert "highpass=f=80:poles=2,afftdn=nr=15.0:nf=-50.0,acompressor" in g
    assert "aloop=loop=-1:size=192000" in g and "atrim=end=15.500000" in g  # 4 s looped to the 15.5 s left
    assert "volume='pow(10,-12.000*(" in g  # quieter under speech
    assert "[4:a:0]" in g and "adelay=2000:all=1" in g  # the pop (inputs 0-2 are the pieces, 3 the song), at 2 s
    assert g.count("amix=inputs=4") == 1  # voice + song + pop + detached sound (the muted song isn't there)
    check("multi_sound", cmd, c)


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
    raw["tracks"].append({"id": "t-text", "kind": "overlay", "items": [{"id": "x1", "type": "text", "start": 0, "duration": 1, "text": "Hi",
                                                                         "keyframes": {"x": [{"t": 0, "v": 0.2}, {"t": 1, "v": 0.8}]}}]})
    raw["tracks"][2]["items"][0]["duck"] = {"enabled": True}  # exports since milestone 9: not named
    raw["tracks"][0]["items"][0]["look"] = {"id": "warm"}  # looks export since milestone 8: not named
    raw["tracks"][0]["items"][0]["keepPitch"] = False  # since milestone 10, like keyframes: not named
    raw["tracks"][0]["items"][0]["effects"] = [{"id": "mystery"}]  # not in the registry
    with pytest.raises(CompileError) as err:
        compile_export(upgrade.load(raw), ctx({}), ENC)
    assert str(err.value) == "this version can't export the effect 'mystery' yet"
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


def layered():
    """A clip with one of each kind of layer, and captions with emoji."""
    d = upgrade.dump(single())
    d["assets"]["logo"] = {"kind": "image", "source": "library", "libraryId": 2}
    d["tracks"][1]["style"] = {"preset": "karaoke", "highlightColor": "#00E5FF"}
    d["tracks"][1]["emoji"] = {"13": "🔥"}  # "sauce", 15.2 s in the video
    d["tracks"].insert(1, {"id": "t-layers", "kind": "overlay", "items": [
        {"id": "x1", "type": "text", "start": 0.2, "duration": 3, "text": "Nobody tells you {this}",
         "transform": {"x": 0.5, "y": 0.25, "rotation": -3},
         "style": {"font": "anton", "size": 110, "stroke": {"color": "#000000", "width": 6},
                   "shadow": {"color": "#000000", "opacity": 0.5, "x": 0, "y": 8},
                   "box": {"color": "#E11D48", "opacity": 0.9, "padding": 30, "radius": 24, "tail": True}},
         "animation": {"in": {"id": "pop", "duration": 0.4}, "out": {"id": "slide-left-out", "duration": 0.3},
                       "loop": {"id": "wiggle", "duration": 0.8}}},
        {"id": "s1", "type": "shape", "shape": "check", "start": 1, "duration": 2, "drawOn": 0.3, "transform": {"x": 0.3, "y": 0.6}},
        {"id": "e1", "type": "sticker", "emoji": "😂", "start": 1.5, "duration": 2, "size": 200, "transform": {"x": 0.75, "y": 0.6, "rotation": 10},
         "animation": {"in": {"id": "slide-up", "duration": 0.3}, "loop": {"id": "bounce", "duration": 0.8}}},
        {"id": "i1", "type": "image", "assetId": "logo", "start": 0, "duration": 6, "width": 240, "transform": {"x": 0.85, "y": 0.08, "opacity": 0.8}},
        {"id": "p1", "type": "progress", "start": 0, "duration": 6, "position": "top"},
        {"id": "x2", "type": "text", "start": 3.2, "duration": 2.5, "text": "the sauce", "transform": {"x": 0.5, "y": 0.8},
         "style": {"font": "permanent-marker", "size": 90, "fill": "#FFD60A", "fill2": "#FF4D00", "uppercase": True},
         "animation": {"in": {"id": "typewriter", "duration": 0.6}, "out": {"id": "fade-out", "duration": 0.3}}},
    ]})
    return upgrade.load(d)


def test_text_shapes_stickers_pictures_and_caption_emoji():
    root = Path(__file__).resolve().parent.parent.as_posix()
    c = ctx({"v1": plan(still())}, files={"src": Path("talk.mp4"), "logo": Path("logo.png")}, image_sizes={"logo": (600, 300)})
    cmd = compile_export(layered(), c, ENC, measured=MEASURED)
    cmd.args = [a.replace(root, "{ROOT}") for a in cmd.args]
    assert sorted(f.name for f in cmd.fonts) == ["Anton-Regular.ttf", "Montserrat-Black.ttf", "PermanentMarker-Regular.ttf"]
    assert all(f.exists() for f in cmd.fonts)
    # Layers go on bottom to top, then captions, then the caption's emoji; pictures come in as looped stills.
    g = cmd.graph
    # A gradient title is a picture of its bands ([3:v:0]) seen through its letters (mask2.ass).
    order = [g.index(s) for s in ("overlay0.ass", "[1:v:0]", "[2:v:0]", "overlay1.ass", "[3:v:0]", "mask2.ass", "captions.ass", "[4:v:0]")]
    assert order == sorted(order)
    assert cmd.args.count("-loop") == 4 and "{ROOT}/backend/assets/emoji/1f602.webp" in cmd.args and "gradient2.png" in cmd.args
    assert "alphamerge" in g and r"\{this\}" in cmd.files["overlay0.ass"]
    assert "\\kf" in cmd.files["captions.ass"]
    check("layers", cmd, c)


def test_a_callout_is_exported_as_its_picture():
    d = layered()
    sticker = next(i for t in d.tracks for i in getattr(t, "items", []) if getattr(i, "type", "") == "sticker")
    sticker.emoji = "\ue002"  # Like
    c = ctx({"v1": plan(still())}, files={"src": Path("talk.mp4"), "logo": Path("logo.png")}, image_sizes={"logo": (600, 300)})
    cmd = compile_export(d, c, ENC, measured=MEASURED)
    assert any(a.endswith("backend/assets/callouts/callout-like.webp") for a in cmd.args)


def test_missing_layer_files_are_named():
    d = layered()
    c = ctx({"v1": plan(still())}, files={"src": Path("talk.mp4")})
    with pytest.raises(CompileError, match="the file for 'logo' is missing"):
        compile_export(d, c, ENC)
    d.tracks[1].items[0].style.font = "font-77"
    c = ctx({"v1": plan(still())}, files={"src": Path("talk.mp4"), "logo": Path("logo.png")})
    with pytest.raises(CompileError, match="the font file for 'font-77' is missing"):
        compile_export(d, c, ENC)
