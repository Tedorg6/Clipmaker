"""Real renders through the timeline compiler.

Old clips must look the same after moving to timelines: each framing is rendered with the renderer clips
were made with before (frozen in tests/legacy_render.py) and with the timeline export, and the pictures
are compared with SSIM. The brief's bar is an average above 0.98; the export reuses the same framing
filters, so in practice they match exactly. A timeline with cuts, speed changes, a transition and music
must come out at exactly its length, with steady frames and sound.
"""

import re
import subprocess
from pathlib import Path

import pytest

from backend import db
from backend.models import CaptionStyle, CropKey, CropPlan, CropSegment
from backend.pipeline import captions, probe, render
from backend.services import ffmpeg
from backend.timeline import compiler, migrate, upgrade
from tests import legacy_render
from tests.fixtures import make_transcript, make_video

pytestmark = pytest.mark.slow

ENC = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-profile:v", "high"]


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    db.migrate()  # the old renderer reads the hardware-encoder setting
    d = tmp_path_factory.mktemp("timeline-render")
    src = make_video(d / "talk.mp4", duration=40, size="1280x720", loud_at=(12, 14))
    return d, src, probe.probe(src), make_transcript(40)


def _ssim(a: Path, b: Path) -> float:
    r = ffmpeg.run_ffmpeg(["-loglevel", "info", "-i", str(a), "-i", str(b), "-lavfi", "ssim", "-f", "null", "-"])
    return float(re.search(r"All:([\d.]+)", r.stderr).group(1))


