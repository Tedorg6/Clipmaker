"""Project routes: check a link, create from a link or a file, list, progress events, zip."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import zipfile
from pathlib import Path
from typing import AsyncIterator, Iterator, Optional

from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from backend import config, db
from backend.api.common import (
    STOPPING,
    fail, fail_with, get_project_row, latest_job, project_detail, project_summary,
)
from backend.errors import ClipMakerError
from backend.models import (
    ActionResult, ClipOptions, CreateProjectRequest, InspectRequest, InspectResult, LengthEstimate, LengthRequest, MoreRequest, RefindRequest,
    ProjectDetail, ProjectSummary, RenameRequest, Transcript, TranscriptWindow, VideoInfo, WindowWord,
)
from backend.pipeline import fetch, runner
from backend.services import ffmpeg, storage

router = APIRouter(prefix="/api", tags=["projects"])

_inspect_cache: dict[str, tuple[float, VideoInfo]] = {}
_cache_lock = threading.Lock()


@router.post("/inspect", response_model=InspectResult)
def inspect_link(body: InspectRequest) -> InspectResult:
    try:
        url = fetch.check_url(body.url)
        with _cache_lock:
            cached = _inspect_cache.get(url)
        if cached and time.time() - cached[0] < 1800:
            info = cached[1]
        else:
            info = fetch.inspect(url)
            with _cache_lock:
                _inspect_cache[url] = (time.time(), info)
        return InspectResult(ok=True, info=info, long_video=info.duration > config.LONG_VIDEO_WARNING_SECONDS)
    except ClipMakerError as exc:
        return InspectResult(ok=False, error=exc.friendly)
    except TimeoutError as exc:
        from backend.errors import friendly

        return InspectResult(ok=False, error=friendly("offline", str(exc), message="The site took too long to answer. Check your connection and try again."))


def _create_project(source_type: str, url: Optional[str], title: str, options: ClipOptions,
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


@router.post("/projects", response_model=ProjectDetail)
def create_from_link(body: CreateProjectRequest) -> ProjectDetail:
    try:
        url = fetch.check_url(body.url)
    except ClipMakerError as exc:
        raise fail_with(exc.friendly)
    with _cache_lock:
        cached = _inspect_cache.get(url)
    info = cached[1] if cached else None
    pid = _create_project("link", url, info.title if info else "", body.options,
                          duration=info.duration if info else 0.0, channel=info.channel if info else "")
    if info:
        with db.db() as conn:
            pdir = storage.project_dir(get_project_row(conn, pid))
        (pdir / "info.json").write_text(info.model_dump_json(), encoding="utf-8")
    runner.enqueue(pid, "process")
    with db.db() as conn:
        return project_detail(conn, get_project_row(conn, pid))


@router.post("/projects/upload", response_model=ProjectDetail)
async def create_from_file(
    request: Request,
    filename: str = Query(..., max_length=300),
    options: str = Query("{}", max_length=4000),
) -> ProjectDetail:
    """Stream an uploaded video straight to disk (raw request body, not multipart)."""
    ext = Path(filename).suffix.lower()
    if ext not in config.UPLOAD_EXTENSIONS:
        raise fail("not_a_video", details=filename)
    try:
        opts = ClipOptions(**json.loads(options or "{}"))
    except (ValueError, TypeError):
        opts = ClipOptions()
    declared = int(request.headers.get("content-length") or 0)
    if declared > config.MAX_UPLOAD_BYTES:
        raise fail("too_big", message=f"The limit is {config.MAX_UPLOAD_BYTES // 1024**3} GB.")
    if declared and storage.free_bytes() < declared * 2.5:
        from backend.errors import disk_full

        raise fail_with(disk_full(int(declared * 2.5), storage.free_bytes()))
    title = Path(filename).stem[:200] or "Uploaded video"
    pid = _create_project("file", None, title, opts)
    with db.db() as conn:
        pdir = storage.project_dir(get_project_row(conn, pid))
    target = pdir / "source" / f"upload{ext}"
    written = 0
    try:
        with open(target, "wb") as f:
            async for chunk in request.stream():
                written += len(chunk)
                if written > config.MAX_UPLOAD_BYTES:
                    raise fail("too_big", message=f"The limit is {config.MAX_UPLOAD_BYTES // 1024**3} GB.")
                f.write(chunk)
        if written == 0:
            raise fail("not_a_video", details="empty upload")
        _check_video(target)
    except BaseException:
        _delete_project(pid)
        raise
    runner.enqueue(pid, "process")
    with db.db() as conn:
        return project_detail(conn, get_project_row(conn, pid))


def _check_video(path: Path) -> None:
    try:
        data = ffmpeg.probe_json(path, timeout=60)
    except Exception as exc:
        raise fail("not_a_video", details=str(exc)[:500])
    streams = data.get("streams") or []
    has_video = any(s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1 for s in streams)
    duration = float((data.get("format") or {}).get("duration") or 0)
    if not has_video or duration <= 0.5:
        raise fail("not_a_video", details="no video stream or zero length")


@router.get("/projects", response_model=list[ProjectSummary])
def list_projects(q: str = "") -> list[ProjectSummary]:
    with db.db() as conn:
        if q:
            rows = conn.execute(
                "SELECT * FROM projects WHERE title LIKE ? OR channel LIKE ? ORDER BY created_at DESC",
                (f"%{q}%", f"%{q}%"),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [project_summary(conn, dict(r)) for r in rows]


@router.get("/projects/{project_id}", response_model=ProjectDetail)
def get_project(project_id: int) -> ProjectDetail:
    with db.db() as conn:
        return project_detail(conn, get_project_row(conn, project_id), with_size=True)


@router.patch("/projects/{project_id}", response_model=ProjectDetail)
def rename_project(project_id: int, body: RenameRequest) -> ProjectDetail:
    with db.db() as conn:
        get_project_row(conn, project_id)
        conn.execute("UPDATE projects SET title=?, updated_at=? WHERE id=?", (body.title.strip(), db.now(), project_id))
        return project_detail(conn, get_project_row(conn, project_id))


def _delete_project(project_id: int) -> int:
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


@router.delete("/projects/{project_id}", response_model=ActionResult)
def delete_project(project_id: int) -> ActionResult:
    with db.db() as conn:
        get_project_row(conn, project_id)
    freed = _delete_project(project_id)
    return ActionResult(ok=True, message=f"Freed {freed / 1024**2:.0f} MB")


@router.post("/projects/{project_id}/cancel", response_model=ActionResult)
def cancel_project(project_id: int) -> ActionResult:
    with db.db() as conn:
        get_project_row(conn, project_id)
    runner.request_cancel(project_id)
    return ActionResult(ok=True, message="Stopping")


@router.post("/projects/{project_id}/resume", response_model=ProjectDetail)
def resume_project(project_id: int) -> ProjectDetail:
    with db.db() as conn:
        row = get_project_row(conn, project_id)
        busy = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE project_id=? AND kind IN ('process','more','refind') AND status IN ('queued','running')",
            (project_id,),
        ).fetchone()[0]
    if not busy:
        if row["source_type"] == "file" and storage.source_file(storage.project_dir(row)) is None:
            raise fail("source_missing")
        runner.enqueue(project_id, "process")
    with db.db() as conn:
        return project_detail(conn, get_project_row(conn, project_id))


def _busy(conn, project_id: int) -> bool:
    return conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE project_id=? AND kind IN ('process','more','refind') AND status IN ('queued','running')",
        (project_id,),
    ).fetchone()[0] > 0


@router.post("/projects/{project_id}/estimate-length", response_model=LengthEstimate)
def estimate_length(project_id: int, body: LengthRequest) -> LengthEstimate:
    """How many good moments the saved transcript has at a length. Free picking only: nothing is sent anywhere."""
    with db.db() as conn:
        row = get_project_row(conn, project_id)
    if not (storage.project_dir(row) / "transcript.json").exists():
        raise fail("unexpected", message="This video hasn't been listened to yet.")
    options = ClipOptions(**db.loads(row["options"], {})).model_copy(update={"clip_length": body.clip_length})
    try:
        return LengthEstimate(**runner.estimate_length(row, options))
    except ClipMakerError as exc:
        raise fail_with(exc.friendly)


@router.post("/projects/{project_id}/refind", response_model=ProjectDetail)
def refind_clips(project_id: int, body: RefindRequest) -> ProjectDetail:
    """Find clips again at a new length from the saved transcript (no new listening)."""
    with db.db() as conn:
        row = get_project_row(conn, project_id)
        busy = _busy(conn, project_id)
    pdir = storage.project_dir(row)
    if not (pdir / "transcript.json").exists():
        raise fail("unexpected", message="This video hasn't been listened to yet.")
    if storage.source_file(pdir) is None:
        raise fail("source_missing")
    if busy:
        raise fail("unexpected", status=409, message="ClipMaker is still working on this video. Wait until it's done, then try again.")
    if db.all_settings().get("picking_mode") == "ai" and not body.ai_cost_ok:
        raise fail("unexpected", status=409, message="In AI mode this costs money. Confirm the cost first.")
    options = ClipOptions(**db.loads(row["options"], {}))
    update: dict = {"clip_length": body.clip_length}
    if body.count is not None:
        update["count"] = body.count
    options = options.model_copy(update=update)
    with db.db() as conn:
        conn.execute("UPDATE projects SET options=?, updated_at=? WHERE id=?", (options.model_dump_json(), db.now(), project_id))
    runner.enqueue(project_id, "refind")
    with db.db() as conn:
        return project_detail(conn, get_project_row(conn, project_id))


@router.post("/projects/{project_id}/more", response_model=ProjectDetail)
def more_clips(project_id: int, body: MoreRequest) -> ProjectDetail:
    with db.db() as conn:
        row = get_project_row(conn, project_id)
    pdir = storage.project_dir(row)
    if not (pdir / "transcript.json").exists():
        raise fail("unexpected", message="This video hasn't been listened to yet.")
    if storage.source_file(pdir) is None:
        raise fail("source_missing")
    runner.enqueue(project_id, "more", params={"count": body.count})
    with db.db() as conn:
        return project_detail(conn, get_project_row(conn, project_id))


@router.get("/projects/{project_id}/words", response_model=TranscriptWindow)
def get_words(project_id: int, start: float = Query(0.0, ge=0), end: float = Query(..., ge=0)) -> TranscriptWindow:
    """The words between start and end (at most 20 minutes), with their place in the whole transcript."""
    with db.db() as conn:
        row = get_project_row(conn, project_id)
    t = runner.load_transcript(storage.project_dir(row))
    if t is None:
        raise fail("unexpected", status=404, message="There's no transcript for this video yet.")
    end = min(end, start + 1200)
    words = [WindowWord(i=i, text=w.text, start=w.start, end=w.end)
             for i, w in enumerate(t.words) if w.end > start and w.start < end]
    inside = [s for s in t.sentences if s.end > start and s.start < end]
    return TranscriptWindow(language=t.language, words=words, sentence_starts=[s.start for s in inside],
                            sentence_ends=[s.end for s in inside])


@router.get("/projects/{project_id}/transcript", response_model=Transcript)
def get_transcript(project_id: int) -> Transcript:
    with db.db() as conn:
        row = get_project_row(conn, project_id)
    t = runner.load_transcript(storage.project_dir(row))
    if t is None:
        raise fail("unexpected", status=404, message="There's no transcript for this video yet.")
    return t


@router.get("/projects/{project_id}/events")
def project_events(project_id: int, request: Request) -> StreamingResponse:
    """Server-sent events: a fresh project snapshot whenever something changes."""
    with db.db() as conn:
        get_project_row(conn, project_id)

    def snapshot() -> str | None:
        with db.db() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            return None if row is None else project_detail(conn, dict(row)).model_dump_json()

    async def stream() -> AsyncIterator[str]:
        # Async, so an open page doesn't hold a server thread, and the stream ends as soon as the page
        # goes away or ClipMaker is stopping (the server cancels it).
        last = ""
        last_sent = time.monotonic()
        deadline = time.monotonic() + 3600
        yield "retry: 2000\n\n"
        while time.monotonic() < deadline:
            if STOPPING.is_set() or await request.is_disconnected():
                return
            current = await run_in_threadpool(snapshot)
            if current is None:
                yield "event: deleted\ndata: {}\n\n"
                return
            if current != last:
                last = current
                last_sent = time.monotonic()
                yield f"data: {current}\n\n"
            elif time.monotonic() - last_sent > 15:
                last_sent = time.monotonic()
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class _ZipStream:
    """A write-only file object that hands written bytes to a generator."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self.pos = 0

    def write(self, b: bytes) -> int:
        self.chunks.append(bytes(b))
        self.pos += len(b)
        return len(b)

    def tell(self) -> int:
        return self.pos

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = b"".join(self.chunks)
        self.chunks.clear()
        return data


