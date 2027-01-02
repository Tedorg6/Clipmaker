"""The desktop app's data folder: bringing projects over from the browser version, and moving the folder.

Both copy a data folder (the database, projects, speech models, brand kit files and sounds) and then rewrite the
file paths the database keeps, which are full paths. Nothing is deleted until the copy is complete and in use:

- Bringing over copies from the browser version's folder and leaves that folder as it was. The copied database
  waits next to the live one as clipmaker.db.incoming and takes its place when the desktop app restarts the
  back end (see take_incoming), before anything opens it.
- Moving copies to the new folder, points location.json (in the usual per-user folder) at it, and restarts.
  After the restart, the new back end deletes what it copied from the old folder (see finish_move).
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from backend import config

log = logging.getLogger(__name__)

DB_NAME = "clipmaker.db"
INCOMING = DB_NAME + ".incoming"
FOLDERS = ("projects", "models", "shared", "sounds")  # copied as they are
FILES = (".api_key", ".secrets.json")  # the API key and account tokens, when the system keychain wasn't available
PATH_COLUMNS = (
    ("projects", "media_dir"),
    ("transcripts", "path"),
    ("clips", "output_path"),
    ("clips", "srt_path"),
    ("assets", "path"),
    ("exports", "path"),
    ("exports", "srt_path"),
)
BROWSER_LIST = "browser-versions.json"  # in user_data_dir(): data folders the browser version has used


@dataclass
class Task:
    kind: str  # bring_over | move
    source: str
    target: str
    state: str = "running"  # running | done | failed
    copied_bytes: int = 0
    total_bytes: int = 0
    error: Optional[str] = None
    started_at: float = field(default_factory=time.time)


_lock = threading.Lock()
_task: Optional[Task] = None


def current() -> Optional[dict]:
    with _lock:
        return asdict(_task) if _task else None


# --- finding and describing data folders ---------------------------------------------------------

def remember_browser_folder() -> None:
    """The browser version notes where its data folder is, so the desktop app can offer to bring it over."""
    if config.DESKTOP or os.environ.get("CLIPMAKER_DATA"):
        return  # only the browser version's own folder, never a test or custom folder
    try:
        home = config.user_data_dir()
        path = home / BROWSER_LIST
        known = _read_list(path)
        here = str(config.DATA_DIR)
        if here in known:
            return
        home.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"folders": [here, *known][:10]}), encoding="utf-8")
    except OSError:
        pass


def _read_list(path: Path) -> list[str]:
    try:
        folders = json.loads(path.read_text(encoding="utf-8")).get("folders", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [f for f in folders if isinstance(f, str)]


SKIP_DIRS = {"node_modules", ".venv", "venv", "Library", "AppData", "site-packages", "__pycache__", "$RECYCLE.BIN"}


def find_browser_folders(max_dirs: int = 6000) -> list[Path]:
    """Data folders of the browser version on this computer: the ones it noted, and any in the usual places
    (a ClipMaker folder with a `data/clipmaker.db` in the home folder, Desktop, Downloads or Documents)."""
    found: list[Path] = [Path(p) for p in _read_list(config.user_data_dir() / BROWSER_LIST)]
    home = Path.home()
    seen = 0
    for base in (home, home / "Desktop", home / "Downloads", home / "Documents"):
        stack = [(base, 0)]
        while stack and seen < max_dirs:
            folder, depth = stack.pop()
            seen += 1
            if (folder / "backend" / "main.py").is_file() and (folder / "data" / DB_NAME).is_file():
                found.append(folder / "data")
                continue
            if depth >= 3:
                continue
            try:
                children = [c for c in folder.iterdir() if c.is_dir() and not c.is_symlink()]
            except OSError:
                continue
            stack.extend((c, depth + 1) for c in children if not c.name.startswith(".") and c.name not in SKIP_DIRS)
    out: list[Path] = []
    for f in found:
        try:
            f = f.resolve()
        except OSError:
            continue
        if f not in out and f != config.DATA_DIR and (f / DB_NAME).is_file():
            out.append(f)
    return out


def describe(folder: Path) -> Optional[dict]:
    db_path = folder / DB_NAME
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return {"path": str(folder), "projects": projects, "size_bytes": copy_size(folder), "in_use": in_use(folder)}


def in_use(folder: Path) -> bool:
    """True if a ClipMaker is running on that folder right now."""
    try:
        port = int(json.loads((folder / "running.json").read_text())["port"])
        with urllib.request.urlopen(f"http://{config.HOST}:{port}/api/ping", timeout=2) as resp:
            return json.loads(resp.read()).get("app") == config.APP_NAME
    except Exception:
        return False


def _files(folder: Path) -> Iterable[Path]:
    for name in FOLDERS:
        root = folder / name
        if root.is_dir() and not root.is_symlink():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
                for f in filenames:
                    p = Path(dirpath) / f
                    if not p.is_symlink():
                        yield p
    for name in FILES:
        if (folder / name).is_file():
            yield folder / name


def copy_size(folder: Path) -> int:
    total = (folder / DB_NAME).stat().st_size if (folder / DB_NAME).is_file() else 0
    for p in _files(folder):
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total


# --- copying ------------------------------------------------------------------------------------

def copy_folder(src: Path, dst: Path, db_name: str, progress: Callable[[int], None]) -> None:
    """Copy a data folder's contents into dst (the database as `db_name`), then rewrite its paths."""
    dst.mkdir(parents=True, exist_ok=True)
    tmp = dst / (db_name + ".part")
    tmp.unlink(missing_ok=True)
    source = sqlite3.connect(f"file:{(src / DB_NAME).as_posix()}?mode=ro", uri=True, timeout=30)
    target = sqlite3.connect(tmp)
    try:
        source.backup(target)  # a consistent copy, even of a database in use
    finally:
        target.close()
        source.close()
    progress(tmp.stat().st_size)
    for p in _files(src):
        out = dst / p.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        rel = p.relative_to(src)
        if rel.parts[0] == "models" and out.exists() and out.stat().st_size == p.stat().st_size:
            progress(p.stat().st_size)  # a speech model file that's already there
            continue
        shutil.copy2(p, out)
        if p.name in FILES and os.name != "nt":
            out.chmod(0o600)
        progress(p.stat().st_size)
    rewrite_paths(tmp, src, dst)
    tmp.replace(dst / db_name)


