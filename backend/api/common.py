"""Helpers shared by the API routes: friendly HTTP errors and turning rows into API shapes."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import HTTPException

from backend import db
from backend.errors import friendly
from backend.models import (
    Notice,
    CaptionStyle, ClipOptions, ClipOut, ClipPostMark, ClipSpeaker, CropPlan, FriendlyError, JobOut, MediaInfo,
    ProjectDetail, ProjectSummary, Transcript, Why,
)
from backend.services import storage

# Set when ClipMaker is stopping, so open live-update streams end at once instead of being cut off.
STOPPING = threading.Event()


def fail(code: str, status: int = 400, details: str = "", message: Optional[str] = None) -> HTTPException:
    return HTTPException(status_code=status, detail=friendly(code, details, message).model_dump())


def fail_with(err: FriendlyError, status: int = 400) -> HTTPException:
    return HTTPException(status_code=status, detail=err.model_dump())


def get_project_row(conn: sqlite3.Connection, project_id: int) -> dict:
    row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=friendly("unexpected", message="That project doesn't exist any more.").model_dump())
    return dict(row)


def get_clip_row(conn: sqlite3.Connection, clip_id: int) -> dict:
    row = conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=friendly("unexpected", message="That clip doesn't exist any more.").model_dump())
    return dict(row)


def media_url(project_id: int, rel: str, version: Optional[int] = None) -> str:
    url = f"/api/media/{project_id}/{quote(rel)}"
    return f"{url}?v={version}" if version is not None else url


def rel_in_project(path: Path) -> str:
    """A clip's file inside its project folder, as /api/media names it: clips/<name>, or
    exports/clip<id>/<name> for an export made in the editor."""
    if path.parent.parent.name == "exports":
        return f"exports/{path.parent.name}/{path.name}"
    return f"clips/{path.name}"


_transcripts: dict[str, tuple[int, Transcript]] = {}
_transcripts_lock = threading.Lock()


def cached_transcript(pdir: Path) -> Optional[Transcript]:
    """The project's transcript, read again only when its file changes (pages with live updates ask often)."""
    path = pdir / "transcript.json"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    key = str(path)
    with _transcripts_lock:
        hit = _transcripts.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
    try:
        t = Transcript.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    with _transcripts_lock:
        _transcripts[key] = (stamp, t)
        while len(_transcripts) > 8:
            _transcripts.pop(next(iter(_transcripts)))
    return t


def clip_speakers(transcript: Optional[Transcript], start: float, end: float) -> list[ClipSpeaker]:
    if transcript is None or len(transcript.speakers) < 2:
        return []
    from backend.pipeline import speakers

    return [ClipSpeaker(id=k, share=v) for k, v in speakers.shares(transcript, start, end)]


def post_marks(conn: sqlite3.Connection, where: str, arg: int) -> dict[int, list[ClipPostMark]]:
    """Each clip's live posts (posted, or on the way), by clip id."""
    from backend.services.posting import store

    states = store.BLOCKING
    marks: dict[int, list[ClipPostMark]] = {}
    for r in conn.execute(
        f"SELECT clip_id, platform, state FROM posts WHERE {where}=? AND state IN ({','.join('?' * len(states))}) ORDER BY id",
        (arg, *states),
    ):
        marks.setdefault(r["clip_id"], []).append(ClipPostMark(platform=r["platform"], state=r["state"]))
    return marks


def clip_out(row: dict, transcript: Optional[Transcript] = None, posts: Optional[list[ClipPostMark]] = None) -> ClipOut:
    pid = row["project_id"]
    out_path = row.get("output_path")
    video_url = download_url = srt_url = poster_url = file_name = None
    if out_path and row["status"] == "done":
        p = Path(out_path)
        rel = rel_in_project(p)
        video_url = media_url(pid, rel, row["version"])
        download_url = f"/api/clips/{row['id']}/download"
        file_name = p.name
        if row.get("srt_path"):
            srt_url = f"/api/clips/{row['id']}/download?kind=srt"
        poster = p.with_suffix(".jpg")
        if poster.exists():
            poster_url = media_url(pid, rel_in_project(poster), row["version"])
    err = db.loads(row.get("error"))
    crop = db.loads(row.get("crop_path"))
    return ClipOut(
        id=row["id"], project_id=pid, rank=row["rank"], title=row["title"], reason=row["reason"],
        category=row["category"], scores=db.loads(row["scores"], {}), score=row["score"],
        start=row["start"], end=row["end"], orig_start=row["orig_start"], orig_end=row["orig_end"],
        shape=row["shape"], framing_mode=row["framing_mode"],
        manual_crop=db.loads(row.get("manual_crop")),
        crop_path=CropPlan(**crop) if crop else None,
        caption_style=CaptionStyle(**db.loads(row["caption_style"], {})),
        caption_words=db.loads(row.get("caption_words"), {}) or {},
        status=row["status"], error=FriendlyError(**err) if err else None, version=row["version"],
        video_url=video_url, download_url=download_url, srt_url=srt_url, poster_url=poster_url,
        file_name=file_name, draft=db.loads(row.get("draft")),
        speakers=clip_speakers(transcript, row["start"], row["end"]),
        why=Why(**db.loads(row["why"])) if row.get("why") else None,
        rating=int(row.get("rating") or 0), posts=posts or [],
    )


