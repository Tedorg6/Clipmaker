"""The background worker process. It does all the heavy work so the web page never freezes.

It exits as soon as the app that started it goes away (its stdin pipe closes), stopping
any ffmpeg or yt-dlp it started.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time

from backend import config, db, logsetup
from backend.pipeline import runner
from backend.services import proc, storage

log = logging.getLogger("clipmaker.worker")
stop = threading.Event()


def _watch_parent() -> None:
    try:
        sys.stdin.buffer.read()  # returns when the parent closes the pipe or dies
    except Exception:
        pass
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
    if os.environ.get("CLIPMAKER_WORKER_WATCH_STDIN", "1") == "1":
        threading.Thread(target=_watch_parent, name="parent-watch", daemon=True).start()
    lanes = [
        threading.Thread(target=_lane, args=(("process", "more"),), name="projects", daemon=True),
        threading.Thread(target=_lane, args=(("render",),), name="single-clips", daemon=True),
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


if __name__ == "__main__":
    main()
