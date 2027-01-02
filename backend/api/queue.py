"""The queue: videos waiting to be made into clips, one at a time, in the order you choose. Several links at once,
several dropped files and the watch folder all add to it. Each item is a project whose job is working, waiting or
paused; it survives a restart (see runner.mark_interrupted)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend import db
from backend.api.common import _thumb_url, fail, get_project_row, job_out
from backend.errors import ClipMakerError
from backend.models import ActionResult, ClipOptions, JobOut, Out
from backend.pipeline import fetch, intake, runner
from backend.services import storage, watch

router = APIRouter(prefix="/api/queue", tags=["queue"])

MAX_LINKS = 50


class QueueItem(Out):
    project_id: int
    title: str
    source_type: str
    source_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    state: str  # working | waiting | paused
    job: JobOut
    from_watch_folder: bool = False


class QueueOut(Out):
    items: list[QueueItem]


class AddLinksRequest(BaseModel):
    urls: list[str] = Field(..., min_length=1, max_length=MAX_LINKS)
    options: ClipOptions = Field(default_factory=ClipOptions)


class LinkProblem(Out):
    url: str
    message: str


class AddLinksOut(Out):
    added: list[int]
    problems: list[LinkProblem]


class OrderRequest(BaseModel):
    project_ids: list[int] = Field(..., max_length=1000)


def queue_items() -> list[QueueItem]:
    with db.db() as conn:
        rows = conn.execute(
            "SELECT j.*, p.title AS p_title, p.source_type AS p_source_type, p.source_url AS p_source_url,"
            " p.media_dir AS p_media_dir, (w.path IS NOT NULL) AS p_watched"
            " FROM jobs j JOIN projects p ON p.id = j.project_id"
            " LEFT JOIN watched_files w ON w.project_id = p.id"
            " WHERE j.kind IN ('process','more','refind','speakers') AND j.status IN ('running','queued','held')"
            " ORDER BY j.status != 'running', j.position, j.id"
        ).fetchall()
        out = []
        for r in rows:
            r = dict(r)
            project = {"id": r["project_id"], "media_dir": r["p_media_dir"]}
            state = {"running": "working", "queued": "waiting", "held": "paused"}[r["status"]]
            out.append(QueueItem(
                project_id=r["project_id"], title=r["p_title"], source_type=r["p_source_type"],
                source_url=r["p_source_url"], thumbnail_url=_thumb_url(project, storage.project_dir(project)),
                state=state, job=job_out(r), from_watch_folder=bool(r["p_watched"]),
            ))
        return out


@router.get("", response_model=QueueOut)
def get_queue() -> QueueOut:
    return QueueOut(items=queue_items())


@router.post("/links", response_model=AddLinksOut)
def add_links(body: AddLinksRequest) -> AddLinksOut:
    """Several links at once, each checked like a single one. Lines that aren't links, or are already waiting,
    are reported back rather than added."""
    with db.db() as conn:
        waiting = {r[0] for r in conn.execute(
            "SELECT p.source_url FROM projects p JOIN jobs j ON j.project_id = p.id"
            " WHERE j.status IN ('running','queued','held') AND p.source_url IS NOT NULL")}
    added: list[int] = []
    problems: list[LinkProblem] = []
    seen: set[str] = set()
    for raw in body.urls:
        text = raw.strip()[:2000]
        if not text:
            continue
        try:
            url = fetch.check_url(text)
        except ClipMakerError as exc:
            problems.append(LinkProblem(url=text, message=exc.friendly.message))
            continue
        if url in seen or url in waiting:
            problems.append(LinkProblem(url=text, message="Already in the queue."))
            continue
        seen.add(url)
        added.append(intake.add_link(url, body.options))
    return AddLinksOut(added=added, problems=problems)


@router.post("/order", response_model=QueueOut)
def set_order(body: OrderRequest) -> QueueOut:
    """The waiting and paused items in this order (the one working stays first)."""
    runner.reorder(body.project_ids)
    return QueueOut(items=queue_items())


@router.post("/{project_id}/pause", response_model=QueueOut)
def pause_item(project_id: int) -> QueueOut:
    with db.db() as conn:
        get_project_row(conn, project_id)
    if not runner.pause(project_id):
        raise fail("unexpected", status=409, message="It isn't in the queue any more.")
    return QueueOut(items=queue_items())


@router.post("/{project_id}/resume", response_model=QueueOut)
def resume_item(project_id: int) -> QueueOut:
    with db.db() as conn:
        get_project_row(conn, project_id)
    if not runner.resume_held(project_id):
        raise fail("unexpected", status=409, message="It isn't paused.")
    return QueueOut(items=queue_items())


@router.delete("/{project_id}", response_model=ActionResult)
def remove_item(project_id: int) -> ActionResult:
    """Take it out of the queue. A video that has no clips yet is removed altogether (the link, or the file on your
    computer, is untouched); one that already has clips keeps them, and only the extra work stops."""
    with db.db() as conn:
        get_project_row(conn, project_id)
        clips = conn.execute("SELECT COUNT(*) FROM clips WHERE project_id=?", (project_id,)).fetchone()[0]
    if clips == 0:
        intake.delete_project(project_id)
        return ActionResult(ok=True, message="Removed from the queue.")
    runner.request_cancel(project_id)
    return ActionResult(ok=True, message="Stopped. The clips it already made are kept.")


# --- the watch folder ---------------------------------------------------------------------------------------------

watch_router = APIRouter(prefix="/api/watch-folder", tags=["queue"])


class WatchedFileOut(Out):
    name: str
    status: str  # added | skipped
    project_id: Optional[int] = None
    note: str = ""
    seen_at: float


class WatchFolderOut(Out):
    folder: Optional[str] = None
    ok: bool = True  # False when the chosen folder has gone (unplugged, renamed)
    problem: str = ""
    recent: list[WatchedFileOut] = Field(default_factory=list)


class WatchFolderRequest(BaseModel):
    folder: str = Field("", max_length=4000)  # empty: stop watching


def _watch_out() -> WatchFolderOut:
    path = watch.folder()
    problem = watch.problem_with(path) if path else None
    return WatchFolderOut(folder=str(path) if path else None, ok=path is None or problem is None,
                          problem=problem or "", recent=[WatchedFileOut(**r) for r in watch.recent()])


@watch_router.get("", response_model=WatchFolderOut)
def get_watch_folder() -> WatchFolderOut:
    return _watch_out()


@watch_router.put("", response_model=WatchFolderOut)
def set_watch_folder(body: WatchFolderRequest) -> WatchFolderOut:
    """Start watching a folder (the videos already in it are left alone), or stop with an empty folder."""
    text = body.folder.strip()
    if not text:
        db.set_setting("watch_folder", "")
        return _watch_out()
    path = Path(text).expanduser()
    problem = watch.problem_with(path)
    if problem:
        raise fail("unexpected", message=problem)
    path = path.resolve()
    watch.note_what_is_there(path)
    db.set_setting("watch_folder", str(path))
    return _watch_out()
