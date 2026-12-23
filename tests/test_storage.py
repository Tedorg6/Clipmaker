"""Disk use, freeing up space, and the "Keep original videos" setting."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend import config, db
from backend.services import storage

DAY = 86400


@pytest.fixture(autouse=True, scope="module")
def database():
    config.ensure_dirs()
    db.migrate()


def _project(status: str = "done", age_days: float = 0, media_dir: Path | None = None, source_mb: int = 1) -> tuple[int, Path]:
    when = db.now() - age_days * DAY
    with db.db() as conn:
        pid = int(conn.execute(
            "INSERT INTO projects(source_type, title, status, options, created_at, updated_at) VALUES('file','t',?,'{}',?,?)",
            (status, when, when),
        ).lastrowid)
        path = media_dir or storage.new_project_dir(pid)
        for sub in storage.SUBDIRS:
            (path / sub).mkdir(parents=True, exist_ok=True)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(path), pid))
    (path / "source" / "video.mp4").write_bytes(b"\0" * source_mb * 1024 * 1024)
    (path / "clips" / "01 - a.mp4").write_bytes(b"\0" * 1000)
    (path / "preview").mkdir(exist_ok=True)
    (path / "preview" / "preview.mp4").write_bytes(b"\0" * 2000)
    return pid, path


def _clip(pid: int, age_days: float) -> None:
    when = db.now() - age_days * DAY
    with db.db() as conn:
        conn.execute(
            "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
            " status, created_at, updated_at) VALUES(?,1,'c',0,10,0,10,'9:16','auto','{}','done',?,?)",
            (pid, when, when),
        )


@pytest.fixture()
def keep_days():
    def set_days(days: int) -> None:
        db.set_setting("keep_originals_days", days)

    yield set_days
    db.set_setting("keep_originals_days", 0)


def test_keep_forever_deletes_nothing(keep_days):
    keep_days(0)
    _pid, path = _project(age_days=400)
    assert storage.expire_originals() == 0
    assert storage.source_file(path) is not None


def test_old_originals_are_deleted_and_clips_kept(keep_days):
    keep_days(30)
    _old, old_path = _project(age_days=31)
    _new, new_path = _project(age_days=29)
    _busy, busy_path = _project(status="working", age_days=60)
    _failed, failed_path = _project(status="failed", age_days=60)
    freed = storage.expire_originals()
    assert freed >= 1024 * 1024
    assert storage.source_file(old_path) is None
    assert (old_path / "clips" / "01 - a.mp4").exists(), "clips are always kept"
    assert (old_path / "preview" / "preview.mp4").exists()
    assert storage.source_file(new_path) is not None
    # Unfinished projects keep their original, so they can carry on.
    assert storage.source_file(busy_path) is not None
    assert storage.source_file(failed_path) is not None


def test_a_recently_edited_clip_counts_as_use(keep_days):
    keep_days(7)
    pid, path = _project(age_days=40)
    _clip(pid, age_days=2)
    storage.expire_originals()
    assert storage.source_file(path) is not None


def test_a_project_with_work_waiting_is_left_alone(keep_days):
    keep_days(7)
    pid, path = _project(age_days=40)
    with db.db() as conn:
        conn.execute(
            "INSERT INTO jobs(project_id, kind, status, created_at) VALUES(?, 'render', 'queued', ?)", (pid, db.now())
        )
    storage.expire_originals()
    assert storage.source_file(path) is not None
    with db.db() as conn:
        conn.execute("UPDATE jobs SET status='cancelled' WHERE project_id=?", (pid,))


def test_usage_counts_projects_in_an_earlier_storage_folder(tmp_path, client):
    before = client.get("/api/storage").json()
    _pid, path = _project(media_dir=tmp_path / "old-folder" / "77", source_mb=2)
    after = client.get("/api/storage").json()
    assert after["originals_bytes"] - before["originals_bytes"] == 2 * 1024 * 1024
    assert after["clips_bytes"] - before["clips_bytes"] == 1000
    assert after["working_bytes"] - before["working_bytes"] == 2000
    assert after["total_bytes"] == after["originals_bytes"] + after["clips_bytes"] + after["working_bytes"] + after["models_bytes"]
    assert path.exists()


def test_free_up_space_keeps_clips_and_unfinished_work(client):
    _done, done_path = _project()
    _stopped, stopped_path = _project(status="cancelled")
    (done_path / "temp" / "junk.bin").write_bytes(b"\0" * 5000)
    promised = client.get("/api/storage").json()["freeable_bytes"]
    assert promised >= 1024 * 1024 + 5000
    freed = client.post("/api/storage/cleanup", json={"originals": True, "temp": True}).json()["freed_bytes"]
    assert freed == promised, "the button frees exactly what it said"
    assert client.get("/api/storage").json()["freeable_bytes"] == 0
    assert storage.source_file(done_path) is None
    assert not (done_path / "temp" / "junk.bin").exists()
    assert (done_path / "clips" / "01 - a.mp4").exists()
    assert storage.source_file(stopped_path) is not None
    detail = client.get(f"/api/projects/{_done}").json()
    assert detail["has_source"] is False


def test_choosing_a_limit_in_settings_applies_at_once(client):
    _pid, old = _project(age_days=40)
    _pid2, recent = _project(age_days=1)
    try:
        assert client.put("/api/settings", json={"keep_originals_days": 30}).status_code == 200
        assert storage.source_file(old) is None
        assert storage.source_file(recent) is not None
    finally:
        client.put("/api/settings", json={"keep_originals_days": 0})
