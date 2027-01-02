"""The background worker process. It does all the heavy work so the web page never freezes.

It exits as soon as the app that started it goes away (its stdin pipe closes), stopping
any ffmpeg or yt-dlp it started.
"""

from __future__ import annotations

import logging
import os
import threading
import time

from backend import config, db, logsetup
from backend.pipeline import exports, runner
from backend.services import posting, proc, storage, watch

log = logging.getLogger("clipmaker.worker")
stop = threading.Event()


def _watch_parent(pipe: int) -> None:
    proc.wait_for_pipe_close(pipe)
    log.info("parent gone; stopping")
    stop.set()
    proc.kill_all()
    os._exit(0)


def _lane(kinds: tuple[str, ...]) -> None:
    while not stop.is_set():
        job = runner.claim(kinds)
        if job is None:
            stop.wait(0.5)
            continue
        log.info("starting job %s (%s) for project %s", job["id"], job["kind"], job["project_id"])
        runner.run_job(job)
        log.info("finished job %s", job["id"])


def _expire_originals() -> None:
    """Apply the "Keep original videos" setting (checked at start and then every hour)."""
    try:
        freed = storage.expire_originals()
        if freed:
            log.info("deleted old original videos: %.0f MB", freed / 1024**2)
    except Exception:
        log.exception("couldn't delete old original videos")


def main() -> None:
    config.ensure_dirs()
    logsetup.setup("worker")
    db.migrate()
    runner.mark_interrupted()
    exports.resume_interrupted()
    if os.environ.get("CLIPMAKER_WORKER_WATCH_STDIN", "1") == "1":
        threading.Thread(target=_watch_parent, args=(proc.take_stdin(),), name="parent-watch", daemon=True).start()
    lanes = [
        threading.Thread(target=_lane, args=(("process", "more", "refind", "speakers"),), name="projects", daemon=True),
        threading.Thread(target=_lane, args=(("render",),), name="single-clips", daemon=True),
        # Exports from the editor, one at a time; quick previews and covers beside them, so they never wait.
        threading.Thread(target=exports.lane, args=(exports.EXPORT_KINDS, stop), name="exports", daemon=True),
        threading.Thread(target=exports.lane, args=(exports.QUICK_KINDS, stop), name="quick-previews", daemon=True),
        threading.Thread(target=watch.run, args=(stop,), name="watch-folder", daemon=True),
        # Posting: one post at a time, and the checks on posts whose outcome wasn't clear (brief section 16).
        threading.Thread(target=posting.lane, args=(stop,), name="posting", daemon=True),
    ]
    for t in lanes:
        t.start()
    log.info("worker ready")
    next_sweep = 0.0
    try:
        while not stop.wait(1.0):
            if time.monotonic() >= next_sweep:
                next_sweep = time.monotonic() + 3600
                _expire_originals()
    except KeyboardInterrupt:
        pass
    proc.kill_all()
    log.info("worker stopped")
    proc.exit_now(0)


if __name__ == "__main__":
    main()
