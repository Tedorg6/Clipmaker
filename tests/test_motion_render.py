"""Real renders of milestone 10's export: freeze, reverse, pitch, hand-placed layouts, backgrounds, moving
pieces and inset videos. Each comes out at exactly its length, with its sound as long as its picture."""

import subprocess
from pathlib import Path

import numpy as np
import pytest

from backend import db
from backend.models import CropKey, CropPlan, CropSegment
from backend.pipeline import probe, render
from backend.pipeline.framing import crop_size
from backend.services import ffmpeg
from backend.timeline import compiler, upgrade
from tests.fixtures import make_transcript, make_video

pytestmark = pytest.mark.slow

ENC = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "16"]
W, H = 360, 640


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    db.migrate()
    d = tmp_path_factory.mktemp("motion-render")
    src = make_video(d / "talk.mp4", duration=20, size="1280x720")
    cam = make_video(d / "cam.mp4", duration=10, size="640x480")
    pic = d / "bg.png"
    ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", "mandelbrot=size=400x300", "-frames:v", "1", str(pic)])
    return {"src": src, "cam": cam, "pic": pic, "info": {"src": probe.probe(src), "cam": probe.probe(cam)}}


def _render(media, tmp: Path, items: list, tracks: list = (), canvas: dict | None = None, still: bool = False) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    def plan(it: dict) -> CropPlan:
        info = media["info"][it.get("assetId", "src")]
        cw, ch = crop_size(info.width, info.height, W, H)
        keys = [CropKey(t=0, x=info.width * 0.39, y=info.height / 2)] + ([] if still else [CropKey(t=1.5, x=info.width * 0.62, y=info.height / 2)])
        seg = CropSegment(start=0, end=30, layout="track", keys=keys)
        return CropPlan(src_w=info.width, src_h=info.height, crop_w=cw, crop_h=ch,
                        segments=[seg if it.get("layout", {}).get("mode") != "fit" else CropSegment(start=0, end=30, layout="fit")])

    plans = {it["id"]: plan(it) for it in items}
    doc = upgrade.load({
        "schemaVersion": 2, "canvas": {"width": W, "height": H, "fps": 30, **(canvas or {})},
        "assets": {"src": {"kind": "video", "source": "project"}, "cam": {"kind": "video", "source": "library", "libraryId": 5},
                   "pic": {"kind": "image", "source": "library", "libraryId": 6}},
        "tracks": [{"id": "t-main", "kind": "video", "main": True, "items": items}, *tracks]})
    ctx = compiler.Context(files={k: media[k] for k in ("src", "cam", "pic")}, media=media["info"], plans=plans,
                           transcript=make_transcript(20), ffmpeg_major=compiler.ffmpeg_major(ffmpeg.tools().version),
                           tonemap=probe.tonemap_filter(), image_sizes={"pic": (400, 300)})
    out = render.render_timeline(doc, ctx, tmp, encoder=ENC)
    s = {x["codec_type"]: x for x in ffmpeg.probe_json(out)["streams"]}
    assert int(s["video"]["nb_frames"]) == round(doc.duration * 30)
    assert float(s["audio"]["duration"]) == pytest.approx(doc.duration, abs=0.03)  # the sound isn't cut short
    return out


def _gray(path: Path, ss: float | None = None, frames: int | None = None, vf: str = "", size=(90, 160)) -> np.ndarray:
    args = [ffmpeg.tools().ffmpeg, "-v", "error", *(["-ss", f"{ss:.3f}"] if ss is not None else []), "-i", str(path),
            *(["-frames:v", str(frames)] if frames else []), "-vf", f"{vf + ',' if vf else ''}scale={size[0]}:{size[1]},format=gray",
            "-f", "rawvideo", "-"]
    raw = subprocess.run(args, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0]).astype(np.float64)