def rewrite_paths(db_path: Path, old: Path, new: Path) -> int:
    """Point the database's file paths inside `old` at the same place inside `new`. Returns how many changed."""
    old_s, new_s = str(old), str(new)
    changed = 0
    conn = sqlite3.connect(db_path)
    try:
        for table, column in PATH_COLUMNS:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue
            for sep in (os.sep, "/") if os.sep != "/" else ("/",):
                cur = conn.execute(
                    f"UPDATE {table} SET {column} = ? || substr({column}, ?) WHERE substr({column}, 1, ?) = ?",
                    (new_s + sep, len(old_s) + 2, len(old_s) + 1, old_s + sep),
                )
                changed += cur.rowcount
            changed += conn.execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ?", (new_s, old_s)).rowcount
        row = conn.execute("SELECT value FROM settings WHERE key='projects_dir'").fetchone()
        if row:
            value = json.loads(row[0])
            if isinstance(value, str) and (value == old_s or value.startswith(old_s + os.sep)):
                conn.execute("UPDATE settings SET value=? WHERE key='projects_dir'",
                             (json.dumps(new_s + value[len(old_s):]),))
                changed += 1
        conn.commit()
    finally:
        conn.close()
    return changed


def _run(task: Task, work: Callable[[Callable[[int], None]], None], then: Callable[[], None]) -> None:
    def progress(n: int) -> None:
        with _lock:
            task.copied_bytes += n

    try:
        work(progress)
        with _lock:
            task.state = "done"
        then()
    except Exception as exc:
        log.exception("%s didn't finish", task.kind)
        with _lock:
            task.state = "failed"
            task.error = str(exc) if isinstance(exc, (OSError, ValueError)) else "Something went wrong while copying."


def _start(kind: str, source: Path, target: Path, work, then) -> dict:
    global _task
    with _lock:
        if _task and _task.state == "running":
            raise ValueError("ClipMaker is already copying your data. Wait for it to finish.")
        _task = Task(kind=kind, source=str(source), target=str(target), total_bytes=copy_size(source))
        task = _task
    threading.Thread(target=_run, args=(task, work, then), name=kind, daemon=True).start()
    return asdict(task)


