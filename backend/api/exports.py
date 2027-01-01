"""Export routes (brief section 5.7): start an export with a preset, follow the queue, download versions, quick
previews, cover pictures, captions as .srt, and Export all clips. The work happens in backend/pipeline/exports.py."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import AsyncIterator, Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from backend import db
from backend.api.common import STOPPING, fail, get_clip_row, get_project_row, media_url, rel_in_project
from backend.models import FriendlyError, Out
from backend.pipeline import exports
from backend.services import assets, brand, storage
from backend.timeline import compiler, store, upgrade
from backend.timeline.document import TimelineDoc

router = APIRouter(prefix="/api", tags=["exports"])

Preset = Literal["own", "vertical", "square", "portrait", "landscape"]
Quality = Literal["draft", "standard", "high"]
FrameRate = Literal["source", "30", "60"]


class ExportOut(Out):
    id: int
    clip_id: int
    project_id: int
    clip_title: str
    kind: str  # export | preview | cover
    preset: str
    preset_label: str
    quality: str
    fps: str
    version: int
    status: str  # queued | running | done | failed | cancelled
    progress: float
    eta_seconds: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    size_bytes: Optional[int] = None
    duration: Optional[float] = None
    encoder: str = ""
    timings: dict[str, float] = Field(default_factory=dict)
    error: Optional[FriendlyError] = None
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    file_url: Optional[str] = None  # to show or play it here
    download_url: Optional[str] = None
    srt_url: Optional[str] = None
    poster_url: Optional[str] = None
    current: bool = False  # the clip's file on the results page


class ExportRequest(BaseModel):
    preset: Preset = "own"
    quality: Quality = "standard"
    fps: FrameRate = "source"
    document: Optional[dict] = None  # an unsaved edit; the saved one when left out
    watermark: Optional[bool] = None  # the brand logo on it; None: as the watermark settings say for downloads


class EstimateOut(Out):
    seconds: float
    bytes: int
    measured: bool  # from exports on this computer, not a first guess
    width: int
    height: int
    fps: float
    encoder: str


class PreviewRequest(BaseModel):
    start: float = Field(0.0, ge=0)
    document: Optional[dict] = None
    watermark: Optional[bool] = None


class CoverRequest(BaseModel):
    t: float = Field(0.0, ge=0)
    title: str = Field("", max_length=120)
    hide_captions: bool = True
    preset: Preset = "own"
    document: Optional[dict] = None
    watermark: Optional[bool] = None


class ExportAllRequest(BaseModel):
    preset: Preset = "own"
    quality: Quality = "standard"
    fps: FrameRate = "source"
    watermark: Optional[bool] = None


# --- helpers ------------------------------------------------------------------------------------------------


def export_out(conn, row: dict) -> ExportOut:
    clip = conn.execute("SELECT project_id, title, rank, output_path, version FROM clips WHERE id=?", (row["clip_id"],)).fetchone()
    pid = clip["project_id"] if clip else 0
    preset = row["preset"]
    label = exports.PRESETS[preset][0] if preset in exports.PRESETS else "Its own shape"
    file_url = download_url = srt_url = poster_url = None
    path = Path(row["path"]) if row.get("path") else None
    done = row["status"] == "done" and path is not None and path.exists()
    if done:
        rel = rel_in_project(path)
        file_url = media_url(pid, rel, int(row["finished_at"] or 0))
        download_url = f"/api/exports/{row['id']}/download"
        if row.get("srt_path") and Path(row["srt_path"]).exists():
            srt_url = f"/api/exports/{row['id']}/download?kind=srt"
        poster = path.with_suffix(".jpg")
        if path.suffix == ".mp4" and poster.exists():
            poster_url = media_url(pid, rel_in_project(poster), int(row["finished_at"] or 0))
        elif path.suffix == ".jpg":
            poster_url = file_url
    if poster_url is None and clip is not None and clip["output_path"]:
        # Still on its way: the clip's current picture stands for it.
        current = Path(clip["output_path"]).with_suffix(".jpg")
        if current.exists():
            poster_url = media_url(pid, rel_in_project(current), clip["version"])
    eta = None
    if row["status"] == "running" and row.get("started_at") and row["progress"] > 0.05:
        spent = time.time() - row["started_at"]
        eta = max(0.0, spent / row["progress"] - spent)
    err = db.loads(row.get("error"))
    return ExportOut(
        id=row["id"], clip_id=row["clip_id"], project_id=pid,
        clip_title=(clip["title"] or f"Clip {clip['rank']}") if clip else "", kind=row["kind"], preset=preset,
        preset_label=label, quality=row["quality"], fps=row["fps"], version=row["version"], status=row["status"],
        progress=row["progress"], eta_seconds=round(eta, 1) if eta is not None else None, width=row.get("width"),
        height=row.get("height"), size_bytes=row.get("size_bytes"), duration=row.get("duration"),
        encoder=row.get("encoder") or "", timings=db.loads(row.get("timings"), {}) or {},
        error=FriendlyError(**err) if err else None, created_at=row["created_at"], started_at=row.get("started_at"),
        finished_at=row.get("finished_at"), file_url=file_url, download_url=download_url, srt_url=srt_url,
        poster_url=poster_url, current=bool(done and clip and clip["output_path"] == row["path"]),
    )


def _row(conn, export_id: int) -> dict:
    row = conn.execute("SELECT * FROM exports WHERE id=?", (export_id,)).fetchone()
    if row is None:
        raise fail("unexpected", status=404, message="That export isn't here any more.")
    return dict(row)


def _reason(exc: Exception) -> str:
    lines = [t.strip() for t in str(exc).split("\n") if t.strip() and not t.strip().startswith("For further")]
    first = next((t for t in lines if t.startswith("Value error,")), lines[-1] if lines else "it isn't a timeline")
    return f"The edit can't be exported: {first.removeprefix('Value error, ').split(' [type=')[0]}."


def _document(conn, clip_id: int, posted: Optional[dict]) -> TimelineDoc:
    if posted is None:
        doc, _, _ = store.load(conn, clip_id)
        return doc
    try:
        return upgrade.load(posted)
    except (upgrade.Unreadable, upgrade.TooNew, ValidationError) as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))


def _check(doc: TimelineDoc) -> None:
    missing = compiler.unsupported(doc)
    if missing:
        reason = "this version can't export " + ", ".join(missing) + " yet"
        raise fail("cant_export", status=422, message=reason[:1].upper() + reason[1:] + ".")


def _source_ready(conn, clip: dict) -> None:
    project = get_project_row(conn, clip["project_id"])
    if storage.source_file(storage.project_dir(project)) is None:
        raise fail("source_missing")


def _logo(choice: Optional[bool]) -> dict:
    """The params that put the brand logo on an export (the watermark settings as they are now), or none."""
    from backend.pipeline import watermark

    w = watermark.for_export(choice)
    return {"watermark": w} if w else {}


def _queue_export(conn, clip_id: int, doc: TimelineDoc, preset: str, quality: str, fps: str,
                  logo: Optional[bool] = None) -> int:
    """A restore point, then the export (both in one go, so the restore point is exactly what's exported)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        store.mark(conn, clip_id, doc, "export")
        export_id = exports.request(conn, clip_id, "export", doc, preset, quality, fps, params=_logo(logo))
        conn.execute("COMMIT")
        return export_id
    except Exception:
        conn.execute("ROLLBACK")
        raise


# --- exports --------------------------------------------------------------------------------------------------


@router.post("/clips/{clip_id}/export", response_model=ExportOut)
def start_export(clip_id: int, body: ExportRequest) -> ExportOut:
    """Queue an export of the clip with a preset. It runs in the background; follow it with /exports/{id}/events."""
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        _source_ready(conn, clip)
        doc = _document(conn, clip_id, body.document)
        _check(doc)
        export_id = _queue_export(conn, clip_id, doc, body.preset, body.quality, body.fps, body.watermark)
        return export_out(conn, _row(conn, export_id))


@router.post("/clips/{clip_id}/export-estimate", response_model=EstimateOut)
def export_estimate(clip_id: int, body: ExportRequest) -> EstimateOut:
    """How long the export will take on this computer and how big the file will be."""
    from backend.pipeline import runner

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
        doc = _document(conn, clip_id, body.document)
    media = runner.load_media(storage.project_dir(project))
    e = exports.estimate(exports.shaped(doc, body.preset, body.fps, media), body.quality)
    return EstimateOut(seconds=e.seconds, bytes=e.bytes, measured=e.measured, width=e.width, height=e.height,
                       fps=e.fps, encoder=e.encoder)


@router.get("/clips/{clip_id}/exports", response_model=list[ExportOut])
def clip_exports(clip_id: int) -> list[ExportOut]:
    """The clip's exports, newest first: the versions you can download, and any still in the queue."""
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        rows = conn.execute("SELECT * FROM exports WHERE clip_id=? AND kind='export' AND status != 'cancelled'"
                            " ORDER BY id DESC LIMIT 50", (clip_id,)).fetchall()
        return [export_out(conn, dict(r)) for r in rows]


def _queue(conn) -> list[ExportOut]:
    """Exports in the queue, and those finished in the last minute (so the top bar can show them land)."""
    rows = conn.execute(
        "SELECT * FROM exports WHERE kind='export' AND (status IN ('queued','running') OR finished_at > ?) ORDER BY id",
        (db.now() - 60,)).fetchall()
    return [export_out(conn, dict(r)) for r in rows]


@router.get("/exports", response_model=list[ExportOut])
def export_queue() -> list[ExportOut]:
    with db.db() as conn:
        return _queue(conn)


class ExportSpeed(Out):
    quality: str  # draft | standard | high
    clip_seconds: float  # how long the clip is
    seconds: float  # how long its export took, from starting to the file being ready
    finished_at: float


@router.get("/exports/speed", response_model=list[ExportSpeed])
def export_speed() -> list[ExportSpeed]:
    """How fast the last exports went on this computer, newest first: Settings shows them next to the targets."""
    with db.db() as conn:
        rows = conn.execute(
            "SELECT quality, duration, started_at, finished_at FROM exports WHERE kind='export' AND status='done' "
            "AND started_at IS NOT NULL AND finished_at > started_at AND duration > 0 ORDER BY finished_at DESC LIMIT 12").fetchall()
    return [ExportSpeed(quality=r["quality"], clip_seconds=round(r["duration"], 2), seconds=round(r["finished_at"] - r["started_at"], 2),
                        finished_at=r["finished_at"]) for r in rows]


def _sse(snapshot, request: Request, until_done: bool = False) -> StreamingResponse:
    async def stream() -> AsyncIterator[str]:
        last, last_sent = "", time.monotonic()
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
                last, last_sent = current, time.monotonic()
                yield f"data: {current}\n\n"
                if until_done and any(f'"status":"{s}"' in current for s in ("done", "failed", "cancelled")):
                    return
            elif time.monotonic() - last_sent > 15:
                last_sent = time.monotonic()
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.4)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/exports/events")
def export_queue_events(request: Request) -> StreamingResponse:
    """Server-sent events: the queue (as GET /exports gives it) whenever it changes."""
    def snapshot() -> str:
        with db.db() as conn:
            items = _queue(conn)
        return "[" + ",".join(i.model_dump_json() for i in items) + "]"

    return _sse(snapshot, request)