def _pcm(path: Path, ss: float, t: float) -> np.ndarray:
    raw = subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-ss", f"{ss}", "-t", f"{t}", "-i", str(path), "-ac", "1",
                          "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def test_reverse_plays_the_piece_backwards(media, tmp_path):
    piece = {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 3, "sourceOut": 7.5}  # 4.5 s: three parts of 2 s or less
    fwd = _render(media, tmp_path / "f", [piece])
    back = _render(media, tmp_path / "b", [{**piece, "reverse": True}])
    a, b = _gray(back), _gray(fwd, vf="reverse")
    assert a.shape == b.shape
    diff = np.abs(a - b).mean(axis=(1, 2))
    assert diff.max() < 4, f"frames differ most at {int(diff.argmax())}: {diff.max():.1f}"
    # and the sound runs backwards too: the forward render's opening matches the reversed one's ending
    fa, ba = _pcm(fwd, 0.2, 0.5), _pcm(back, 4.5 - 0.7, 0.5)[::-1]
    n = min(len(fa), len(ba))
    assert np.corrcoef(fa[:n], ba[:n])[0, 1] > 0.9


def test_freeze_holds_one_silent_frame(media, tmp_path):
    out = _render(media, tmp_path, [
        {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 4},
        {"id": "v2", "assetId": "src", "start": 2, "sourceIn": 4, "sourceOut": 5.5, "freeze": True}], still=True)
    held = _gray(out, ss=2.0)
    assert len(held) >= 44
    assert np.abs(held - held[0]).max() < 3  # one picture throughout
    assert np.abs(held[0] - _gray(out, ss=1.966, frames=1)[0]).mean() < 6  # the frame where the piece before it left off
    assert np.abs(_pcm(out, 2.2, 1.0)).max() < 1e-3 and np.abs(_pcm(out, 0.5, 1.0)).max() > 0.01


def test_pitch_follows_speed_when_asked(media, tmp_path):
    out = _render(media, tmp_path, [
        {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 5, "speed": 1.5},
        {"id": "v2", "assetId": "src", "start": 2, "sourceIn": 6, "sourceOut": 9, "speed": 1.5, "keepPitch": False}])

    def tone(seg: np.ndarray) -> float:
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        return float(np.fft.rfftfreq(len(seg), 1 / 48000)[spec.argmax()])

    assert tone(_pcm(out, 0.4, 1.2)) == pytest.approx(220, abs=3)  # the source's 220 Hz kept
    assert tone(_pcm(out, 2.4, 1.2)) == pytest.approx(330, abs=4)  # up with the speed, like a tape


def test_layouts_backgrounds_motion_and_insets(media, tmp_path):
    regions = [{"x": 0.02, "y": 0.03, "w": 0.28, "h": 0.2}, {"x": 0.3, "y": 0.2, "w": 0.4, "h": 0.6}]
    out = _render(media, tmp_path, [
        {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 3.5, "layout": {"mode": "fit"}},
        {"id": "v2", "assetId": "src", "start": 1.5, "sourceIn": 5, "sourceOut": 6.5, "layout": {"mode": "split", "split": 0.35, "regions": regions}},
        {"id": "v3", "assetId": "src", "start": 3, "sourceIn": 8, "sourceOut": 9.5, "layout": {"mode": "side", "regions": regions}},
        {"id": "v4", "assetId": "src", "start": 4.5, "sourceIn": 10, "sourceOut": 12,
         "transform": {"scale": 0.6, "rotation": 10, "flipX": True}, "keyframes": {"opacity": [{"t": 0, "v": 1}, {"t": 2, "v": 0.2}]}},
    ], tracks=[
        {"id": "t-pip", "kind": "video", "items": [
            {"id": "p1", "assetId": "cam", "start": 0.5, "sourceIn": 1, "sourceOut": 4, "transform": {"x": 0.7, "y": 0.2},
             "pip": {"width": 0.4, "radius": 24, "borderWidth": 5, "borderColor": "#FFD60A"},
             "keyframes": {"scale": [{"t": 0, "v": 0.5, "ease": "bounce"}, {"t": 1, "v": 1}]}}]},
        {"id": "t-music", "kind": "audio", "items": [{"id": "m1", "assetId": "cam", "start": 1, "sourceIn": 0, "sourceOut": 2}]},
    ], canvas={"background": {"type": "gradient", "color": "#1E3A8A", "color2": "#F472B6"}})
    fit = _gray(out, ss=0.1, frames=1)[0]
    assert fit[:10].mean() < fit[-10:].mean()  # the gradient behind Fit: dark blue on top, pink at the bottom
    # The inset at full size: 144 x 108 around (252, 128); its yellow border (grey ~203) 2 px inside the top edge.
    inset = _gray(out, ss=2.0, frames=1, size=(W, H))[0]
    assert abs(inset[76, 252] - 203) < 25 and abs(inset[128, 252] - inset[100, 252]) < 120