def _check_space(source: Path, target: Path) -> None:
    need = copy_size(source)
    probe = target if target.exists() else next((p for p in target.parents if p.exists()), target.anchor)
    free = shutil.disk_usage(probe).free
    if free < need * 1.05 + 200 * 1024**2:
        raise ValueError(f"There isn't enough free space there: it needs {need / 1024**3:.1f} GB and "
                         f"{free / 1024**3:.1f} GB is free.")


# --- bringing over from the browser version -----------------------------------------------------

def bring_over(source: Path, project_count: int, then: Callable[[], None]) -> dict:
    source = source.resolve()
    if not (source / DB_NAME).is_file():
        raise ValueError("That folder doesn't have ClipMaker's data in it (no clipmaker.db).")
    if source == config.DATA_DIR:
        raise ValueError("That's the folder ClipMaker is already using.")
    if project_count:
        raise ValueError("There are projects here already, so ClipMaker can't bring others over.")
    if in_use(source):
        raise ValueError("The browser version is still running. Close its window first, then try again.")
    _check_space(source, config.DATA_DIR)
    return _start("bring_over", source, config.DATA_DIR,
                  lambda progress: copy_folder(source, config.DATA_DIR, INCOMING, progress), then)


def take_incoming() -> bool:
    """At start, before the database is opened: put a brought-over database in place. Returns True if it did."""
    incoming = config.DATA_DIR / INCOMING
    if not incoming.is_file():
        return False
    live = config.DATA_DIR / DB_NAME
    for suffix in ("-wal", "-shm"):
        (config.DATA_DIR / (DB_NAME + suffix)).unlink(missing_ok=True)
    if live.exists():
        live.replace(config.DATA_DIR / "clipmaker-before-bringing-over.db")
    incoming.replace(live)
    log.info("brought over a database from the browser version")
    return True


# --- moving the data folder ---------------------------------------------------------------------

def move_to(target: Path, busy: Optional[str], then: Callable[[], None]) -> dict:
    target = target.expanduser()
    if not target.is_absolute():
        raise ValueError("Choose a full folder path.")
    target = target.resolve()
    here = config.DATA_DIR
    if busy:
        raise ValueError(f"Wait for {busy} to finish first.")
    if target == here:
        raise ValueError("That's the folder ClipMaker is already using.")
    if here in target.parents:
        raise ValueError("Choose a folder outside the current data folder.")
    if target.exists() and any(p.name not in (".DS_Store", "desktop.ini") for p in target.iterdir()):
        raise ValueError("Choose an empty folder (or a new one). That folder has files in it.")
    home = config.user_data_dir().resolve()
    if target != home and home in target.parents:
        raise ValueError("Choose a folder outside ClipMaker's own app folder.")
    _check_space(here, target)

    def work(progress: Callable[[int], None]) -> None:
        copy_folder(here, target, DB_NAME, progress)
        home.mkdir(parents=True, exist_ok=True)
        pointer = {"moved_from": str(here)}
        if target != home:
            pointer["data_dir"] = str(target)
        tmp = home / (config.LOCATION_FILE + ".part")
        tmp.write_text(json.dumps(pointer), encoding="utf-8")
        tmp.replace(home / config.LOCATION_FILE)

    return _start("move", here, target, work, then)


def finish_move() -> None:
    """After a move and restart: delete what was copied from the old folder. Leaves anything else there."""
    home = config.user_data_dir()
    path = home / config.LOCATION_FILE
    try:
        pointer = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    old = pointer.get("moved_from")
    if not isinstance(old, str) or Path(old).resolve() == config.DATA_DIR or not (config.DATA_DIR / DB_NAME).is_file():
        return
    old_dir = Path(old)
    for name in FOLDERS + ("tools", "logs"):
        shutil.rmtree(old_dir / name, ignore_errors=True)
    for name in (DB_NAME, DB_NAME + "-wal", DB_NAME + "-shm", "running.json", *FILES):
        (old_dir / name).unlink(missing_ok=True)
    for f in old_dir.glob("clipmaker-before-*.db"):
        f.unlink(missing_ok=True)
    if old_dir != home.resolve():
        try:
            old_dir.rmdir()  # only if nothing else is left in it
        except OSError:
            pass
    pointer.pop("moved_from", None)
    if pointer:
        path.write_text(json.dumps(pointer), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)
    log.info("finished moving the data folder from %s", old_dir)


def reset_for_tests() -> None:
    global _task
    with _lock:
        _task = None
