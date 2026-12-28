"""Milestone 12 exports: shapes, quality and frame rate, the queue with versions, estimates, live progress,
the quick preview (made by the real export, frame for frame the same as the export), cover pictures,
captions as .srt, Export all, stopping, and what happens to exports cut off by a restart."""

from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

import pytest

from backend import db
from backend.models import MediaInfo
from backend.pipeline import exports, probe, render, runner
from backend.services import ffmpeg, storage
from backend.timeline import store, upgrade
from tests.fixtures import make_transcript, make_video

STYLE = '{"preset": "bold", "text_color": "#FFFFFF", "highlight_color": "#FFD60A", "size": 1.0, "position": "low", "uppercase": false}'
LOSSLESS = ["-c:v", "libx264", "-qp", "0", "-preset", "ultrafast"]


@pytest.fixture(scope="module")
def project():
    """A finished project with a real 6 s video, words, and two clips (4 s and 3 s)."""
    db.migrate()
    now = db.now()
    with db.db() as conn:
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, created_at, updated_at)"
                               " VALUES('file','talk','done','{}',6,?,?)", (now, now)).lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
        cids = []
        for rank, (a, b) in enumerate(((0.5, 4.5), (1.0, 4.0)), start=1):
            cids.append(int(conn.execute(
                "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
                " caption_words, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,'9:16','fit',?,'{}','done',?,?)",
                (pid, rank, f"Clip number {rank}", a, b, a, b, STYLE, now, now)).lastrowid))
    (pdir / "source").mkdir(parents=True, exist_ok=True)
    src = make_video(pdir / "source" / "talk.mp4", duration=6, size="640x360", fps=30)
    (pdir / "media.json").write_text(probe.probe(src).model_dump_json(), encoding="utf-8")
    (pdir / "transcript.json").write_text(make_transcript(6, start_at=0.2).model_dump_json(), encoding="utf-8")
    return pid, pdir, cids


def _run(export_id: int) -> dict:
    """Run one queued export here, as the worker's lane would."""
    with db.db() as conn:
        row = dict(conn.execute("UPDATE exports SET status='running', started_at=? WHERE id=? RETURNING *",
                                (db.now(), export_id)).fetchone())
    exports.run(row)
    with db.db() as conn:
        return dict(conn.execute("SELECT * FROM exports WHERE id=?", (export_id,)).fetchone())


