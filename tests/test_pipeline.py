"""The whole pipeline on generated videos: upload -> prepare -> (hand-written) transcript -> pick -> frame
-> captions -> render. The listening model is replaced by a fixed transcript so this runs offline.
"""

import io
import json
import zipfile
from pathlib import Path

import pytest

from backend import config, db
from backend.models import Transcript
from backend.pipeline import probe, runner, transcribe
from backend.services import ffmpeg, storage
from tests.fixtures import make_transcript, make_video

pytestmark = pytest.mark.slow


def _run_queued_jobs():
    while (job := runner.claim(("process", "more", "render"))) is not None:
        runner.run_job(job)


def _upload(client, path: Path, options: dict | None = None) -> dict:
    r = client.post(f"/api/projects/upload?filename={path.name}&options={json.dumps(options or {})}", content=path.read_bytes())
    assert r.status_code == 200, r.text
    return r.json()


def _stream_info(path: Path) -> dict:
    data = ffmpeg.probe_json(path)
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    return {"w": v["width"], "h": v["height"], "vcodec": v["codec_name"], "pix": v["pix_fmt"],
            "acodec": a and a["codec_name"], "rate": a and int(a["sample_rate"]), "duration": float(data["format"]["duration"])}


def test_upload_to_finished_clips(client, tmp_path, fake_listening):
    src = make_video(tmp_path / "talk.mp4", duration=100, loud_at=(40, 43))
    project = _upload(client, src, {"length": "auto", "count": 3, "shape": "9:16", "caption_style": "bold"})
    assert project["status"] == "queued"
    _run_queued_jobs()

    p = client.get(f"/api/projects/{project['id']}").json()
    assert p["status"] == "done", p.get("error")
    assert fake_listening, "the listening step ran"
    clips = p["clips"]
    assert 1 <= len(clips) <= 3
    with db.db() as conn:
        row = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project["id"],)).fetchone())
        outputs = {r["id"]: Path(r["output_path"]) for r in conn.execute("SELECT id, output_path FROM clips WHERE project_id=?", (project["id"],))}
    pdir = storage.project_dir(row)
    transcript = Transcript.model_validate_json((pdir / "transcript.json").read_text())
    words = transcript.words
    lo, hi = config.LENGTHS["auto"]
    for c in clips:
        assert c["status"] == "done"
        out = outputs[c["id"]]
        assert out.exists() and out.with_suffix(".srt").exists() and out.with_suffix(".jpg").exists()
        info = _stream_info(out)
        assert (info["w"], info["h"]) == (1080, 1920)
        assert info["vcodec"] == "h264" and info["pix"] == "yuv420p"
        assert info["acodec"] == "aac" and info["rate"] == 48000
        assert lo - 1.5 <= info["duration"] <= hi + 2.5
        assert abs(info["duration"] - (c["end"] - c["start"])) < 0.2
        # Never cut inside a word.
        for w in words:
            assert not (w.start < c["start"] < w.end), f"clip starts inside '{w.text}'"
            assert not (w.start < c["end"] < w.end), f"clip ends inside '{w.text}'"
        # The sponsor read is never picked.
        text = " ".join(w.text for w in words if c["start"] <= (w.start + w.end) / 2 <= c["end"])
        assert "sponsored" not in text
        assert c["title"] and c["reason"]
        r = client.get(c["download_url"])
        assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
        assert "attachment" in r.headers["content-disposition"]

    # Clips don't overlap by more than 30%.
    spans = sorted((c["start"], c["end"]) for c in clips)
    for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
        assert max(0.0, a1 - b0) <= 0.3 * min(a1 - a0, b1 - b0) + 0.01

    # The Library shows each finished clip's poster, best first, and they are served.
    summary = next(x for x in client.get("/api/projects").json() if x["id"] == project["id"])
    by_rank = sorted(clips, key=lambda c: c["rank"])
    assert summary["clip_posters"] == [c["poster_url"] for c in by_rank]
    assert all(client.get(u).status_code == 200 for u in summary["clip_posters"])

    # Download all as a zip.
    r = client.get(f"/api/projects/{project['id']}/zip")
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sum(n.endswith(".mp4") for n in names) == len(clips)

    # The preview and waveform the editor uses exist and are served.
    assert client.get(p["preview_url"]).status_code == 200
    levels = json.loads((pdir / "preview" / "waveform.json").read_text())
    assert levels["step"] == probe.LEVEL_STEP and len(levels["peaks"]) > 1000


def test_resume_skips_finished_stages(client, tmp_path, fake_listening):
    src = make_video(tmp_path / "again.mp4", duration=70)
    project = _upload(client, src, {"count": 1})
    _run_queued_jobs()
    assert len(fake_listening) == 1
    # Ask to resume a finished project: nothing is redone.
    client.post(f"/api/projects/{project['id']}/resume")
    _run_queued_jobs()
    assert len(fake_listening) == 1
    assert client.get(f"/api/projects/{project['id']}").json()["status"] == "done"


def test_video_without_sound(client, tmp_path, fake_listening):
    src = make_video(tmp_path / "silent.mp4", duration=60, audio=False)
    project = _upload(client, src, {"count": 2, "shape": "1:1"})
    _run_queued_jobs()
    p = client.get(f"/api/projects/{project['id']}").json()
    assert p["status"] == "done", p.get("error")
    assert not fake_listening, "no listening for a video without sound"
    assert any(n["text"] == "This video has no sound, so I picked moments by looking at the picture." for n in p["notices"])
    assert p["clips"]
    with db.db() as conn:
        out = Path(conn.execute("SELECT output_path FROM clips WHERE project_id=?", (project["id"],)).fetchone()[0])
    info = _stream_info(out)
    assert (info["w"], info["h"]) == (1080, 1080)
    assert info["acodec"] == "aac"  # a silent track, so every app accepts it


def test_video_without_talking(client, tmp_path, monkeypatch):
    def hears_nothing(audio_path, model_name, language=None, duration=0.0, cancel=None, on_progress=None):
        return transcribe.build_transcript([], language="en", model=model_name, duration=duration)

    monkeypatch.setattr(transcribe, "transcribe", hears_nothing)
    monkeypatch.setattr(transcribe, "release_model", lambda: None)
    src = make_video(tmp_path / "music.mp4", duration=60)
    project = _upload(client, src, {"count": 1})
    _run_queued_jobs()
    p = client.get(f"/api/projects/{project['id']}").json()
    assert p["status"] == "done", p.get("error")
    assert p["no_speech"]
    assert any("talking" in n["text"] for n in p["notices"])
    assert p["clips"] and p["clips"][0]["status"] == "done"
    assert p["clips"][0]["caption_style"]["preset"] == "none"


def test_probe_portrait_video(tmp_path):
    src = make_video(tmp_path / "tall.mp4", duration=5, size="360x640")
    media = probe.probe(src)
    assert (media.width, media.height) == (360, 640)
    assert media.has_audio and media.fps == 30
