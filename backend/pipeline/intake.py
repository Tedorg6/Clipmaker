"""Making a new project: from a link, an uploaded file or a file on this computer (the watch folder), each then
waiting in the queue. Used by the web process (the New screen) and the worker (the watch folder)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from backend import config, db
from backend.errors import ClipMakerError, disk_full
from backend.models import ClipOptions, VideoInfo
from backend.pipeline import runner
from backend.services import ffmpeg, storage


def create_project(source_type: str, url: Optional[str], title: str, options: ClipOptions,
                   duration: float = 0.0, channel: str = "") -> int:
    with db.db() as conn:
        cur = conn.execute(
            "INSERT INTO projects(source_type, source_url, title, channel, duration, status, options, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (source_type, url, title, channel, duration, "queued", options.model_dump_json(), db.now(), db.now()),
        )
        pid = int(cur.lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
    return pid


def project_dir(pid: int) -> Path:
    with db.db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    return storage.project_dir(dict(row))


def add_link(url: str, options: ClipOptions, info: Optional[VideoInfo] = None) -> int:
    """A project for a link that has been checked with fetch.check_url, waiting in the queue."""
    pid = create_project("link", url, info.title if info else "", options,
                         duration=info.duration if info else 0.0, channel=info.channel if info else "")
    if info:
        (project_dir(pid) / "info.json").write_text(info.model_dump_json(), encoding="utf-8")
    runner.enqueue(pid, "process")
    return pid


def check_video(path: Path) -> None:
    """Refuse anything that isn't really a video (whatever its name says)."""
    try:
        data = ffmpeg.probe_json(path, timeout=60)
    except Exception as exc:
        raise ClipMakerError("not_a_video", details=str(exc)[:500])
    streams = data.get("streams") or []
    has_video = any(s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1 for s in streams)
    duration = float((data.get("format") or {}).get("duration") or 0)
    if not has_video or duration <= 0.5:
        raise ClipMakerError("not_a_video", details="no video stream or zero length")


def add_local_file(src: Path, options: ClipOptions, title: str = "") -> int:
    """Copy a video from this computer into a new project (the original stays where it is), check it really is a
    video, and put it in the queue. Raises ClipMakerError (and leaves nothing behind) if it can't be used."""
    ext = src.suffix.lower()
    if ext not in config.UPLOAD_EXTENSIONS:
        raise ClipMakerError("not_a_video", details=src.name)
    size = src.stat().st_size
    if size > config.MAX_UPLOAD_BYTES:
        raise ClipMakerError("too_big", message=f"The limit is {config.MAX_UPLOAD_BYTES // 1024**3} GB.")
    if storage.free_bytes() < size * 2.5:
        raise ClipMakerError("disk_full", message=disk_full(int(size * 2.5), storage.free_bytes()).message)
    pid = create_project("file", None, (title or src.stem)[:200] or "Video", options)
    try:
        target = project_dir(pid) / "source" / f"upload{ext}"
        shutil.copyfile(src, target)
        check_video(target)
    except BaseException:
        delete_project(pid)
        raise
    runner.enqueue(pid, "process")
    return pid


def delete_project(project_id: int) -> int:
    """Stop whatever is running for it and remove its folder. Returns the bytes freed."""
    import time

    runner.request_cancel(project_id)
    with db.db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            return 0
        row = dict(row)
    # Give a running job a moment to notice the cancel before files disappear.
    for _ in range(50):
        with db.db() as conn:
            running = conn.execute("SELECT COUNT(*) FROM jobs WHERE project_id=? AND status='running'", (project_id,)).fetchone()[0]
        if not running:
            break
        time.sleep(0.1)
    freed = storage.delete_project_files(storage.project_dir(row))
    with db.db() as conn:
        conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
    return freed

