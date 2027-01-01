"""The queue (several links or files at once, in the order you choose, each can be paused or removed, surviving a
restart) and the watch folder."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from backend import config, db
from backend.errors import Cancelled, ClipMakerError
from backend.models import ClipOptions
from backend.pipeline import intake, runner
from backend.services import watch
from tests.fixtures import make_video

YT = "https://www.youtube.com/watch?v="


def _links(client, *ids: str) -> list[int]:
    r = client.post("/api/queue/links", json={"urls": [YT + i for i in ids]})
    assert r.status_code == 200, r.text
    return r.json()["added"]


def _queue(client) -> list[tuple[int, str]]:
    return [(i["project_id"], i["state"]) for i in client.get("/api/queue").json()["items"]]


def _status(pid: int) -> str:
    with db.db() as conn:
        return conn.execute("SELECT status FROM projects WHERE id=?", (pid,)).fetchone()["status"]


def test_several_links_at_once_checked_one_by_one(client):
    r = client.post("/api/queue/links", json={"urls": [
        YT + "aaaaaaaaaa1", "  ", "not a link", YT + "aaaaaaaaaa1", "ftp://example.com/video", YT + "aaaaaaaaaa2"]})
    body = r.json()
    assert len(body["added"]) == 2
    assert [(p["url"], p["message"]) for p in body["problems"]] == [
        ("not a link", "It should start with https://"),
        (YT + "aaaaaaaaaa1", "Already in the queue."),
        ("ftp://example.com/video", "It should start with https://"),
    ]
    assert _queue(client) == [(pid, "waiting") for pid in body["added"]]
    # A link that's already waiting isn't added again later either.
    again = client.post("/api/queue/links", json={"urls": [YT + "aaaaaaaaaa2"]}).json()
    assert again["added"] == [] and again["problems"][0]["message"] == "Already in the queue."


def test_too_many_links_at_once_are_refused(client):
    r = client.post("/api/queue/links", json={"urls": [YT + f"{i:011d}" for i in range(51)]})
    assert r.status_code == 422


def test_the_order_is_yours_and_the_worker_follows_it(client):
    a, b, c = _links(client, "bbbbbbbbbb1", "bbbbbbbbbb2", "bbbbbbbbbb3")
    items = client.post("/api/queue/order", json={"project_ids": [c, a, b]}).json()["items"]
    assert [i["project_id"] for i in items] == [c, a, b]
    # Moving two of them keeps the third where it is.
    client.post("/api/queue/order", json={"project_ids": [b, c]})
    assert [p for p, _ in _queue(client)] == [b, a, c]
    claimed = [runner.claim(runner.PROJECT_JOBS)["project_id"] for _ in range(3)]
    assert claimed == [b, a, c]


def test_pausing_a_waiting_video_keeps_its_place(client):
    a, b = _links(client, "ccccccccc01", "ccccccccc02")
    assert client.post(f"/api/queue/{a}/pause").status_code == 200
    assert _queue(client) == [(a, "paused"), (b, "waiting")]
    assert _status(a) == "paused"
    assert runner.claim(runner.PROJECT_JOBS)["project_id"] == b  # the paused one is skipped
    assert client.post(f"/api/queue/{a}/resume").json()["items"][0] == {**client.get("/api/queue").json()["items"][0]}
    assert _status(a) == "queued"
    assert runner.claim(runner.PROJECT_JOBS)["project_id"] == a
    assert client.post(f"/api/queue/{a}/resume").status_code == 409  # not paused any more


def test_pausing_a_running_video_puts_it_back_in_its_place(client, monkeypatch):
    a, b = _links(client, "ddddddddd01", "ddddddddd02")
    job = runner.claim(runner.PROJECT_JOBS)
    assert job["project_id"] == a
    assert client.post(f"/api/queue/{a}/pause").status_code == 200

    def stops(job, cancel):  # what a stage does when it notices the request
        assert cancel.cancelled
        raise Cancelled()

    monkeypatch.setattr(runner, "process_project", stops)
    runner.run_job(job)
    assert _status(a) == "paused"
    assert _queue(client) == [(a, "paused"), (b, "waiting")]
    with db.db() as conn:
        assert conn.execute("SELECT status FROM jobs WHERE id=?", (job["id"],)).fetchone()["status"] == "paused"
    client.post(f"/api/queue/{a}/resume")
    assert runner.claim(runner.PROJECT_JOBS)["project_id"] == a


def test_removing_a_video_without_clips_removes_it_altogether(client, tmp_path):
    src = make_video(tmp_path / "keep me.mp4", duration=4)
    before = src.read_bytes()
    pid = intake.add_local_file(src, ClipOptions())
    pdir = intake.project_dir(pid)
    assert client.delete(f"/api/queue/{pid}").json()["message"] == "Removed from the queue."
    assert client.get(f"/api/projects/{pid}").status_code == 404
    assert not pdir.exists()
    assert src.read_bytes() == before  # the original is untouched
    assert _queue(client) == []


def test_removing_extra_work_keeps_the_clips(client):
    (pid,) = _links(client, "eeeeeeeee01")
    with db.db() as conn:
        conn.execute("INSERT INTO clips(project_id, start, end, orig_start, orig_end, status, created_at, updated_at)"
                     " VALUES(?,?,?,?,?,?,?,?)", (pid, 0, 10, 0, 10, "done", db.now(), db.now()))
    assert client.delete(f"/api/queue/{pid}").json()["message"] == "Stopped. The clips it already made are kept."
    assert client.get(f"/api/projects/{pid}").status_code == 200
    assert _queue(client) == []


def test_after_a_restart_the_cut_off_video_carries_on_first_but_only_once(client):
    a, b = _links(client, "fffffffff01", "fffffffff02")
    job = runner.claim(runner.PROJECT_JOBS)
    assert job["project_id"] == a
    runner.mark_interrupted()  # ClipMaker stopped mid-way and started again
    assert _queue(client) == [(a, "waiting"), (b, "waiting")]
    assert _status(a) == "queued"
    again = runner.claim(runner.PROJECT_JOBS)
    assert again["project_id"] == a and json.loads(again["params"])["after_restart"] == 1
    runner.mark_interrupted()  # and stopped again on the same video: it waits for Try again now
    assert _queue(client) == [(b, "waiting")]
    p = client.get(f"/api/projects/{a}").json()
    e = p["error"]
    assert p["status"] == "interrupted"
    assert (e["code"], e["action"], e["action_label"]) == ("interrupted", "resume", "Carry on")
    assert e["title"] + " " + e["message"] == "This was interrupted. I can carry on from where it stopped."


def test_a_video_being_paused_when_clipmaker_stopped_stays_paused(client):
    a, b = _links(client, "ggggggggg01", "ggggggggg02")
    runner.claim(runner.PROJECT_JOBS)
    client.post(f"/api/queue/{a}/pause")  # asked to pause, but ClipMaker stopped before the stage noticed
    runner.mark_interrupted()
    assert _queue(client) == [(a, "paused"), (b, "waiting")]


def test_the_queue_survives_a_restart(client):
    a, b, c = _links(client, "hhhhhhhhh01", "hhhhhhhhh02", "hhhhhhhhh03")
    client.post("/api/queue/order", json={"project_ids": [c, b, a]})
    client.post(f"/api/queue/{b}/pause")
    runner.mark_interrupted()
    from backend.main import create_app
    from fastapi.testclient import TestClient

    with TestClient(create_app(port=None, extra_hosts=("testserver",))) as fresh:
        assert _queue(fresh) == [(c, "waiting"), (b, "paused"), (a, "waiting")]


def test_a_paused_video_can_still_be_stopped_from_its_page(client):
    (a,) = _links(client, "iiiiiiiii01")
    client.post(f"/api/queue/{a}/pause")
    client.post(f"/api/projects/{a}/cancel")
    assert _status(a) == "cancelled"
    assert _queue(client) == []


# --- the watch folder ---------------------------------------------------------------------------------------------


def _project_for(f: Path, options: ClipOptions) -> int:
    """Stands in for copying the file in: an empty project, so the tests don't wait for copies and checks."""
    return intake.create_project("file", None, f.stem, options)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture()