@router.get("/exports/{export_id}", response_model=ExportOut)
def get_export(export_id: int) -> ExportOut:
    with db.db() as conn:
        return export_out(conn, _row(conn, export_id))


@router.get("/exports/{export_id}/events")
def export_events(export_id: int, request: Request) -> StreamingResponse:
    """Server-sent events: the export's status and progress whenever they change, until it's finished."""
    with db.db() as conn:
        _row(conn, export_id)

    def snapshot() -> Optional[str]:
        with db.db() as conn:
            row = conn.execute("SELECT * FROM exports WHERE id=?", (export_id,)).fetchone()
            return None if row is None else export_out(conn, dict(row)).model_dump_json()

    return _sse(snapshot, request, until_done=True)


@router.post("/exports/{export_id}/cancel", response_model=ExportOut)
def cancel_export(export_id: int) -> ExportOut:
    with db.db() as conn:
        _row(conn, export_id)
        exports.cancel(conn, export_id)
        return export_out(conn, _row(conn, export_id))


@router.delete("/exports/{export_id}", response_model=list[ExportOut])
def delete_export(export_id: int) -> list[ExportOut]:
    """Delete an older version (the newest one is the clip's file, so it stays)."""
    with db.db() as conn:
        row = _row(conn, export_id)
        if row["status"] in exports.ACTIVE:
            raise fail("unexpected", status=409, message="That export is still running. Stop it first.")
        clip = conn.execute("SELECT output_path FROM clips WHERE id=?", (row["clip_id"],)).fetchone()
        if clip and row.get("path") and clip["output_path"] == row["path"]:
            raise fail("unexpected", status=409, message="This is the clip's current file, so it stays. Older versions can be deleted.")
        conn.execute("DELETE FROM exports WHERE id=?", (export_id,))
    exports.remove_files(row)
    return clip_exports(row["clip_id"])