def clip_with_speakers(conn: sqlite3.Connection, row: dict) -> ClipOut:
    """clip_out, with who talks in it (from the project's transcript)."""
    project = conn.execute("SELECT * FROM projects WHERE id=?", (row["project_id"],)).fetchone()
    posts = post_marks(conn, "clip_id", row["id"]).get(row["id"])
    return clip_out(row, cached_transcript(storage.project_dir(dict(project))) if project else None, posts)


def job_out(row: Optional[dict]) -> Optional[JobOut]:
    if not row:
        return None
    return JobOut(
        id=row["id"], kind=row["kind"], status=row["status"], stage=row["stage"],
        progress=row["progress"], stage_progress=row["stage_progress"], message=row["message"],
        eta_seconds=row["eta_seconds"], clip_id=row["clip_id"],
    )


def _thumb_url(row: dict, pdir: Path) -> Optional[str]:
    local = pdir / "thumb.jpg"
    if local.exists():
        return media_url(row["id"], "thumb.jpg", int(local.stat().st_mtime))
    return None


def _clip_posters(conn: sqlite3.Connection, project_id: int, limit: int = 8) -> list[str]:
    """Poster images of the first finished clips, best first (the Library shows them as a strip)."""
    out = []
    for r in conn.execute(
        "SELECT output_path, version FROM clips WHERE project_id=? AND status='done' AND output_path IS NOT NULL ORDER BY rank",
        (project_id,),
    ):
        poster = Path(r["output_path"]).with_suffix(".jpg")
        if poster.exists():
            out.append(media_url(project_id, rel_in_project(poster), r["version"]))
            if len(out) == limit:
                break
    return out


def project_summary(conn: sqlite3.Connection, row: dict, size: Optional[int] = None) -> ProjectSummary:
    pdir = storage.project_dir(row)
    count = conn.execute("SELECT COUNT(*) FROM clips WHERE project_id=? AND status='done'", (row["id"],)).fetchone()[0]
    return ProjectSummary(
        id=row["id"], source_type=row["source_type"], source_url=row["source_url"], title=row["title"],
        channel=row["channel"], duration=row["duration"], thumbnail_url=_thumb_url(row, pdir),
        status=row["status"], stage=row["stage"], clip_count=count,
        size_bytes=size if size is not None else storage.dir_size(pdir),
        created_at=row["created_at"], updated_at=row["updated_at"],
        clip_posters=_clip_posters(conn, row["id"]), rights=row.get("rights") or "unset",
    )


def latest_job(conn: sqlite3.Connection, project_id: int) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM jobs WHERE project_id=? AND kind IN ('process','more','refind','speakers') ORDER BY id DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    return dict(row) if row else None


def project_detail(conn: sqlite3.Connection, row: dict, with_size: bool = False) -> ProjectDetail:
    pdir = storage.project_dir(row)
    summary = project_summary(conn, row, size=None if with_size else 0)
    tr = cached_transcript(pdir)
    marks = post_marks(conn, "project_id", row["id"])
    clips = [clip_out(dict(r), tr, marks.get(r["id"])) for r in conn.execute(
        "SELECT * FROM clips WHERE project_id=? ORDER BY rank", (row["id"],))]
    err = db.loads(row.get("error"))
    media_path = pdir / "media.json"
    media = MediaInfo(**json.loads(media_path.read_text())) if media_path.exists() else None
    preview = pdir / "preview" / "preview.mp4"
    transcript = pdir / "transcript.json"
    no_speech = bool(tr and tr.no_speech)
    return ProjectDetail(
        **summary.model_dump(),
        options=ClipOptions(**db.loads(row["options"], {})),
        error=FriendlyError(**err) if err else None,
        notices=[Notice(text=n) if isinstance(n, str) else Notice(**n) for n in db.loads(row.get("notice"), []) or []],
        clips=clips,
        job=job_out(latest_job(conn, row["id"])),
        preview_url=media_url(row["id"], "preview/preview.mp4") if preview.exists() else None,
        waveform_url=media_url(row["id"], "preview/waveform.json") if (pdir / "preview" / "waveform.json").exists() else None,
        thumb_url=media_url(row["id"], "thumb.jpg") if (pdir / "thumb.jpg").exists() else None,
        strip_url=media_url(row["id"], "preview/strip.json") if (pdir / "preview" / "strip.json").exists() else None,
        has_source=storage.source_file(pdir) is not None,
        has_transcript=transcript.exists(),
        no_speech=no_speech,
        media=media,
        speakers=tr.speakers if tr else [],
        speakers_checked=bool(tr and tr.speakers_checked),
    )