def watched(tmp_path, client):
    folder = tmp_path / "Drop videos here"
    folder.mkdir()
    yield folder
    client.put("/api/watch-folder", json={"folder": ""})


def test_choosing_a_watch_folder_leaves_what_is_already_there(client, watched, tmp_path):
    make_video(watched / "old.mp4", duration=2)
    out = client.put("/api/watch-folder", json={"folder": str(watched)}).json()
    assert out["folder"] == str(watched.resolve()) and out["ok"] and out["recent"] == []
    added: list[Path] = []
    clock = Clock()
    w = watch.Watcher(add=lambda f, o: added.append(f) or _project_for(f, o), clock=clock)
    for _ in range(3):
        w.look()
        clock.t += 20
    assert added == []


def test_a_new_video_is_taken_once_it_has_stopped_growing(client, watched, tmp_path):
    client.put("/api/watch-folder", json={"folder": str(watched)})
    src = make_video(tmp_path / "talk.mp4", duration=3)
    target = watched / "talk.mp4"
    data = src.read_bytes()
    added: list[tuple[Path, ClipOptions]] = []
    clock = Clock()
    w = watch.Watcher(add=lambda f, o: added.append((f, o)) or _project_for(f, o), clock=clock)

    target.write_bytes(data[: len(data) // 2])  # still being copied
    w.look()
    clock.t += 20
    with open(target, "ab") as f:
        f.write(data[len(data) // 2:])
    os.utime(target, (clock.t, clock.t))
    assert w.look() == []  # it changed since the last look
    clock.t += 5
    assert w.look() == []  # not still for long enough yet
    clock.t += 6
    (pid,) = w.look()
    assert [f for f, _ in added] == [target]
    clock.t += 30
    assert w.look() == []  # only once
    fresh = watch.Watcher(add=_project_for, clock=clock)  # and not again after a restart
    fresh.look()
    clock.t += 30
    assert fresh.look() == []
    recent = client.get("/api/watch-folder").json()["recent"]
    assert [(r["name"], r["status"], r["project_id"]) for r in recent][0] == ("talk.mp4", "added", pid)


def test_the_default_settings_are_used(client, watched, tmp_path):
    client.put("/api/settings", json={"default_options": {"count": 3, "shape": "1:1"}})
    client.put("/api/watch-folder", json={"folder": str(watched)})
    shutil.copy(make_video(tmp_path / "a.mp4", duration=2), watched / "a.mp4")
    got: list[ClipOptions] = []
    clock = Clock()
    w = watch.Watcher(add=lambda f, o: got.append(o) or _project_for(f, o), clock=clock)
    w.look()
    clock.t += 11
    w.look()
    assert got and got[0].count == 3 and got[0].shape == "1:1"


def test_hidden_unfinished_and_other_files_are_ignored(client, watched):
    client.put("/api/watch-folder", json={"folder": str(watched)})
    for name in (".hidden.mp4", "movie.mp4.part", "movie.mp4.crdownload", "notes.txt", "~$lock.mp4", "photo.jpg"):
        (watched / name).write_bytes(b"x" * 2000)
    (watched / "inside").mkdir()
    (watched / "inside" / "deeper.mp4").write_bytes(b"x" * 2000)
    assert watch.candidates(watched) == []


def test_a_file_that_is_not_really_a_video_is_skipped_and_said_so(client, watched):
    client.put("/api/watch-folder", json={"folder": str(watched)})
    (watched / "fake.mp4").write_bytes(b"this is not a video" * 200)
    clock = Clock()
    w = watch.Watcher(clock=clock)  # the real thing: copies it in and checks it
    w.look()
    clock.t += 11
    assert w.look() == []
    recent = client.get("/api/watch-folder").json()["recent"]
    assert recent[0]["name"] == "fake.mp4" and recent[0]["status"] == "skipped"
    assert recent[0]["note"] == "That file isn't a video I can read. Try an mp4, mov, mkv or webm file."
    with db.db() as conn:  # nothing was left behind
        assert conn.execute("SELECT COUNT(*) FROM projects WHERE title='fake'").fetchone()[0] == 0


def test_a_real_video_from_the_watch_folder_goes_into_the_queue(client, watched, tmp_path):
    client.put("/api/watch-folder", json={"folder": str(watched)})
    src = make_video(tmp_path / "interview.mp4", duration=3)
    shutil.copy(src, watched / "interview.mp4")
    clock = Clock()
    w = watch.Watcher(clock=clock)
    w.look()
    clock.t += 11
    (pid,) = w.look()
    items = client.get("/api/queue").json()["items"]
    assert items[-1]["project_id"] == pid and items[-1]["from_watch_folder"] is True
    p = client.get(f"/api/projects/{pid}").json()
    assert p["title"] == "interview" and p["source_type"] == "file" and p["has_source"]
    assert (watched / "interview.mp4").read_bytes() == src.read_bytes()  # the file in the folder is untouched


@pytest.mark.parametrize("where", ["data", "projects", "missing", "relative"])
def test_folders_that_cannot_be_watched(client, tmp_path, where):
    folder = {"data": config.DATA_DIR, "projects": config.DATA_DIR / "projects" / "x",
              "missing": tmp_path / "nope", "relative": Path("videos")}[where]
    if where == "projects":
        folder.mkdir(parents=True, exist_ok=True)
    r = client.put("/api/watch-folder", json={"folder": str(folder)})
    assert r.status_code == 400
    assert client.get("/api/watch-folder").json()["folder"] is None


def test_a_watch_folder_that_went_away_says_so(client, watched):
    client.put("/api/watch-folder", json={"folder": str(watched)})
    shutil.rmtree(watched)
    out = client.get("/api/watch-folder").json()
    assert out["ok"] is False and out["problem"] == "That folder doesn't exist."
    assert watch.Watcher().look() == []


def test_copying_a_file_in_refuses_a_fake_video(tmp_path):
    fake = tmp_path / "x.mov"
    fake.write_bytes(b"\x00" * 5000)
    with pytest.raises(ClipMakerError) as exc:
        intake.add_local_file(fake, ClipOptions())
    assert exc.value.code == "not_a_video"
