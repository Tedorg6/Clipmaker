"""What the editor relies on: words around a clip, caption fixes, framing previews, drafts, the original
settings, and saving one clip without redoing the others."""

import json
from pathlib import Path

import pytest

from backend import db
from backend.models import Transcript
from backend.pipeline import captions, framing, runner
from backend.services import storage
from tests.fixtures import make_video

pytestmark = pytest.mark.slow


def _run_queued_jobs():
    while (job := runner.claim(("process", "more", "render"))) is not None:
        runner.run_job(job)


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from backend.main import create_app

    with TestClient(create_app(port=None, extra_hosts=("testserver",))) as c:
        yield c


@pytest.fixture(scope="module")
def finished(client, tmp_path_factory):
    """One finished project (two clips) shared by the tests below; each test reads the clips afresh."""
    from backend.pipeline import transcribe
    from tests.fixtures import make_transcript

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(transcribe, "transcribe", lambda audio, model, language=None, duration=0.0, cancel=None, on_progress=None: make_transcript(duration))
        mp.setattr(transcribe, "release_model", lambda: None)
        src = make_video(tmp_path_factory.mktemp("editor") / "edit-me.mp4", duration=90)
        r = client.post(f"/api/projects/upload?filename={src.name}&options={json.dumps({'count': 2, 'caption_style': 'clean'})}",
                        content=src.read_bytes())
        assert r.status_code == 200, r.text
        _run_queued_jobs()
    p = client.get(f"/api/projects/{r.json()['id']}").json()
    assert p["status"] == "done" and len(p["clips"]) == 2, p.get("error")
    with db.db() as conn:
        row = dict(conn.execute("SELECT * FROM projects WHERE id=?", (p["id"],)).fetchone())
    pdir = storage.project_dir(row)
    transcript = Transcript.model_validate_json((pdir / "transcript.json").read_text())
    return p["id"], pdir, transcript


def _project(client, pid: int) -> dict:
    return client.get(f"/api/projects/{pid}").json()


def test_timeline_pictures_and_waveform(client, finished):
    p = _project(client, finished[0])
    strip = client.get(p["strip_url"])
    assert strip.status_code == 200
    info = strip.json()
    assert info["interval"] == 1.0 and 85 <= info["count"] <= 91
    assert len(info["sheets"]) == 1  # 10 x 10 pictures per sheet
    sheet = client.get(p["strip_url"].split("strip.json")[0] + info["sheets"][0])
    assert sheet.status_code == 200 and sheet.headers["content-type"] == "image/jpeg"
    assert client.get(p["waveform_url"]).status_code == 200
    assert client.get(p["thumb_url"]).status_code == 200


def test_words_around_a_clip(client, finished):
    pid, _, transcript = finished
    p = _project(client, pid)
    r = client.get(f"/api/projects/{p['id']}/words?start=20&end=40")
    assert r.status_code == 200
    data = r.json()
    assert data["words"], "words in that stretch"
    for w in data["words"]:
        assert w["end"] > 20 and w["start"] < 40
        assert transcript.words[w["i"]].text == w["text"]  # the index is the place in the whole transcript
    assert all(20 - 10 < s < 40 for s in data["sentence_starts"])
    # At most 20 minutes at a time
    assert client.get(f"/api/projects/{p['id']}/words?start=0&end=99999").status_code == 200


def test_fixing_and_hiding_caption_words(client, finished):
    pid, _, transcript = finished
    p = _project(client, pid)
    clip = p["clips"][0]
    words = [i for i, w in enumerate(transcript.words) if clip["start"] <= (w.start + w.end) / 2 <= clip["end"]]
    fix, hide = words[1], words[2]
    body = {"start": clip["start"], "end": clip["end"], "shape": "9:16", "caption_style": clip["caption_style"],
            "caption_words": {str(fix): "Fixed", str(hide): ""}}
    lay = client.post(f"/api/clips/{clip['id']}/caption-layout", json=body).json()
    assert lay["texts"][str(fix)] == "Fixed"
    assert str(hide) not in lay["texts"]
    assert all(hide not in line["words"] for g in lay["groups"] for line in g["lines"])
    # The fix keeps the word's timing.
    times = {i: (s, e) for g in lay["groups"] for i, s, e in g["word_times"]}
    w = transcript.words[fix]
    assert times[fix] == pytest.approx((w.start - clip["start"], w.end - clip["start"]), abs=0.01)

    r = client.patch(f"/api/clips/{clip['id']}", json={"caption_words": {str(fix): "Fixed", str(hide): ""}})
    assert r.status_code == 200
    assert r.json()["caption_words"] == {str(fix): "Fixed", str(hide): ""}


