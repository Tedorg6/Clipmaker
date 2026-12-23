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


def clear_all_temp() -> None:
    root = projects_root()
    for child in root.iterdir() if root.exists() else []:
        if child.is_dir() and (child / "temp").exists():
            clear_temp(child)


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
