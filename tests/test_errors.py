"""The errors in section 9 of the brief, and the other ones the app can show, each set off for real.

Each test checks the code, the plain words, and the button the page shows (`action`)."""

from __future__ import annotations

import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from backend import config, db
from backend.errors import ClipMakerError
from backend.pipeline import fetch, render, runner, transcribe
from backend.services import ffmpeg, secrets, storage
from tests.fixtures import make_video


def _run_queued_jobs():
    while (job := runner.claim(("process", "more", "render"))) is not None:
        runner.run_job(job)


def _upload(client, path: Path, options: dict | None = None) -> dict:
    r = client.post(f"/api/projects/upload?filename={path.name}&options={json.dumps(options or {})}", content=path.read_bytes())
    assert r.status_code == 200, r.text
    return r.json()


def _project(client, pid: int) -> dict:
    return client.get(f"/api/projects/{pid}").json()


def _detail(r) -> dict:
    assert r.status_code >= 400, r.text
    return r.json()["detail"]


# --- uploads ---------------------------------------------------------------------------------

def test_a_file_over_the_limit_is_turned_away(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 1000)
    before = len(client.get("/api/projects").json())
    e = _detail(client.post("/api/projects/upload?filename=big.mp4", content=b"x" * 2000))
    assert (e["code"], e["title"], e["action"]) == ("too_big", "That file is too big.", "upload")
    # Sent without a size up front: stopped while it arrives, and nothing is left behind.
    e = _detail(client.post("/api/projects/upload?filename=big.mp4", content=iter([b"x" * 600, b"x" * 600])))
    assert e["code"] == "too_big"
    assert len(client.get("/api/projects").json()) == before


def test_an_upload_says_how_much_space_it_needs(client, monkeypatch):
    monkeypatch.setattr(storage, "free_bytes", lambda *a: 300 * 1024**2)
    e = _detail(client.post("/api/projects/upload?filename=a.mp4", content=b"x" * 200 * 1024**2))
    assert (e["code"], e["action"], e["action_label"]) == ("disk_full", "free_space", "Free up space")
    assert e["message"] == "You need about 500 MB free, and you have 300 MB."


def test_a_download_checks_the_space_first(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "_is_private_host", lambda host: False)
    monkeypatch.setattr(fetch, "free_bytes", lambda path: 2 * 1024**3)
    with pytest.raises(ClipMakerError) as e:
        fetch.download("https://example.com/watch?v=abc", tmp_path, expected_seconds=3600)
    f = e.value.friendly
    assert (f.code, f.action) == ("disk_full", "free_space")
    assert re.fullmatch(r"You need about \d+\.\d GB free, and you have 2\.0 GB\.", f.message), f.message
    assert not any(tmp_path.iterdir()), "nothing was downloaded"


# --- making clips ----------------------------------------------------------------------------

@pytest.mark.slow
def test_nothing_to_pick_says_so(client, tmp_path):
    """A still gray picture with no sound: no moment stands out, and the app doesn't pretend one does."""
    src = tmp_path / "still.mp4"
    subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=640x360:r=30:d=90",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
    p = _upload(client, src)
    _run_queued_jobs()
    p = _project(client, p["id"])
    assert p["status"] == "failed"
    e = p["error"]
    assert (e["code"], e["action"], e["action_label"]) == ("nothing_found", "change_options", "Change options")
    assert e["title"] == "I couldn't find strong moments."
    assert e["message"].startswith("Try a longer clip length or a different part")


@pytest.mark.slow
def test_no_listening_model_offers_to_download_it(client, tmp_path, monkeypatch):
    monkeypatch.setattr(transcribe, "model_dir", lambda name: tmp_path / "no-models" / name)
    src = make_video(tmp_path / "talk.mp4", duration=40)
    p = _upload(client, src)
    _run_queued_jobs()
    p = _project(client, p["id"])
    e = p["error"]
    assert p["status"] == "failed"
    assert (e["code"], e["action"], e["action_label"]) == ("speech_model_missing", "setup", "Download it")


@pytest.mark.slow
def test_no_video_tools_points_to_check_my_setup(client, tmp_path, monkeypatch):
    src = make_video(tmp_path / "talk.mp4", duration=40, audio=False)
    p = _upload(client, src)
    monkeypatch.setattr(ffmpeg, "find_tools", lambda *a, **k: None)
    _run_queued_jobs()
    p = _project(client, p["id"])
    e = p["error"]
    assert (e["code"], e["action"], e["action_label"]) == ("tools_missing", "health", "Check my setup")


