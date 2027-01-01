"""The desktop app: its state for the page, requests the page passes on to it, and the two endpoints the
desktop app itself uses (with the secret it started us with). See services/desktop.py."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from backend import config, db
from backend.api.common import fail
from backend.models import Out
from backend.services import datafolder, desktop, notify

router = APIRouter(prefix="/api/desktop", tags=["desktop"])


class UpdateOut(Out):
    state: Literal["idle", "checking", "none", "available", "downloading", "installing", "error", "off"]
    version: Optional[str] = None
    notes: Optional[str] = None
    progress: Optional[float] = None  # 0 to 1 while downloading, when the size is known
    error: Optional[str] = None


class TaskOut(Out):
    kind: Literal["bring_over", "move"]
    source: str
    target: str
    state: Literal["running", "done", "failed"]
    copied_bytes: int
    total_bytes: int
    error: Optional[str] = None


class DesktopOut(Out):
    desktop: bool  # running inside the desktop app
    connected: bool  # the desktop app is answering (it asks for work every 2 seconds)
    version: str
    system: Literal["mac", "windows", "linux"]
    autostart: Optional[bool] = None
    update: UpdateOut
    data_dir: str
    default_data_dir: str
    task: Optional[TaskOut] = None


class OldFolderOut(Out):
    path: str
    projects: int
    size_bytes: int
    in_use: bool


class BringOverOut(Out):
    can_bring_over: bool  # False once there are projects here
    folders: list[OldFolderOut]
    task: Optional[TaskOut] = None


class AutostartIn(BaseModel):
    enabled: bool


class FolderIn(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class PickIn(BaseModel):
    purpose: Literal["data_folder", "old_data", "projects_folder", "watch_folder"]


class PickOut(Out):
    id: int


class PickResult(Out):
    done: bool
    path: Optional[str] = None


def _system() -> Literal["mac", "windows", "linux"]:
    return "mac" if sys.platform == "darwin" else "windows" if sys.platform == "win32" else "linux"


def _need_desktop() -> None:
    if not desktop.enabled():
        raise fail("not_now", message="This only works in the desktop app.")


def _task() -> Optional[TaskOut]:
    t = datafolder.current()
    return TaskOut(**{k: t[k] for k in TaskOut.model_fields}) if t else None


def _project_count() -> int:
    with db.db() as conn:
        return conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]


def busy() -> Optional[str]:
    """What's running that a data move must wait for, in words; None if nothing."""
    with db.db() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')").fetchone()[0]
        exports = conn.execute("SELECT COUNT(*) FROM exports WHERE status IN ('queued', 'running')").fetchone()[0]
    if jobs:
        return "the clips being made"
    if exports:
        return "the exports in the queue"
    return None


@router.get("", response_model=DesktopOut)
def get_desktop() -> DesktopOut:
    s = desktop.status()
    return DesktopOut(
        desktop=s["desktop"], connected=s["connected"], version=config.APP_VERSION, system=_system(),
        autostart=s["autostart"], update=UpdateOut(**s["update"]), data_dir=str(config.DATA_DIR),
        default_data_dir=str(config.user_data_dir()), task=_task(),
    )


@router.put("/autostart", response_model=DesktopOut)
def set_autostart(body: AutostartIn) -> DesktopOut:
    _need_desktop()
    desktop.queue("set_autostart", enabled=body.enabled)
    return get_desktop()


@router.post("/update/check", response_model=DesktopOut)
def check_update() -> DesktopOut:
    _need_desktop()
    desktop.queue("check_update")
    return get_desktop()


@router.post("/update/install", response_model=DesktopOut)
def install_update() -> DesktopOut:
    """Restart to update: the desktop app downloads it, checks its signature, then restarts into it."""
    _need_desktop()
    if not desktop.can_install():
        raise fail("not_now", message="There's no update to install right now.")
    desktop.queue("install_update")
    return get_desktop()


@router.post("/pick-folder", response_model=PickOut)
def pick_folder(body: PickIn) -> PickOut:
    _need_desktop()
    titles = {"data_folder": "Choose where ClipMaker keeps its data",
              "old_data": "Choose the browser version's data folder",
              "projects_folder": "Choose where new videos are stored",
              "watch_folder": "Choose a folder to watch for new videos"}
    return PickOut(id=desktop.queue("pick_folder", title=titles[body.purpose]))


@router.get("/pick-folder/{request_id}", response_model=PickResult)
def pick_result(request_id: int) -> PickResult:
    done, path = desktop.pick_result(request_id)
    return PickResult(done=done, path=path)


@router.get("/bring-over", response_model=BringOverOut)
def bring_over_status() -> BringOverOut:
    _need_desktop()
    count = _project_count()
    folders = [] if count else [d for d in (datafolder.describe(f) for f in datafolder.find_browser_folders()) if d]
    return BringOverOut(can_bring_over=count == 0, folders=[OldFolderOut(**f) for f in folders], task=_task())


@router.post("/bring-over", response_model=BringOverOut)
def bring_over(body: FolderIn) -> BringOverOut:
    _need_desktop()
    try:
        datafolder.bring_over(Path(body.path).expanduser(), _project_count(), then=lambda: desktop.queue("restart"))
    except ValueError as exc:
        raise fail("not_now", message=str(exc))
    return BringOverOut(can_bring_over=True, folders=[], task=_task())


@router.post("/move", response_model=DesktopOut)
def move_data(body: FolderIn) -> DesktopOut:
    _need_desktop()
    try:
        datafolder.move_to(Path(body.path), busy(), then=lambda: desktop.queue("restart"))
    except ValueError as exc:
        raise fail("not_now", message=str(exc))
    return get_desktop()


# --- for the desktop app itself --------------------------------------------------------------------

class ShellReport(BaseModel):
    autostart: Optional[bool] = None
    focused: Optional[bool] = None
    shell_version: Optional[str] = Field(None, max_length=40)
    update: Optional[dict] = None
    folder_pick: Optional[dict] = None


def _shell(token: Optional[str]) -> None:
    if not desktop.token_ok(token):
        raise HTTPException(status_code=403, detail="Forbidden")


def tray_status() -> str:
    with db.db() as conn:
        making = conn.execute("SELECT COUNT(DISTINCT project_id) FROM jobs WHERE status IN ('queued', 'running')"
                              " AND kind IN ('process', 'more', 'refind')").fetchone()[0]
        exporting = conn.execute("SELECT COUNT(*) FROM exports WHERE status IN ('queued', 'running')"
                                 " AND kind = 'export'").fetchone()[0]
    parts = []
    if making:
        parts.append(f"Making clips from {making} video{'' if making == 1 else 's'}")
    if exporting:
        parts.append(f"{exporting} export{'' if exporting == 1 else 's'} in the queue")
    return " · ".join(parts) or "Nothing running"


@router.get("/shell/poll", include_in_schema=False)
def shell_poll(x_clipmaker_shell: Optional[str] = Header(None)) -> dict:
    _shell(x_clipmaker_shell)
    return {"commands": desktop.take_commands(), "notifications": notify.take_new(), "tray": {"status": tray_status()}}


@router.post("/shell/report", include_in_schema=False)
def shell_report(body: ShellReport, x_clipmaker_shell: Optional[str] = Header(None)) -> dict:
    _shell(x_clipmaker_shell)
    desktop.report(body.model_dump(exclude_none=True))
    return {"ok": True}