def test_picture_background(media, tmp_path):
    out = _render(media, tmp_path, [{"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 3, "layout": {"mode": "fit"}}],
                  canvas={"background": {"type": "image", "assetId": "pic"}})
    top = _gray(out, ss=0.1, frames=1)[0][:30]
    assert top.std() > 5  # the picture, not a flat colour


@pytest.mark.parametrize("extra", ["", "opacity", "flip"])
def test_keyed_scale_and_turn_follow_time(media, tmp_path, extra):
    # Grows from half size to 0.8 over 1.6 s while it turns, then holds: the later frame is bigger. Keyed
    # opacity (sent to its filter as the frames pass) or a flip must not change that.
    piece = {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 5, "layout": {"mode": "full"},
             "transform": {"scale": 0.8, "rotation": 6, "flipX": extra == "flip"},
             "keyframes": {"scale": [{"t": 0, "v": 0.5}, {"t": 1.6, "v": 0.8}], "rotation": [{"t": 0, "v": -8}, {"t": 1.6, "v": 6}],
                           **({"opacity": [{"t": 0, "v": 0.6}, {"t": 1.2, "v": 1}]} if extra == "opacity" else {})}}
    out = _render(media, tmp_path, [piece], canvas={"background": {"type": "color", "color": "#000000"}})

    def width(ss: float) -> float:
        g = _gray(out, ss=ss, frames=1, size=(W, H))[0]
        cols = np.where(g[H // 2] > 12)[0]
        return (cols[-1] - cols[0] + 1) / W

    assert width(0.05) == pytest.approx(0.5 / np.cos(np.radians(8)), abs=0.04)
    assert width(2.5) == pytest.approx(0.8 / np.cos(np.radians(6)), abs=0.04)


def test_held_backwards_and_imported_pieces_in_a_row(media, tmp_path):
    # Every piece keeps its full length when they follow each other (_render checks the frame count).
    items, at = [], 0.0
    for k, (src, a, b, extra) in enumerate([("src", 4, 5.5, {}), ("src", 6, 7.2, {"freeze": True}), ("src", 8, 10, {"reverse": True}),
                                            ("cam", 2, 3.5, {})]):
        items.append({"id": f"v{k + 1}", "assetId": src, "start": at, "sourceIn": a, "sourceOut": b, **extra})
        at += b - a
    _render(media, tmp_path / "track", items)
    # Whole picture (an overlay over the background): a held frame used to come out of it as no frames at all.
    items, at = [], 0.0
    for k, (src, a, b, extra) in enumerate([("src", 4, 5.5, {}), ("src", 6, 7.2, {"freeze": True}), ("src", 8, 10, {"reverse": True}),
                                            ("cam", 2, 3.5, {})]):
        items.append({"id": f"v{k + 1}", "assetId": src, "start": at, "sourceIn": a, "sourceOut": b, "layout": {"mode": "fit"}, **extra})
        at += b - a
    _render(media, tmp_path / "fit", items, canvas={"background": {"type": "color", "color": "#2A2A2A"}})


def test_a_turn_leaves_no_trace_of_earlier_frames(media, tmp_path):
    # Turns from -20 to 15 degrees and stops: once still it looks exactly like a piece that never turned.
    still = {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": 5, "layout": {"mode": "full"},
             "transform": {"scale": 0.6, "rotation": 15, "opacity": 0.9}}
    turning = {**still, "keyframes": {"rotation": [{"t": 0, "v": -20}, {"t": 1, "v": 15}], "opacity": [{"t": 0, "v": 0.5}, {"t": 1, "v": 0.9}]}}
    canvas = {"background": {"type": "color", "color": "#000000"}}
    a = _gray(_render(media, tmp_path / "turning", [turning], canvas=canvas), ss=2.5, frames=1, size=(W, H))[0]
    b = _gray(_render(media, tmp_path / "still", [still], canvas=canvas), ss=2.5, frames=1, size=(W, H))[0]
    assert (np.abs(a - b) > 24).mean() < 0.002