@pytest.mark.slow
def test_a_clip_that_fails_can_be_tried_again(client, tmp_path, fake_listening, monkeypatch):
    """A full disk while rendering, then ffmpeg failing, then it works. Also: once the original is gone."""
    real_run, real_args = ffmpeg.run_ffmpeg, render._encoder_args

    def disk_full_on_clips(args, **kw):
        if "[vout]" in args:
            raise ffmpeg.FFmpegError("[out#0/mp4] Error writing trailer: No space left on device", args)
        return real_run(args, **kw)

    monkeypatch.setattr(ffmpeg, "run_ffmpeg", disk_full_on_clips)
    p = _upload(client, make_video(tmp_path / "talk.mp4", duration=60), {"count": 1})
    _run_queued_jobs()
    clip = _project(client, p["id"])["clips"][0]
    assert clip["status"] == "failed"
    assert (clip["error"]["code"], clip["error"]["action"]) == ("disk_full", "free_space")

    monkeypatch.setattr(ffmpeg, "run_ffmpeg", real_run)
    monkeypatch.setattr(render, "_encoder_args", lambda hw: ["-c:v", "no_such_encoder"])
    assert client.post(f"/api/clips/{clip['id']}/render").status_code == 200
    _run_queued_jobs()
    clip = _project(client, p["id"])["clips"][0]
    e = clip["error"]
    assert clip["status"] == "failed"
    assert (e["code"], e["title"], e["action"]) == ("render_failed", "This clip didn't finish.", "retry_clip")
    assert "Traceback" not in e["title"] + e["message"] and "no_such_encoder" in e["details"]

    monkeypatch.setattr(render, "_encoder_args", real_args)
    assert client.post(f"/api/clips/{clip['id']}/render").status_code == 200
    _run_queued_jobs()
    clip = _project(client, p["id"])["clips"][0]
    assert clip["status"] == "done" and clip["error"] is None

    # Without the original video, changing a clip or asking for more explains why it can't.
    with db.db() as conn:
        storage.delete_original(storage.project_dir(dict(conn.execute("SELECT * FROM projects WHERE id=?", (p["id"],)).fetchone())))
    for r in (client.post(f"/api/clips/{clip['id']}/render"), client.post(f"/api/projects/{p['id']}/more", json={"count": 1}),
              client.post(f"/api/projects/{p['id']}/resume")):
        e = _detail(r)
        assert (e["code"], e["title"]) == ("source_missing", "The original video was deleted to save space.")


@pytest.mark.slow
def test_work_cut_off_by_a_crash_carries_on(client, tmp_path):
    """The computer sleeps or ClipMaker is closed mid-way: say so, then carry on from where it stopped."""
    p = _upload(client, make_video(tmp_path / "long.mp4", duration=150, audio=False), {"count": 3})
    out = tmp_path / "worker-output.txt"
    with open(out, "w") as sink:
        # The real worker, which prints what every thread is doing if it is still busy after 4 minutes.
        start = ("import faulthandler, runpy, sys; faulthandler.dump_traceback_later(240, file=sys.stderr);"
                 " runpy.run_module('backend.worker', run_name='__main__')")
        worker = subprocess.Popen([sys.executable, "-c", start], cwd=str(config.ROOT), stdin=subprocess.PIPE,
                                  stdout=sink, stderr=subprocess.STDOUT, env=os.environ.copy())
    try:
        deadline = time.monotonic() + 300  # slow computers (and CI machines) take a while to make the first clip
        while time.monotonic() < deadline:  # wait until it is part-way through making the clips
            with db.db() as conn:
                made = conn.execute("SELECT COUNT(*) FROM clips WHERE project_id=? AND status='done'", (p["id"],)).fetchone()[0]
            if made >= 1 or worker.poll() is not None:
                break
            time.sleep(0.2)
        if made < 1:
            with db.db() as conn:
                jobs = [dict(r) for r in conn.execute("SELECT kind, status, progress FROM jobs WHERE project_id=?", (p["id"],))]
                jobs.append(dict(conn.execute("SELECT status, stage FROM projects WHERE id=?", (p["id"],)).fetchone()))
            log = config.LOGS_DIR / "worker.log"
            tail = log.read_text(errors="replace")[-3000:] if log.exists() else ""
            pytest.fail(f"no clip made after 300 s; worker exit code {worker.poll()}; jobs {jobs}\n"
                        f"output: {out.read_text(errors='replace')[-2000:]}\nlog: {tail}")
    finally:
        worker.kill()  # like pulling the plug: no chance to tidy up
        worker.wait()
    runner.mark_interrupted()  # what ClipMaker does when it starts again
    q = _project(client, p["id"])
    e = q["error"]
    assert q["status"] == "interrupted"
    assert (e["code"], e["action"], e["action_label"]) == ("interrupted", "resume", "Carry on")
    assert e["title"] + " " + e["message"] == "This was interrupted. I can carry on from where it stopped."
    done_before = {c["id"]: c["version"] for c in q["clips"] if c["status"] == "done"}

    assert client.post(f"/api/projects/{p['id']}/resume").status_code == 200
    _run_queued_jobs()
    q = _project(client, p["id"])
    assert q["status"] == "done", q.get("error")
    assert len(q["clips"]) == 3 and all(c["status"] == "done" for c in q["clips"])
    for c in q["clips"]:  # finished clips weren't made again
        if c["id"] in done_before:
            assert c["version"] == done_before[c["id"]]


# --- AI mode with a wrong key, against the real Anthropic library ------------------------------

class _Refuses(http.server.BaseHTTPRequestHandler):
    """Answers like Anthropic does for a wrong key."""

    def _refuse(self):
        body = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}).encode()
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _refuse

    def log_message(self, *args):
        pass


@pytest.fixture()
def anthropic_refuses(monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Refuses)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    secrets.set_api_key("sk-ant-wrong-key-123456")
    yield
    secrets.delete_api_key()
    server.shutdown()


def test_settings_says_a_wrong_key_didnt_work(client, anthropic_refuses):
    r = client.post("/api/settings/test-key").json()
    assert not r["ok"]
    assert r["message"] == "That key didn't work (the API key was refused). Check that you copied the whole key."


@pytest.mark.slow
def test_a_wrong_key_uses_free_mode_and_offers_settings(client, tmp_path, fake_listening, anthropic_refuses):
    client.put("/api/settings", json={"picking_mode": "ai", "ai_cost_confirmed": True})
    try:
        p = _upload(client, make_video(tmp_path / "talk.mp4", duration=90), {"length": "short", "count": 2})
        _run_queued_jobs()
    finally:
        client.put("/api/settings", json={"picking_mode": "free"})
    p = _project(client, p["id"])
    assert p["status"] == "done" and p["clips"], "free mode made the clips"
    assert {"text": "That key didn't work (the API key was refused), so I used free mode for this video.",
            "action": "settings", "action_label": "Open Settings"} in p["notices"]