@router.get("/projects/{project_id}/zip")
def download_zip(project_id: int, ids: str = "") -> StreamingResponse:
    with db.db() as conn:
        row = get_project_row(conn, project_id)
        clips = [dict(r) for r in conn.execute(
            "SELECT * FROM clips WHERE project_id=? AND status='done' ORDER BY rank", (project_id,))]
    wanted = {int(i) for i in ids.split(",") if i.strip().isdigit()} if ids else None
    files: list[Path] = []
    for c in clips:
        if wanted is not None and c["id"] not in wanted:
            continue
        for key in ("output_path", "srt_path"):
            if c.get(key) and Path(c[key]).exists():
                files.append(Path(c[key]))
    if not files:
        raise fail("unexpected", status=404, message="There are no finished clips to download yet.")

    def generate() -> Iterator[bytes]:
        sink = _ZipStream()
        with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
            for path in files:
                with zf.open(path.name, "w", force_zip64=True) as dest, open(path, "rb") as src:
                    while chunk := src.read(1 << 20):
                        dest.write(chunk)
                        yield sink.take()
                yield sink.take()
        yield sink.take()

    name = storage.safe_filename(row["title"] or "clips") + ".zip"
    from urllib.parse import quote

    return StreamingResponse(generate(), media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"clips.zip\"; filename*=UTF-8''{quote(name)}",
    })


def is_busy(project_id: int) -> bool:
    with db.db() as conn:
        job = latest_job(conn, project_id)
    return bool(job and job["status"] in ("queued", "running"))