def _stream(path: Path) -> dict:
    r = subprocess.run([ffmpeg.tools().ffprobe, "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate",
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    s = json.loads(r.stdout)["streams"]
    return {x["codec_type"]: x for x in s}


def _framemd5(path: Path) -> list[str]:
    r = subprocess.run([ffmpeg.tools().ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path), "-map", "0:v",
                        "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
    return [line.split(",")[-1].strip() for line in r.stdout.splitlines() if not line.startswith("#")]


# --- shapes and sizes -------------------------------------------------------------------------------------


def test_shapes_sizes_frame_rates_and_encoders(monkeypatch):
    assert exports.preset_of(1080, 1920) == "vertical" and exports.preset_of(720, 1280) == "vertical"
    assert exports.preset_of(1080, 1350) == "portrait" and exports.preset_of(1000, 700) is None
    assert exports.scaled_to(1080, 1920, 720) == (720, 1280)
    assert exports.scaled_to(1920, 1080, 540) == (960, 540)
    assert exports.scaled_to(320, 180, 720) == (320, 180)  # never made bigger
    assert exports.scaled_to(1080, 1350, 720) == (720, 900)

    doc = upgrade.load({"schemaVersion": 1, "canvas": {"width": 1080, "height": 1920, "fps": 30},
                        "assets": {"src": {"kind": "video", "source": "project"}},
                        "tracks": [{"id": "t-main", "kind": "video", "main": True,
                                    "items": [{"id": "v1", "assetId": "src", "start": 0, "sourceIn": 1, "sourceOut": 5}]}]})
    media = MediaInfo(duration=60, width=1920, height=1080, coded_width=1920, coded_height=1080, fps=25, has_audio=True)
    sq = exports.shaped(doc, "square", "60", media)
    assert (sq.canvas.width, sq.canvas.height, sq.canvas.fps) == (1080, 1080, 60)
    assert (doc.canvas.width, doc.canvas.height) == (1080, 1920)  # a copy
    own = exports.shaped(doc, "own", "source", media)
    assert (own.canvas.width, own.canvas.height, own.canvas.fps) == (1080, 1920, 25)
    assert exports.output_size(sq, "draft") == (720, 720) and exports.output_size(sq, "high") == (1080, 1080)

    # Draft is 720p with a fast preset; with a working hardware encoder it goes first, with x264 behind it.
    monkeypatch.setattr(db, "get_setting", lambda key, default=None: key == "hardware_encoder" or default)
    monkeypatch.setattr(ffmpeg, "hardware_encoder", lambda: None)
    assert exports.encoder_attempts("draft") == [exports.DRAFT_X264] and "veryfast" in exports.DRAFT_X264
    assert exports.encoder_attempts("high") == [exports.HIGH_X264]
    monkeypatch.setattr(ffmpeg, "hardware_encoder", lambda: "h264_videotoolbox")
    monkeypatch.setattr(render, "_encoder_args", lambda hw: ["-c:v", "h264_videotoolbox"] if hw else ["-c:v", "libx264"])
    assert exports.encoder_attempts("draft") == [["-c:v", "h264_videotoolbox"], exports.DRAFT_X264]
    assert exports.planned_encoder("standard") == "h264_videotoolbox"
    assert exports.encoder_attempts("high") == [exports.HIGH_X264]  # High is always x264 at its best


# --- the queue ------------------------------------------------------------------------------------------------


@pytest.mark.slow
def test_each_export_is_a_version_with_captions_and_a_picture(client, project):
    pid, pdir, (cid, _) = project
    first = client.post(f"/api/clips/{cid}/export-estimate", json={"preset": "square", "quality": "draft", "fps": "30"}).json()
    assert (first["width"], first["height"], first["fps"]) == (720, 720, 30)
    assert first["seconds"] >= 1 and first["bytes"] > 0 and first["measured"] is False

    r = client.post(f"/api/clips/{cid}/export", json={"preset": "square", "quality": "draft", "fps": "30"})
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["status"], e["kind"], e["version"], e["preset_label"], e["clip_title"]) == ("queued", "export", 1, "Square", "Clip number 1")
    with db.db() as conn:  # the edit exported is kept as a restore point
        assert conn.execute("SELECT reason FROM snapshots WHERE clip_id=? ORDER BY id DESC", (cid,)).fetchone()["reason"] == "export"
    assert [x["id"] for x in client.get("/api/exports").json()] == [e["id"]]

    row = _run(e["id"])
    assert row["status"] == "done", row["error"]
    # Settings' speed list has it: how long the clip is, and how long making it took here.
    speed = client.get("/api/exports/speed").json()
    assert speed[0]["quality"] == "draft" and speed[0]["clip_seconds"] == pytest.approx(row["duration"], abs=0.01)
    assert 0 < speed[0]["seconds"] < 120
    done = client.get(f"/api/exports/{e['id']}").json()
    assert (done["width"], done["height"], done["progress"], done["current"]) == (720, 720, 1, True)
    assert done["duration"] == pytest.approx(4.0) and done["size_bytes"] > 10_000
    assert set(done["timings"]) == {"prepare", "loudness", "encode", "total"}
    path = Path(row["path"])
    assert path.parent == pdir / "exports" / f"clip{cid}" and path.name.endswith(" v1.mp4")
    s = _stream(path)
    assert (s["video"]["width"], s["video"]["height"], s["video"]["r_frame_rate"]) == (720, 720, "30/1") and "audio" in s
    assert path.with_suffix(".jpg").is_file() and done["poster_url"] and done["file_url"]
    srt = client.get(done["srt_url"])
    assert srt.status_code == 200 and "-->" in srt.text and srt.text.startswith("1\n00:00:0")
    dl = client.get(done["download_url"])
    assert dl.status_code == 200 and dl.headers["content-type"] == "video/mp4" and "v1.mp4" in dl.headers["content-disposition"]
    clip = client.get(f"/api/clips/{cid}").json()
    assert clip["video_url"] and clip["status"] == "done"
    with db.db() as conn:
        assert conn.execute("SELECT output_path FROM clips WHERE id=?", (cid,)).fetchone()[0] == str(path)

    # Measured now: the next estimate comes from this computer.
    assert client.post(f"/api/clips/{cid}/export-estimate", json={"quality": "draft"}).json()["measured"] is True

    second = client.post(f"/api/clips/{cid}/export", json={"quality": "standard"}).json()
    assert second["version"] == 2
    assert _run(second["id"])["status"] == "done"
    versions = client.get(f"/api/clips/{cid}/exports").json()
    assert [(v["version"], v["current"]) for v in versions] == [(2, True), (1, False)]
    assert (versions[0]["width"], versions[0]["height"], versions[0]["quality"]) == (1080, 1920, "standard")
    old = client.get(versions[1]["download_url"])
    assert old.status_code == 200 and len(old.content) == path.stat().st_size  # older versions still download

    refused = client.delete(f"/api/exports/{second['id']}")
    assert refused.status_code == 409 and "current file" in refused.json()["detail"]["message"]
    left = client.delete(f"/api/exports/{e['id']}").json()
    assert [v["version"] for v in left] == [2]
    assert not path.exists() and not path.with_suffix(".jpg").exists() and not path.with_suffix(".srt").exists()
    assert client.get(f"/api/exports/{e['id']}").status_code == 404
    assert not (pdir / "exports" / ".work" / str(e["id"])).exists()


@pytest.mark.slow
def test_progress_comes_live_until_the_export_lands(client, project):
    _, _, (_, cid) = project
    e = client.post(f"/api/clips/{cid}/export", json={"quality": "draft"}).json()
    seen: list[dict] = []
    worker = threading.Thread(target=_run, args=(e["id"],))
    with client.stream("GET", f"/api/exports/{e['id']}/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        worker.start()
        for line in r.iter_lines():
            if line.startswith("data: "):
                seen.append(json.loads(line[6:]))
    worker.join()
    assert seen[0]["status"] in ("queued", "running") and seen[-1]["status"] == "done"  # the stream ends when it lands
    assert [s["progress"] for s in seen] == sorted(s["progress"] for s in seen)
    assert client.get("/api/exports/999999/events").status_code == 404


def test_stopping_an_export_and_a_restart_in_the_middle(client, project):
    _, pdir, (cid, _) = project
    queued = client.post(f"/api/clips/{cid}/export", json={"quality": "draft"}).json()
    stopped = client.post(f"/api/exports/{queued['id']}/cancel").json()
    assert stopped["status"] == "cancelled"
    assert client.delete(f"/api/exports/{queued['id']}").status_code == 200

    running = client.post(f"/api/clips/{cid}/export", json={"quality": "draft"}).json()
    client.post(f"/api/exports/{running['id']}/cancel")
    row = _run(running["id"])  # it notices at once and leaves nothing behind
    assert row["status"] == "cancelled" and row["path"] is None
    assert not (pdir / "exports" / ".work" / str(running["id"])).exists()

    with db.db() as conn:
        doc, _, _ = store.load(conn, cid)
        ids = [exports.request(conn, cid, kind, doc) for kind in ("export", "preview", "cover")]
        conn.execute(f"UPDATE exports SET status='running', progress=0.4 WHERE id IN ({','.join('?' * 3)})", ids)
    (pdir / "exports" / ".work" / str(ids[0])).mkdir(parents=True)
    exports.resume_interrupted()
    with db.db() as conn:
        rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM exports WHERE id IN (?,?,?)", ids)}
        # The export starts again; a preview or cover was for a moment that has passed.
        assert (rows[ids[0]]["status"], rows[ids[0]]["progress"]) == ("queued", 0)
        assert [rows[i]["status"] for i in ids[1:]] == ["failed", "failed"]
        assert json.loads(rows[ids[1]]["error"])["code"] == "interrupted"
        conn.execute("DELETE FROM exports WHERE id IN (?,?,?)", ids)
    assert not (pdir / "exports" / ".work").exists()


def test_requests_are_checked(client, project):
    pid, pdir, (cid, _) = project
    assert client.post(f"/api/clips/{cid}/export", json={"preset": "cinema"}).status_code == 422
    assert client.post(f"/api/clips/{cid}/export", json={"quality": "best"}).status_code == 422
    assert client.post(f"/api/clips/{cid}/export", json={"fps": "24"}).status_code == 422
    assert client.post("/api/clips/999999/export", json={}).status_code == 404
    broken = client.post(f"/api/clips/{cid}/export", json={"document": {"schemaVersion": 2, "tracks": "none"}})
    assert broken.status_code == 422 and broken.json()["detail"]["code"] == "timeline_invalid"
    assert client.post(f"/api/clips/{cid}/preview-render", json={"start": -1}).status_code == 422
    assert client.post(f"/api/clips/{cid}/cover", json={"title": "x" * 121}).status_code == 422
    assert client.get("/api/exports/999999/download").status_code == 404

    # Without the original video nothing can be exported (the clips page says how to get it back).
    src = pdir / "source" / "talk.mp4"
    hidden = src.with_name(".hidden.mp4")
    src.rename(hidden)
    try:
        r = client.post(f"/api/clips/{cid}/export", json={})
        assert r.json()["detail"]["code"] == "source_missing"
        assert client.post(f"/api/projects/{pid}/export-all", json={}).json()["detail"]["code"] == "source_missing"
    finally:
        hidden.rename(src)


def test_export_all_queues_every_clip_best_first(client, project):
    pid, _, cids = project
    r = client.post(f"/api/projects/{pid}/export-all", json={"preset": "portrait", "quality": "draft", "fps": "30"})
    assert r.status_code == 200, r.text
    queued = r.json()
    assert [q["clip_id"] for q in queued] == cids
    assert all((q["status"], q["preset"], q["quality"], q["fps"]) == ("queued", "portrait", "draft", "30") for q in queued)
    assert [q["id"] for q in client.get("/api/exports").json()][-2:] == [q["id"] for q in queued]
    for q in queued:
        assert client.post(f"/api/exports/{q['id']}/cancel").json()["status"] == "cancelled"
    assert client.post("/api/projects/999999/export-all", json={}).status_code == 404


# --- quick preview, cover, captions ----------------------------------------------------------------------------


def _layered(doc) -> dict:
    """The clip cut into two pieces, with a gradient title, a sticker and a progress bar over it."""
    d = upgrade.dump(doc)
    d["canvas"].update(width=360, height=640)
    item = d["tracks"][0]["items"][0]
    a = item["sourceIn"]
    d["tracks"][0]["items"] = [
        {**item, "id": "v1", "start": 0, "sourceIn": a, "sourceOut": a + 1.5},
        {**item, "id": "v2", "start": 1.5, "sourceIn": a + 2.0, "sourceOut": a + 4.0},
    ]
    d["duration"] = 3.5
    d["tracks"].insert(1, {"id": "t-layers", "kind": "overlay", "items": [
        {"id": "x1", "type": "text", "start": 0.5, "duration": 2.8, "text": "the sauce", "transform": {"x": 0.5, "y": 0.3, "rotation": -8},
         "style": {"font": "anton", "size": 60, "fill": "#FFD60A", "fill2": "#FF4D00", "uppercase": True},
         "animation": {"in": {"id": "pop", "duration": 0.4}, "out": {"id": "fade-out", "duration": 0.3}}},
        {"id": "e1", "type": "sticker", "emoji": "😂", "start": 0.2, "duration": 3, "size": 90, "transform": {"x": 0.75, "y": 0.6},
         "animation": {"in": {"id": "slide-up", "duration": 0.3}, "loop": {"id": "bounce", "duration": 0.8}}},
        {"id": "e2", "type": "sticker", "emoji": "🔥", "start": 0.0, "duration": 1.0, "size": 90, "transform": {"x": 0.25, "y": 0.6}},
        {"id": "p1", "type": "progress", "start": 0, "duration": 3.5, "position": "top"},
    ]})
    return d


@pytest.mark.slow
def test_a_part_of_the_edit_is_the_same_frames_as_the_whole_export(project, tmp_path):
    """The quick preview skips what comes before its five seconds; what it makes must still be exactly what
    the export makes there (here at full size and without loss, so any difference shows)."""
    pid, pdir, (cid, _) = project
    with db.db() as conn:
        doc = upgrade.load(_layered(store.load(conn, cid)[0]))
    media, transcript = runner.load_media(pdir), runner.load_transcript(pdir)
    prep = runner.prepare(doc, pid, pdir, media, transcript, tmp_path / "prep")
    for name in ("full", "part0.0", "part1.0", "part2.2"):
        (tmp_path / name).mkdir()
    full = render.render_export(doc, prep.ctx, tmp_path / "full", attempts=[LOSSLESS])
    whole = _framemd5(full.path)
    assert len(whole) == 105  # 3.5 s at 30 frames a second
    for start in (0.0, 1.0, 2.2):  # the first piece, the join, the second piece (one sticker gone by then)
        part = render.render_export(doc, prep.ctx, tmp_path / f"part{start}", attempts=[LOSSLESS], window=(start, 1.0))
        frames = _framemd5(part.path)
        k = round(start * 30)
        assert len(frames) == 30
        assert sum(a == b for a, b in zip(frames, whole[k:k + 30])) == 30, f"from {start} s"
        graph = (tmp_path / f"part{start}" / "graph.txt").read_text()
        if start >= 2:  # the skipped part isn't made at all
            assert "trim=start=" in graph and "between(t,0.00,0.999)" not in graph  # nor the sticker that's gone


@pytest.mark.slow
def test_quick_preview_cover_and_captions(client, project):
    pid, pdir, (cid, _) = project
    with db.db() as conn:
        doc = store.load(conn, cid)[0]
    p = client.post(f"/api/clips/{cid}/preview-render", json={"start": 1.0, "document": upgrade.dump(doc)}).json()
    assert (p["kind"], p["status"]) == ("preview", "queued")
    row = _run(p["id"])
    assert row["status"] == "done", row["error"]
    s = _stream(Path(row["path"]))
    assert (s["video"]["width"], s["video"]["height"]) == (540, 960) and "audio" in s
    assert row["duration"] == pytest.approx(3.0)  # the five seconds from the playhead, up to the end
    again = client.post(f"/api/clips/{cid}/preview-render", json={"start": 0}).json()
    assert _run(again["id"])["status"] == "done"
    assert not Path(row["path"]).exists()  # only the newest preview of a clip is kept
    assert client.get(f"/api/exports/{p['id']}").status_code == 404
    assert client.get(f"/api/clips/{cid}/exports").json()[0]["kind"] == "export"  # previews aren't versions

    client.put("/api/brand-kit", json={"colors": ["#FF5A1F"], "fonts": ["bricolage"]})
    c = client.post(f"/api/clips/{cid}/cover", json={"t": 2.0, "title": "  The   big news ", "preset": "square"}).json()
    with db.db() as conn:
        params = json.loads(conn.execute("SELECT params FROM exports WHERE id=?", (c["id"],)).fetchone()[0])
    assert params == {"t": 2.0, "title": "The big news", "color": "#FF5A1F", "font": "bricolage"}
    row = _run(c["id"])
    assert row["status"] == "done", row["error"]
    s = _stream(Path(row["path"]))
    assert Path(row["path"]).suffix == ".jpg" and (s["video"]["width"], s["video"]["height"]) == (1080, 1080)
    dl = client.get(f"/api/exports/{c['id']}/download")
    assert dl.headers["content-type"] == "image/jpeg" and "cover" in dl.headers["content-disposition"]
    client.put("/api/brand-kit", json={"colors": [], "fonts": []})

    srt = client.get(f"/api/clips/{cid}/captions.srt")
    assert srt.status_code == 200 and srt.headers["content-type"].startswith("application/x-subrip")
    blocks = srt.text.strip().split("\n\n")
    assert blocks[0].startswith("1\n00:00:00,") and "welcome back to the channel" in blocks[0]  # on the clip's own time
    assert "Clip%20number%201.srt" in srt.headers["content-disposition"] or "Clip number 1" in srt.headers["content-disposition"]