@router.get("/exports/{export_id}/download")
def download_export(export_id: int, kind: Literal["mp4", "srt", "jpg"] = "mp4") -> FileResponse:
    with db.db() as conn:
        row = _row(conn, export_id)
        clip = get_clip_row(conn, row["clip_id"])
        project = get_project_row(conn, clip["project_id"])
    path_str = row.get("srt_path") if kind == "srt" else row.get("path")
    if row["status"] != "done" or not path_str or not Path(path_str).exists():
        raise fail("unexpected", status=404, message="This export isn't ready yet.")
    path = Path(path_str)
    if not storage.is_inside(path, storage.project_dir(project)):
        raise fail("unexpected", status=403, message="That file isn't part of this project.")
    media = {".srt": "application/x-subrip", ".jpg": "image/jpeg"}.get(path.suffix, "video/mp4")
    name = path.name if row["kind"] == "export" else storage.clip_filename(clip["rank"], (clip["title"] or "Clip") + " cover", path.suffix)
    return FileResponse(path, media_type=media, headers={
        "Content-Disposition": f"attachment; filename=\"clip{path.suffix}\"; filename*=UTF-8''{quote(name)}",
    })


# --- quick preview, cover, captions -----------------------------------------------------------------------------


@router.post("/clips/{clip_id}/preview-render", response_model=ExportOut)
def preview_render(clip_id: int, body: PreviewRequest) -> ExportOut:
    """The next five seconds from `start`, small and fast, made by the real export pipeline."""
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        _source_ready(conn, clip)
        doc = _document(conn, clip_id, body.document)
        _check(doc)
        # A newer preview of the same clip replaces one that hasn't started yet.
        conn.execute("UPDATE exports SET status='cancelled', finished_at=? WHERE clip_id=? AND kind='preview' AND status='queued'",
                     (db.now(), clip_id))
        conn.execute("UPDATE exports SET cancel_requested=1 WHERE clip_id=? AND kind='preview' AND status='running'", (clip_id,))
        export_id = exports.request(conn, clip_id, "preview", doc,
                                    params={"start": min(body.start, doc.duration), **_logo(body.watermark)})
        return export_out(conn, _row(conn, export_id))


