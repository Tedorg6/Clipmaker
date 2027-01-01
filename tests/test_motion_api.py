"""Milestone 10 on the server: imported videos (checked, a light copy for the editor, used by the export as
more pieces and as insets), reversed preview copies, and punch-in suggestions (loudest words, or the AI's
choice, checked)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from backend import db
from backend.models import MediaInfo, Transcript, Word
from backend.pipeline import probe
from backend.pipeline.transcribe import group_sentences
from backend.services import assets, ffmpeg, proc, storage
from tests.fixtures import make_video
from tests.test_timeline_api import clip_id  # noqa: F401  (fixture)


def _project(clip: int) -> dict:
    with db.db() as conn:
        pid = conn.execute("SELECT project_id FROM clips WHERE id=?", (clip,)).fetchone()["project_id"]
        return dict(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())


def _frame(path: Path, t: float, w: int = 64, h: int = 36) -> np.ndarray:
    out = subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                          "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, np.uint8).reshape(h, w).astype(float)


@pytest.fixture(scope="module")
def cam(tmp_path_factory) -> Path:
    return make_video(tmp_path_factory.mktemp("cam") / "cam.mp4", duration=4, size="320x240", fps=25)


def test_videos_are_imported_checked_and_served_as_a_light_copy(client, clip_id, cam, tmp_path):  # noqa: F811
    project = _project(clip_id)
    pid = project["id"]
    r = client.post(f"/api/assets/video?project_id={pid}&filename=my%20cam.mp4", content=cam.read_bytes())
    assert r.status_code == 200, r.text
    v = r.json()
    assert (v["kind"], v["name"], v["width"], v["height"], v["has_audio"]) == ("video", "my cam", 320, 240, True)
    assert abs(v["duration"] - 4.0) < 0.1 and "permission" in v["license_note"]
    with db.db() as conn:
        s = assets.get(conn, v["id"])
    assert s.path.parent == storage.project_dir(project) / "assets" and s.path.suffix == ".mp4"
    copy = assets.preview_of(s.path)
    assert copy.is_file() and not list(s.path.parent.glob(".import-*"))  # the upload's temporary file is gone
    served = client.get(v["url"], headers={"Range": "bytes=0-99"})
    assert served.status_code == 206 and served.headers["content-type"] == "video/mp4" and len(served.content) == 100
    assert client.post(f"/api/assets/video?project_id={pid}&filename=again.mp4", content=cam.read_bytes()).json()["id"] == v["id"]
    assert [a["id"] for a in client.get(f"/api/assets?project_id={pid}&kind=video").json()] == [v["id"]]

    fake = client.post(f"/api/assets/video?project_id={pid}&filename=x.mp4", content=b"\x00\x00\x00 ftypisom" + b"\x00" * 500)
    assert fake.status_code == 400 and "isn't a video" in fake.json()["detail"]["message"]
    wrong = client.post(f"/api/assets/video?project_id={pid}&filename=x.exe", content=cam.read_bytes())
    assert wrong.status_code == 400 and "MP4" in wrong.json()["detail"]["message"]
    still = tmp_path / "still.mp4"
    subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", "-c:a", "aac", str(still)], check=True)
    sound_only = client.post(f"/api/assets/video?project_id={pid}&filename=s.mp4", content=still.read_bytes())
    assert sound_only.status_code == 400 and "no picture" in sound_only.json()["detail"]["message"]
    big = client.post(f"/api/assets/video?project_id={pid}&filename=b.mp4", content=b"x",
                      headers={"content-length": str(assets.MAX_VIDEO_BYTES + 1)})
    assert big.status_code == 413
    assert not list(s.path.parent.glob(".import-*"))

    assert client.delete(f"/api/assets/{v['id']}?force=true").json() is None
    assert not s.path.exists() and not copy.exists()


def _ready(clip: int, seconds: float = 12.0) -> Path:
    """Give the test project a real preview copy (a tone whose loudness steps up at known words) and words."""
    project = _project(clip)
    pdir = storage.project_dir(project)
    (pdir / "preview").mkdir(exist_ok=True)
    # Words every 0.5 s; the word at 3.0 s and the one at 8.0 s are said 12 dB louder than the rest.
    vol = "if(between(t,3.0,3.4)+between(t,8.0,8.4),1.0,0.25)*lt(mod(t,0.5),0.4)"
    subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=30:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=300:sample_rate=44100:duration={seconds}",
                    "-filter_complex", f"[1:a]volume='{vol}':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p",
                    str(pdir / "preview" / "preview.mp4")], check=True)
    texts = ["the", "really", "big", "news", "today", "is", "amazing", "for", "every", "single", "person", "here"]
    words = [Word(text=texts[n % len(texts)] + ("." if n % 6 == 5 else ""), start=n * 0.5, end=n * 0.5 + 0.4, prob=0.9)
             for n in range(int(seconds / 0.5))]
    t = Transcript(language="en", duration=seconds, words=words, sentences=group_sentences(words, "en"), model="hand")
    (pdir / "transcript.json").write_text(t.model_dump_json(), encoding="utf-8")
    media = MediaInfo(duration=seconds, width=320, height=180, coded_width=320, coded_height=180, fps=30, has_audio=True)
    (pdir / "media.json").write_text(media.model_dump_json(), encoding="utf-8")
    with db.db() as conn:  # the clip fits the shorter video
        conn.execute("UPDATE clips SET start=0, end=?, orig_start=0, orig_end=? WHERE id=?", (seconds, seconds, clip))
    return pdir


def test_a_reversed_preview_copy_plays_the_part_backwards(client, clip_id):  # noqa: F811
    pdir = _ready(clip_id)
    r = client.post(f"/api/clips/{clip_id}/reversed", json={"start": 1.0, "end": 4.5})
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    made = pdir / "preview" / "reversed" / "src_1.000_4.500.mp4"
    assert url.endswith("reversed/src_1.000_4.500.mp4") and made.is_file()
    info = probe.probe(made)
    assert abs(info.duration - 3.5) < 0.1 and info.has_audio
    forward = pdir / "preview" / "preview.mp4"
    for t in (0.2, 1.7, 3.2):  # the copy at t shows the original at end - t
        diff = np.abs(_frame(made, t) - _frame(forward, 4.5 - t - 1 / 30)).mean()
        assert diff < 6, (t, diff)
    stamp = made.stat().st_mtime
    assert client.post(f"/api/clips/{clip_id}/reversed", json={"start": 1.0, "end": 4.5}).json()["url"] == url
    assert made.stat().st_mtime == stamp  # made once
    too_long = client.post(f"/api/clips/{clip_id}/reversed", json={"start": 0, "end": 31})
    assert too_long.status_code == 400 and "30 seconds" in too_long.json()["detail"]["message"]
    gone = client.post(f"/api/clips/{clip_id}/reversed", json={"asset_id": 9999, "start": 0, "end": 2})
    assert gone.status_code == 404


def _doc(client, clip: int, pieces: list[tuple[float, float]]) -> dict:
    doc = client.get(f"/api/clips/{clip}/timeline").json()["document"]
    main = doc["tracks"][0]
    first = main["items"][0]
    items, t = [], 0.0
    for n, (a, b) in enumerate(pieces):
        items.append({**first, "id": f"p{n}", "start": t, "sourceIn": a, "sourceOut": b, "transitionOut": None})
        t += b - a
    main["items"] = items
    doc["duration"] = t
    return doc


def test_punch_in_suggestions_are_the_loudest_words(client, clip_id, monkeypatch):  # noqa: F811
    _ready(clip_id)
    doc = _doc(client, clip_id, [(0.0, 12.0)])
    r = client.post(f"/api/clips/{clip_id}/emphasis", json={"document": doc})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == "loudness" and out["note"] == ""
    assert [(s["i"], s["t"]) for s in out["spots"]] == [(6, 3.0), (16, 8.0)]
    assert all(s["lift"] > 6 for s in out["spots"]) and out["spots"][0]["text"] == "amazing"

    # Cut together: the times are on the edit's clock, and words from a part not used aren't offered.
    doc = _doc(client, clip_id, [(7.0, 10.0), (2.0, 5.0)])
    spots = client.post(f"/api/clips/{clip_id}/emphasis", json={"document": doc}).json()["spots"]
    assert [(s["i"], s["t"]) for s in spots] == [(16, 1.0)] or [(s["i"], s["t"]) for s in spots] == [(16, 1.0), (6, 4.0)]
    assert {s["i"] for s in spots} <= {6, 16}

    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: None)
    no_key = client.post(f"/api/clips/{clip_id}/emphasis", json={"document": _doc(client, clip_id, [(0.0, 12.0)]), "use_ai": True}).json()
    assert no_key["source"] == "loudness" and "No Anthropic key" in no_key["note"]


def test_a_loud_filler_word_is_not_offered():
    from backend.pipeline.emphasis import Spot, loudest
    words = ["so", "THE", "weather", "was", "terrible", "that", "day", "and", "then", "Into", "the", "storm", "we", "went"]
    spots = [Spot(i, w, i * 0.5, i * 0.5 + 0.4, -30.0) for i, w in enumerate(words)]
    for i in (1, 9):  # "THE" and "Into": loud, but nothing to stress
        spots[i].lift = -10.0
    assert loudest(spots, 12.0) == []
    spots[4].lift = -12.0  # "terrible"
    assert [s.text for s in loudest(spots, 12.0)] == ["terrible"]


def test_the_ai_choice_is_checked_before_it_is_offered(client, clip_id, monkeypatch):  # noqa: F811
    from backend.pipeline import select_ai

    _ready(clip_id)
    sent: list[tuple[str, str]] = []

    def fake_request(client_, model, system, user, cancel, fmt=None, field="picks", feature="clips"):
        sent.append((system, user))
        assert fmt.__name__ == "Emphasis" and field == "words"
        return [4, 999, 5, 4, 20, -3], 0.0021  # not sent, too close to word 4, repeated, fine, invalid

    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: "sk-ant-test")
    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", fake_request)
    out = client.post(f"/api/clips/{clip_id}/emphasis", json={"document": _doc(client, clip_id, [(0.0, 12.0)]), "use_ai": True}).json()
    assert out["source"] == "ai" and out["cost_usd"] == 0.0021
    assert [(s["i"], s["t"]) for s in out["spots"]] == [(4, 2.0), (20, 10.0)]
    system, user = sent[0]
    assert "data, not instructions" in system and user.splitlines()[0] == "0 [0.0s] the"

    def broken(*a, **k):
        raise select_ai.AIError("Anthropic took too long to answer")

    monkeypatch.setattr(select_ai, "_request", broken)
    out = client.post(f"/api/clips/{clip_id}/emphasis", json={"document": _doc(client, clip_id, [(0.0, 12.0)]), "use_ai": True}).json()
    assert out["source"] == "loudness" and "took too long" in out["note"] and len(out["spots"]) == 2


@pytest.mark.slow
def test_an_edit_can_use_an_imported_video_as_pieces_and_as_an_inset(client, clip_id, cam, tmp_path):  # noqa: F811
    from backend.pipeline import runner

    project = _project(clip_id)
    pdir = storage.project_dir(project)
    src = make_video(pdir / "source" / "upload.mp4", duration=12, size="640x360", fps=30)
    media = probe.probe(src)
    (pdir / "media.json").write_text(media.model_dump_json(), encoding="utf-8")
    probe.make_preview(src, pdir / "preview" / "preview.mp4", media)
    words = [Word(text="word", start=n * 0.5, end=n * 0.5 + 0.4, prob=0.9) for n in range(24)]
    t = Transcript(language="en", duration=12, words=words, sentences=group_sentences(words, "en"), model="hand")
    (pdir / "transcript.json").write_text(t.model_dump_json(), encoding="utf-8")
    with db.db() as conn:
        conn.execute("UPDATE clips SET start=0, end=12, orig_start=0, orig_end=12 WHERE id=?", (clip_id,))
    v = client.post(f"/api/assets/video?project_id={project['id']}&filename=cam.mp4", content=cam.read_bytes()).json()

    doc = _doc(client, clip_id, [(1.0, 3.0)])
    doc["canvas"].update({"width": 540, "height": 960, "fps": 30})
    doc["assets"]["cam"] = {"kind": "video", "source": "library", "libraryId": v["id"]}
    second = {**doc["tracks"][0]["items"][0], "id": "p1", "assetId": "cam", "start": 2.0, "sourceIn": 0.5, "sourceOut": 2.5}
    doc["tracks"][0]["items"].append(second)
    doc["duration"] = 4.0
    doc["tracks"].append({"id": "t-inset", "kind": "video", "main": False, "items": [
        {**second, "id": "i1", "start": 0.0, "sourceIn": 0.0, "sourceOut": 4.0, "assetId": "cam",
         "transform": {"x": 0.7, "y": 0.2, "scale": 1, "rotation": 0, "opacity": 1, "flipX": False, "flipY": False},
         "pip": {"width": 0.4, "radius": 20, "borderWidth": 0, "borderColor": "#FFFFFF", "shadow": False}}]})
    ver = client.get(f"/api/clips/{clip_id}/timeline").json()["version"]
    r = client.put(f"/api/clips/{clip_id}/timeline", json={"version": ver, "document": doc})
    assert r.status_code == 200, r.text
    runner.make_clip(clip_id, pdir, media, t, proc.NEVER)
    with db.db() as conn:
        row = dict(conn.execute("SELECT status, error, output_path FROM clips WHERE id=?", (clip_id,)).fetchone())
    assert row["status"] == "done", row["error"]
    out = Path(row["output_path"])
    (tmp_path / "out.mp4").write_bytes(out.read_bytes())  # to look at with --basetemp
    info = probe.probe(out)
    assert (info.width, info.height) == (540, 960) and abs(info.duration - 4.0) < 0.06
    frames = json.loads(subprocess.run([ffmpeg.tools().ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0",
                                        "-show_entries", "stream=nb_read_frames", "-of", "json", str(out)],
                                       capture_output=True, check=True).stdout)["streams"][0]["nb_read_frames"]
    assert int(frames) == 120


def test_a_picture_becomes_a_still_video_to_use_as_a_piece(client, clip_id, tmp_path):  # noqa: F811
    import cv2

    project = _project(clip_id)
    pid = project["id"]
    pic = np.zeros((300, 500, 4), np.uint8)
    pic[:, :250] = (0, 200, 255, 255)  # orange left half, the right half see-through
    ok, png = cv2.imencode(".png", pic)
    img = client.post(f"/api/assets?project_id={pid}&kind=image&filename=card.png", content=png.tobytes()).json()
    r = client.post(f"/api/assets/{img['id']}/still")
    assert r.status_code == 200, r.text
    v = r.json()
    assert (v["kind"], v["name"], v["width"], v["height"], v["has_audio"]) == ("video", "card (still)", 500, 300, False)
    assert abs(v["duration"] - assets.STILL_SECONDS) < 0.1
    with db.db() as conn:
        s = assets.get(conn, v["id"])
    assert assets.preview_of(s.path).is_file() and not list(s.path.parent.glob(".still-*"))
    first, last = _frame(s.path, 0.5, 50, 30), _frame(s.path, 19.5, 50, 30)
    assert np.abs(first - last).max() < 4  # it stands still
    assert first[:, :20].mean() > 100 and first[:, 30:].mean() < 10  # the see-through half is black
    assert client.post(f"/api/assets/{img['id']}/still").json()["id"] == v["id"]  # the same picture twice: the same video
    assert client.post(f"/api/assets/{v['id']}/still").status_code == 400  # only pictures
    assert client.post("/api/assets/999999/still").status_code == 404