def _frames(path: Path) -> int:
    r = subprocess.run([ffmpeg.tools().ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def _plans(media):
    from backend.pipeline.framing import crop_size

    cw, ch = crop_size(media.width, media.height, 1080, 1920)
    mid = (media.width / 2, media.height / 2)

    def p(*segs):
        return CropPlan(src_w=media.width, src_h=media.height, crop_w=cw, crop_h=ch, segments=list(segs))

    still = CropSegment(start=0, end=8, layout="track", keys=[CropKey(t=0, x=mid[0] - 200, y=mid[1])])
    moving = CropSegment(start=0, end=8, layout="track",
                         keys=[CropKey(t=0, x=300, y=mid[1]), CropKey(t=3, x=900, y=mid[1]), CropKey(t=8, x=1000, y=mid[1])])
    split = CropSegment(start=5, end=8, layout="split", keys=[CropKey(t=0, x=320, y=360)], keys_b=[CropKey(t=0, x=960, y=360)])
    return {
        "still": (p(still), "face", "bold"),
        "moving": (p(moving), "face", "none"),
        "fit": (p(CropSegment(start=0, end=8, layout="fit")), "fit", "box"),
        "shots": (p(CropSegment(start=0, end=2.5, layout="track", keys=still.keys), CropSegment(start=2.5, end=5, layout="fit"), split),
                  "auto", "pop"),
    }


def test_old_clips_look_the_same_through_the_timeline(source, tmp_path, monkeypatch):
    d, src, media, transcript = source
    if compiler.forgets_rate(ffmpeg.tools().version):
        # ffmpeg 7.0's setpts forgets the frame rate, so the old renderer's clips with several shots came out at 25
        # frames a second there, dropping frames. Compare with what it made everywhere else: its frames at 30.
        build = legacy_render.build_video_graph
        monkeypatch.setattr(legacy_render, "build_video_graph", lambda *a, **k: build(*a, **k).replace(
            "format=yuv420p[vout]", "format=yuv420p,fps=30:eof_action=pass[vout]"))
    start, end = 6.0, 14.0
    scores = {}
    for name, (plan, framing, preset) in _plans(media).items():
        style = CaptionStyle(preset=preset, uppercase=preset in ("bold", "pop"))
        old = tmp_path / f"old-{name}"
        old.mkdir()
        lay = captions.layout(transcript, start, end, 1080, 1920, style, {"3": "fixed"})
        (old / "captions.ass").write_text(captions.build_ass(lay, style), encoding="utf-8", newline="\n")
        legacy_render._encoder_args = lambda hw: ENC
        legacy_render.render_clip(src, media, old, start, end, 1080, 1920, plan, has_captions=preset != "none" and bool(lay.groups))

        clip = {"start": start, "end": end, "shape": "9:16", "framing_mode": framing, "caption_style": style.model_dump_json(),
                "caption_words": '{"3": "fixed"}'}
        doc = migrate.from_clip(clip, media)
        new = tmp_path / f"new-{name}"
        new.mkdir()
        ctx = compiler.Context(files={"src": src}, media={"src": media}, plans={"v1": plan}, transcript=transcript,
                               **compiler.ffmpeg_facts(ffmpeg.tools().version), tonemap=probe.tonemap_filter())
        out = render.render_timeline(doc, ctx, new, encoder=ENC)
        a, b = ffmpeg.probe_json(out), ffmpeg.probe_json(old / "clip.mp4")
        assert float(a["format"]["duration"]) == pytest.approx(float(b["format"]["duration"]), abs=0.03)
        scores[name] = _ssim(out, old / "clip.mp4")
    print("SSIM old versus timeline:", scores)
    assert sum(scores.values()) / len(scores) > 0.98
    assert min(scores.values()) > 0.97


def test_a_timeline_with_cuts_speed_a_transition_and_music(source, tmp_path):
    d, src, media, transcript = source
    music = tmp_path / "music.m4a"
    ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100:duration=30", "-ac", "1", "-c:a", "aac", str(music)])
    doc = upgrade.load({
        "schemaVersion": 1, "canvas": {"width": 720, "height": 1280, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}, "song": {"kind": "audio", "source": "library", "libraryId": 1}},
        "tracks": [
            {"id": "t-main", "kind": "video", "main": True, "items": [
                {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 6, "transitionOut": {"id": "slide-left", "duration": 0.5}},
                {"id": "v2", "assetId": "src", "start": 3.5, "sourceIn": 20, "sourceOut": 26, "speed": 2, "layout": {"mode": "fit"}},
                {"id": "v3", "assetId": "src", "start": 6.5, "sourceIn": 30, "sourceOut": 31.5, "speed": 0.5}]},
            {"id": "t-capt", "kind": "captions"},
            {"id": "t-music", "kind": "audio", "items": [
                {"id": "m1", "assetId": "song", "start": 1, "sourceIn": 0, "sourceOut": 20, "volumeDb": -10, "fadeIn": 0.5, "fadeOut": 1}]}]})
    assert doc.duration == 9.5
    from backend.pipeline.framing import crop_size

    cw, ch = crop_size(media.width, media.height, 720, 1280)
    plan = CropPlan(src_w=media.width, src_h=media.height, crop_w=cw, crop_h=ch)
    fit = CropPlan(src_w=media.width, src_h=media.height, crop_w=cw, crop_h=ch, segments=[CropSegment(start=0, end=6, layout="fit")])
    ctx = compiler.Context(files={"src": src, "song": music}, media={"src": media, "song": probe.probe(music)},
                           plans={"v1": plan, "v2": fit, "v3": plan}, transcript=transcript,
                           **compiler.ffmpeg_facts(ffmpeg.tools().version), tonemap=probe.tonemap_filter())
    out = render.render_timeline(doc, ctx, tmp_path, encoder=ENC)
    info = ffmpeg.probe_json(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (v["width"], v["height"], v["r_frame_rate"]) == (720, 1280, "30/1")
    assert _frames(out) == 285  # 9.5 s at 30 fps, no dropped or doubled frames at the joins
    assert float(v["duration"]) == pytest.approx(9.5, abs=0.02) and float(a["duration"]) == pytest.approx(9.5, abs=0.03)
    assert a["sample_rate"] == "48000" and a["channels"] == 2
    assert (tmp_path / "captions.ass").exists() and (tmp_path / "graph.txt").exists()
