"""The watch folder: any video that appears in a folder you chose is made into clips with your default settings.

It runs in the worker process and looks every few seconds. A file is taken only once its size and time have stopped
changing for a while and it can be opened (a big copy takes minutes, and on Windows the file is locked until it's
done). The video is copied into a project: the file in the folder is never changed, moved or deleted. Each file is
remembered (in watched_files) so a restart doesn't add it again; files already in the folder when it was chosen are
left alone."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from backend import config, db
from backend.errors import ClipMakerError
from backend.models import ClipOptions
from backend.services import notify, storage

log = logging.getLogger("clipmaker.watch")

LOOK_EVERY = 3.0   # seconds between looks
STILL_FOR = 10.0   # a file must stay the same size and time this long before it's taken
# Names browsers and copy tools give files that aren't finished yet.
UNFINISHED = (".part", ".crdownload", ".download", ".tmp", ".partial", ".opdownload")


def folder() -> Optional[Path]:
    value = db.get_setting("watch_folder")
    return Path(value) if value else None


def problem_with(path: Path) -> Optional[str]:
    """Why this folder can't be watched, in plain words; None if it can."""
    if not path.is_absolute():
        return "Choose a whole folder path, such as one starting with / or C:\\."
    if not path.is_dir():
        return "That folder doesn't exist."
    resolved = path.resolve()
    for own in (config.DATA_DIR.resolve(), storage.projects_root().resolve()):
        if resolved == own or own in resolved.parents or resolved in own.parents:
            return "Choose a folder outside ClipMaker's own folders, where its copies of your videos are kept."
    try:
        next(path.iterdir(), None)
    except OSError:
        return "ClipMaker isn't allowed to look in that folder."
    return None


def candidates(path: Path) -> list[Path]:
    """Videos directly in the folder (not in folders inside it), skipping hidden and unfinished files."""
    out = []
    try:
        entries = list(path.iterdir())
    except OSError:
        return out
    for f in entries:
        name = f.name
        if name.startswith((".", "~$")) or name.lower().endswith(UNFINISHED):
            continue
        if f.suffix.lower() not in config.UPLOAD_EXTENSIONS:
            continue
        try:
            if f.is_file() and not f.is_symlink():
                out.append(f)
        except OSError:
            continue
    return sorted(out)


def _stat(f: Path) -> Optional[tuple[int, float]]:
    try:
        st = f.stat()
    except OSError:
        return None
    return st.st_size, st.st_mtime


def note_what_is_there(path: Path) -> int:
    """When a folder is chosen: remember the videos already in it, so only new ones are made into clips."""
    n = 0
    with db.db() as conn:
        for f in candidates(path):
            st = _stat(f)
            if st is None:
                continue
            conn.execute(
                "INSERT INTO watched_files(path, size, mtime, status, seen_at) VALUES(?,?,?,?,?)"
                " ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime=excluded.mtime, status=excluded.status,"
                " note='', project_id=NULL, seen_at=excluded.seen_at",
                (str(f), st[0], st[1], "there_before", db.now()),
            )
            n += 1
    return n


def _known(f: Path, st: tuple[int, float]) -> bool:
    with db.db() as conn:
        row = conn.execute("SELECT size, mtime FROM watched_files WHERE path=?", (str(f),)).fetchone()
    return bool(row and row["size"] == st[0] and abs(row["mtime"] - st[1]) < 1e-3)


def _remember(f: Path, st: tuple[int, float], status: str, project_id: Optional[int] = None, note: str = "") -> None:
    with db.db() as conn:
        conn.execute(
            "INSERT INTO watched_files(path, size, mtime, status, project_id, note, seen_at) VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime=excluded.mtime, status=excluded.status,"
            " project_id=excluded.project_id, note=excluded.note, seen_at=excluded.seen_at",
            (str(f), st[0], st[1], status, project_id, note, db.now()),
        )


def _opens(f: Path) -> bool:
    try:
        with open(f, "rb") as fh:
            fh.read(1)
        return True
    except OSError:
        return False


@dataclass
class _Seen:
    size: int
    mtime: float
    since: float  # when it was first seen at this size and time


class Watcher:
    """One look at a time; `clock` and `add` can be replaced in tests."""

    def __init__(self, add: Optional[Callable[[Path, ClipOptions], int]] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.seen: dict[str, _Seen] = {}
        self.clock = clock
        self.add = add or _add_to_queue

    def look(self) -> list[int]:
        """Add every file that has settled; returns the projects made."""
        path = folder()
        if path is None or not path.is_dir():
            self.seen.clear()
            return []
        now = self.clock()
        made = []
        present = set()
        for f in candidates(path):
            key = str(f)
            present.add(key)
            st = _stat(f)
            if st is None or st[0] == 0 or _known(f, st):
                continue
            before = self.seen.get(key)
            if before is None or (before.size, before.mtime) != st:
                self.seen[key] = _Seen(st[0], st[1], now)  # new, or still being copied
                continue
            if now - before.since < STILL_FOR or not _opens(f):
                continue
            del self.seen[key]
            options = ClipOptions(**(db.get_setting("default_options") or {}))
            try:
                pid = self.add(f, options)
            except ClipMakerError as exc:
                why = f"{exc.friendly.title} {exc.friendly.message}"
                log.info("watch folder: skipped %s: %s", f.name, why)
                _remember(f, st, "skipped", note=why)
                notify.add("failed", "Couldn't use a video from the watch folder",
                           f"{notify.quote(f.name)}: {exc.friendly.title}", "/settings#watch-folder")
                continue
            except OSError as exc:  # it went away, or can't be read: look again later
                log.info("watch folder: couldn't copy %s: %s", f.name, exc)
                continue
            log.info("watch folder: added %s as project %s", f.name, pid)
            _remember(f, st, "added", project_id=pid)
            made.append(pid)
        for key in list(self.seen):
            if key not in present:
                del self.seen[key]
        return made


def _add_to_queue(f: Path, options: ClipOptions) -> int:
    from backend.pipeline import intake

    return intake.add_local_file(f, options)


def run(stop: threading.Event) -> None:
    """The worker's watch-folder thread."""
    watcher = Watcher()
    while not stop.is_set():
        try:
            watcher.look()
        except Exception:  # never let one odd file stop the watching
            log.exception("watch folder: a look failed")
        stop.wait(LOOK_EVERY)


def recent(limit: int = 8) -> list[dict]:
    with db.db() as conn:
        rows = conn.execute(
            "SELECT path, status, project_id, note, seen_at FROM watched_files WHERE status != 'there_before'"
            " ORDER BY seen_at DESC LIMIT ?", (limit,)).fetchall()
    return [{"name": Path(r["path"]).name, "status": r["status"], "project_id": r["project_id"], "note": r["note"],
             "seen_at": r["seen_at"]} for r in rows]