@router.post("/clips/{clip_id}/cover", response_model=ExportOut)
def make_cover(clip_id: int, body: CoverRequest) -> ExportOut:
    """A cover picture: the frame at `t` as the export draws it, optionally with a title on it."""
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        _source_ready(conn, clip)
        doc = _document(conn, clip_id, body.document)
        _check(doc)
        if body.hide_captions and doc.captions() is not None:
            doc = doc.model_copy(deep=True)
            doc.captions().hidden = True
        title = " ".join(body.title.split())
        params: dict = {"t": min(body.t, doc.duration), "title": title}
        if title:  # in the brand kit's first font and color
            kit = brand.load()
            if kit.colors:
                params["color"] = kit.colors[0]
            if kit.fonts and kit.fonts[0].builtin:
                params["font"] = kit.fonts[0].builtin
            elif kit.fonts and kit.fonts[0].shared:
                try:
                    stored = brand.into_project(conn, get_project_row(conn, clip["project_id"]), kit.fonts[0].shared)
                    params["font"], params["font_library_id"] = f"font-{stored.id}", stored.id
                except assets.AssetError:
                    pass  # the built-in title font then
        export_id = exports.request(conn, clip_id, "cover", doc, preset=body.preset, params={**params, **_logo(body.watermark)})
        return export_out(conn, _row(conn, export_id))


@router.get("/clips/{clip_id}/captions.srt")
def captions_srt(clip_id: int) -> Response:
    """The captions of the saved edit as an .srt file, on the clip's own time (also across cuts)."""
    from backend.pipeline import captions, runner

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
        doc, _, _ = store.load(conn, clip_id)
    transcript = runner.load_transcript(storage.project_dir(project))
    if transcript is None:
        raise fail("source_missing", details="the transcript is missing")
    words, origin = compiler.timeline_words(doc, transcript, "src")
    capt = doc.captions()
    edits = {str(n): capt.word_edits[str(i)] for n, i in origin.items() if capt and str(i) in capt.word_edits}
    text = captions.build_srt(words, 0.0, doc.duration, edits)
    name = storage.clip_filename(clip["rank"], clip["title"] or f"Clip {clip['rank']}", ".srt")
    return Response(text.encode("utf-8"), media_type="application/x-subrip", headers={
        "Content-Disposition": f"attachment; filename=\"captions.srt\"; filename*=UTF-8''{quote(name)}",
    })


@router.post("/projects/{project_id}/export-all", response_model=list[ExportOut])
def export_all(project_id: int, body: ExportAllRequest) -> list[ExportOut]:
    """Queue an export of every clip in the project (with a restore point each), best clip first."""
    with db.db() as conn:
        project = get_project_row(conn, project_id)
        if storage.source_file(storage.project_dir(project)) is None:
            raise fail("source_missing")
        clips = conn.execute("SELECT id FROM clips WHERE project_id=? AND status != 'failed' ORDER BY rank", (project_id,)).fetchall()
        if not clips:
            raise fail("unexpected", status=409, message="This project has no clips to export yet.")
        out = []
        for c in clips:
            doc, _, _ = store.load(conn, c["id"])
            if compiler.unsupported(doc):  # left out; its editor names what it can't export
                continue
            out.append(export_out(conn, _row(conn, _queue_export(conn, c["id"], doc, body.preset, body.quality, body.fps, body.watermark))))
        return out
