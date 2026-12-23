"""Where project files live, safe file names, disk usage and clean-up."""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
from pathlib import Path

from backend import config, db

SUBDIRS = ("source", "preview", "audio", "clips", "temp")

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def projects_root() -> Path:
    configured = db.get_setting("projects_dir")
    root = Path(configured).expanduser() if configured else config.DEFAULT_PROJECTS_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def new_project_dir(project_id: int) -> Path:
    path = projects_root() / str(project_id)
    for sub in SUBDIRS:
        (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def project_dir(project: dict) -> Path:
    if project.get("media_dir"):
        return Path(project["media_dir"])
    return projects_root() / str(project["id"])


def safe_filename(name: str, max_len: int = 80) -> str:
    """Make a title safe to use as a file name on Mac, Windows and Linux."""
    name = unicodedata.normalize("NFC", name or "")
    name = re.sub(r"\s+", " ", name)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "", name)
    name = re.sub(r" +", " ", name).strip().strip(".").strip()
    if len(name) > max_len:
        cut = name[:max_len]
        name = cut.rsplit(" ", 1)[0] if " " in cut[max_len // 2:] else cut
        name = name.strip().strip(".")
    if not name or name.upper().split(".")[0] in _WINDOWS_RESERVED:
        name = f"clip {name}".strip() if name else "clip"
    return name


def clip_filename(rank: int, title: str, ext: str = ".mp4") -> str:
    return f"{rank:02d} - {safe_filename(title)}{ext}"


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for dirpath, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += (Path(dirpath) / f).stat().st_size
            except OSError:
                pass
    return total


def free_bytes(path: Path | None = None) -> int:
    target = path or projects_root()
    while not target.exists() and target.parent != target:
        target = target.parent
    return shutil.disk_usage(target).free


def clear_temp(project_path: Path) -> None:
    temp = project_path / "temp"
    if temp.exists():
        shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True, exist_ok=True)


def project_dirs() -> list[Path]:
    """Every project folder: those the database knows (some may be in an earlier storage folder) and
    any other numbered folder in the current one."""
    found: dict[str, Path] = {}
    with db.db() as conn:
        for row in conn.execute("SELECT id, media_dir FROM projects"):
            path = project_dir(dict(row))
            found[str(path)] = path
    root = projects_root()
    for child in root.iterdir() if root.exists() else []:
        if child.is_dir() and child.name.isdigit():
            found.setdefault(str(child.resolve()), child.resolve())
    return [p for p in found.values() if p.exists()]


def clear_all_temp() -> None:
    for path in project_dirs():
        if (path / "temp").exists():
            clear_temp(path)


def usage() -> dict[str, int]:
    originals = clips = working = freeable = 0
    with db.db() as conn:
        rows = {str(project_dir(dict(r))): dict(r) for r in conn.execute("SELECT id, status, media_dir FROM projects")}
        busy = _busy_projects(conn)
    for path in project_dirs():
        o = dir_size(path / "source")
        c = dir_size(path / "clips")
        originals += o
        clips += c
        working += dir_size(path) - o - c
        row = rows.get(str(path))
        if row and row["id"] not in busy:
            freeable += dir_size(path / "temp") + (o if row["status"] == "done" else 0)
    models = dir_size(config.MODELS_DIR)
    return {
        "total_bytes": originals + clips + working + models,
        "originals_bytes": originals,
        "clips_bytes": clips,
        "working_bytes": working,
        "models_bytes": models,
        "freeable_bytes": freeable,
        "free_bytes": free_bytes(),
    }


def _busy_projects(conn) -> set[int]:
    return {r[0] for r in conn.execute("SELECT project_id FROM jobs WHERE status IN ('queued','running')")}


def delete_original(path: Path) -> int:
    src = path / "source"
    size = dir_size(src)
    for f in src.iterdir() if src.exists() else []:
        if f.is_file():
            f.unlink(missing_ok=True)
        else:
            shutil.rmtree(f, ignore_errors=True)
    return size


def free_up_space(originals: bool = True, temp: bool = True) -> int:
    """Delete original videos of finished projects and leftover temporary files. Clips stay."""
    freed = 0
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, status, media_dir FROM projects")]
        busy = _busy_projects(conn)
    for row in rows:
        if row["id"] in busy:
            continue
        path = project_dir(row)
        if temp:
            freed += dir_size(path / "temp")
            clear_temp(path)
        if originals and row["status"] == "done":
            freed += delete_original(path)
    return freed


def expire_originals(now: float | None = None) -> int:
    """Delete the original video of each finished project left alone for longer than the
    "Keep original videos" setting. Returns the bytes freed."""
    days = int(db.get_setting("keep_originals_days") or 0)
    if days <= 0:
        return 0
    cutoff = (now if now is not None else db.now()) - days * 86400
    freed = 0
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT p.id, p.media_dir, MAX(p.updated_at, COALESCE((SELECT MAX(c.updated_at) FROM clips c WHERE c.project_id = p.id), 0)) AS last_used "
            "FROM projects p WHERE p.status = 'done'"
        )]
        busy = _busy_projects(conn)
    for row in rows:
        if row["id"] in busy or row["last_used"] > cutoff:
            continue
        path = project_dir(row)
        if source_file(path) is not None:
            freed += delete_original(path)
    return freed


_UNFINISHED = re.compile(r"\.(part|ytdl|tmp|temp)$|\.part-Frag\d+|\.f\d+[-\w]*\.|\.temp\.", re.I)


def source_file(project_path: Path) -> Path | None:
    """The finished original video in a project, ignoring half-downloaded and in-between files."""
    src = project_path / "source"
    if not src.exists():
        return None
    for f in sorted(src.iterdir()):
        if f.is_file() and not f.name.startswith(".") and not _UNFINISHED.search(f.name) and f.stat().st_size > 0:
            return f
    return None


def delete_project_files(project_path: Path) -> int:
    size = dir_size(project_path)
    if project_path.exists() and is_inside(project_path, projects_root()):
        shutil.rmtree(project_path, ignore_errors=True)
    elif project_path.exists():
        # The project was stored in an older storage folder; only remove our own subfolders.
        for sub in (*SUBDIRS, ):
            shutil.rmtree(project_path / sub, ignore_errors=True)
        for f in project_path.glob("*.json"):
            f.unlink(missing_ok=True)
        try:
            project_path.rmdir()
        except OSError:
            pass
    return size