def test_saving_one_clip_leaves_the_others_alone(client, finished):
    pid, _, transcript = finished
    p = _project(client, pid)
    first, second = p["clips"]
    with db.db() as conn:
        other_out = Path(conn.execute("SELECT output_path FROM clips WHERE id=?", (second["id"],)).fetchone()[0])
    other_mtime = other_out.stat().st_mtime_ns

    words = [i for i, w in enumerate(transcript.words) if first["start"] <= (w.start + w.end) / 2 <= first["end"]]
    hide = words[len(words) // 2]
    new_start = round(first["start"] + 1.0, 3)
    edit = {"title": "My new title", "start": new_start, "end": first["end"], "shape": "1:1", "framing_mode": "fit",
            "caption_words": {str(hide): ""}, "draft": {"anything": 1}}
    assert client.patch(f"/api/clips/{first['id']}", json=edit).status_code == 200
    r = client.post(f"/api/clips/{first['id']}/render")
    assert r.status_code == 200 and r.json()["status"] in ("pending", "rendering") and r.json()["draft"] is None
    _run_queued_jobs()

    after = client.get(f"/api/clips/{first['id']}").json()
    assert after["status"] == "done" and after["version"] == first["version"] + 1
    assert after["title"] == "My new title" and after["shape"] == "1:1" and after["start"] == new_start
    assert after["crop_path"]["segments"][0]["layout"] == "fit"
    assert after["crop_path"]["clip_start"] == pytest.approx(new_start)
    srt = client.get(after["srt_url"]).text
    assert srt == captions.build_srt(transcript, new_start, first["end"], {str(hide): ""})  # the hidden word is left out
    assert srt != captions.build_srt(transcript, new_start, first["end"], {})
    assert other_out.stat().st_mtime_ns == other_mtime, "the other clip wasn't rendered again"
    # The first clip's original moment is still known, for "Reset to original".
    orig = client.get(f"/api/clips/{first['id']}/original").json()
    assert orig["start"] == first["orig_start"] and orig["end"] == first["orig_end"]
    assert orig["framing_mode"] == "auto" and orig["shape"] == "9:16" and orig["caption_style"]["preset"] == "clean"
    assert client.get(f"/api/clips/{first['id']}").json()["start"] == new_start, "asking for the original changes nothing"


def test_drafts_are_kept_and_cleared(client, finished):
    p = _project(client, finished[0])
    clip = p["clips"][1]
    draft = {"title": "half done", "start": clip["start"], "end": clip["end"]}
    assert client.patch(f"/api/clips/{clip['id']}", json={"draft": draft}).json()["draft"] == draft
    assert _project(client, p["id"])["clips"][1]["draft"] == draft
    assert client.patch(f"/api/clips/{clip['id']}", json={"clear_draft": True}).json()["draft"] is None


def test_framing_preview(client, finished):
    p = _project(client, finished[0])
    clip = p["clips"][0]
    for mode, layout in (("fit", "fit"), ("center", "track"), ("auto", "fit")):  # the test video has no faces
        r = client.post(f"/api/clips/{clip['id']}/framing-preview",
                        json={"start": 10.0, "end": 25.0, "shape": "9:16", "framing_mode": mode})
        assert r.status_code == 200, r.text
        plan = r.json()
        assert plan["clip_start"] == 10.0 and plan["segments"][0]["layout"] == layout
    manual = client.post(f"/api/clips/{clip['id']}/framing-preview",
                         json={"start": 10.0, "end": 25.0, "shape": "9:16", "framing_mode": "manual", "manual_crop": {"x": 0.9, "y": 0.5}}).json()
    key = manual["segments"][0]["keys"][0]
    assert key["x"] == manual["src_w"] - manual["crop_w"] / 2  # pushed in so the box stays inside the picture
    # A very short piece (left between two cut fillers) is framed like any other; an empty one is refused.
    short = client.post(f"/api/clips/{clip['id']}/framing-preview",
                        json={"start": 10.0, "end": 10.2, "shape": "9:16", "framing_mode": "auto"})
    assert short.status_code == 200, short.text
    assert short.json()["clip_start"] == 10.0 and short.json()["segments"][-1]["end"] == pytest.approx(0.2)
    assert client.post(f"/api/clips/{clip['id']}/framing-preview",
                       json={"start": 10.0, "end": 10.0, "shape": "9:16", "framing_mode": "auto"}).status_code == 422


def test_face_search_reuse_matches_a_fresh_search(tmp_path):
    video = make_video(tmp_path / "faces.mp4", duration=12, size="640x360", audio=False)
    framing._cache.clear()
    direct = framing.detect_faces(video, 2.05, 7.33, 640, 360)
    reused = framing.faces_between(video, 2.05, 7.33, 640, 360, pad=3, limit=12)
    assert direct is not None and reused is not None
    assert direct.times == reused.times and direct.times[0] == pytest.approx(0.15)  # samples sit on a fixed grid
    again = framing.faces_between(video, 3.0, 6.0, 640, 360, pad=3, limit=12)  # answered from the earlier search
    assert again.times[0] == 0.0 and len(framing._cache) == 1


def test_box_captions_are_one_box_per_caption():
    from tests.fixtures import make_transcript

    t = make_transcript(30)
    style = captions.default_style("box")
    lay = captions.layout(t, 2, 20, 1080, 1920, style, {})
    ass = captions.build_ass(lay, style)
    boxes = [line for line in ass.splitlines() if line.startswith("Dialogue: 0,") and ",Box," in line]
    words = [line for line in ass.splitlines() if line.startswith("Dialogue: 1,") and ",Main," in line]
    assert len(boxes) == len(lay.groups)
    assert all("\\1c" not in b for b in boxes)  # the box text has no colour changes, so it is one piece
    assert len(words) >= sum(len(g.word_times) for g in lay.groups) - 2
