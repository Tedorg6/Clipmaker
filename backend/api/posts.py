"""The Post panel (brief section 8): a tab per platform with the file, the post's settings, pre-flight, Post now,
the manual post helper for TikTok, and export packs. Computer only: none of these paths are open to a phone.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import db
from backend.api.common import fail, get_clip_row, get_project_row, media_url, rel_in_project
from backend.errors import friendly
from backend.models import Out
from backend.services import platforms, posting
from backend.services.posting import preflight, store

router = APIRouter(prefix="/api", tags=["posts"])

PlatformId = Literal["youtube", "instagram", "facebook", "tiktok"]
PostState = Literal["draft", "queued", "publishing", "processing", "unknown", "posted", "uploaded_private", "scheduled",
                    "sent_to_drafts", "posted_manual", "failed", "cancelled", "planned", "skipped"]
FixId = Literal["fps", "size", "bitrate", "sdr", "loudness", "first_frame", "safe_area", "title", "caption", "hashtags"]

REMINDER = ("Only post videos you own or have permission to use. Posting other people's content without permission "
            "can get your account penalized or removed.")


class Disclosures(BaseModel):
    made_for_kids: bool = False
    synthetic: bool = False
    paid: bool = False
    branded: bool = False
    own_brand: bool = False


class PostOptions(Out):
    privacy: Literal["public", "unlisted", "private"] = "public"
    disclosures: dict[str, bool] = Field(default_factory=dict)
    disclosures_confirmed: bool = False
    share_to_feed: bool = True
    comments: bool = True
    cover_at: Optional[float] = None
    cover_text: str = ""
    playlist: Optional[str] = None
    fixes: list[str] = Field(default_factory=list)


class PostOptionsIn(BaseModel):
    privacy: Optional[Literal["public", "unlisted", "private"]] = None
    disclosures: Optional[Disclosures] = None
    disclosures_confirmed: Optional[bool] = None
    share_to_feed: Optional[bool] = None
    comments: Optional[bool] = None
    cover_at: Optional[float] = Field(None, ge=0)
    clear_cover: bool = False
    cover_text: Optional[str] = Field(None, max_length=120)
    playlist: Optional[str] = Field(None, max_length=64)


class PostCheckOut(Out):
    id: str
    label: str
    state: Literal["ok", "warn", "fail", "info", "wait"]
    detail: str
    fix: Optional[FixId] = None
    fix_label: str = ""


class FileOut(Out):
    status: Literal["making", "ready", "failed", "fixing"]
    progress: float
    url: Optional[str] = None
    poster_url: Optional[str] = None
    error: Optional[str] = None
    same_as_download: bool = False  # the clip's own export is used as it is


class CoverOut(Out):
    status: Literal["none", "making", "ready", "failed"]
    url: Optional[str] = None


class PostOut(Out):
    id: int
    clip_id: Optional[int] = None
    platform: PlatformId
    state: PostState
    message: str = ""
    remote_url: Optional[str] = None
    options: PostOptions
    created_at: float
    updated_at: float
    started_at: Optional[float] = None
    posted_at: Optional[float] = None
    can_stop: bool = False
    can_say_not_there: bool = False
    reconnect: bool = False
    # On the plan (milestone 7): when, in the plan's time zone, and the Ask first answer.
    planned_at: Optional[float] = None
    planned_words: str = ""
    planned_day: str = ""  # the local date (ISO) and "HH:MM" in the plan's time zone
    planned_time: str = ""
    approved: bool = False
    needs_ok: bool = False
    plan_note: str = ""
    at_its_time: str = ""  # what happens at the time, in plain words


class QuestionOut(Out):
    id: str
    label: str


class RouteOut(Out):
    how: Literal["auto", "manual", "off"]
    connected: bool
    account: str = ""
    words: str


class PlaylistOut(Out):
    id: str
    name: str


class SafeAreaOut(Out):
    """Where the platforms draw their buttons and text, as shares of the picture (platforms.json)."""
    top: float
    bottom: float
    left: float
    right: float


class PanelOut(Out):
    post: PostOut
    route: RouteOut
    file: FileOut
    cover: CoverOut
    checks: list[PostCheckOut]
    ready: bool
    waiting: bool
    questions: list[QuestionOut]
    disclosures_asked_before: bool
    upload_page: Optional[str] = None
    can_playlist: bool = False
    notes: list[str] = Field(default_factory=list)
    safe_area: SafeAreaOut
    project_id: int
    rights: Literal["unset", "mine", "licensed", "not_mine"]
    reminder: str = REMINDER


class ClipPostsOut(Out):
    posts: list[PostOut]


class ManualDoneIn(BaseModel):
    url: Optional[str] = Field(None, max_length=500)


class FixIn(BaseModel):
    fix: FixId


class PackOut(Out):
    folder: str
    zip_url: str


class TestUploadIn(BaseModel):
    confirm: bool = False


class TestUploadOut(Out):
    message: str


def _error(exc: posting.PostError) -> HTTPException:
    detail = friendly(exc.code, "", exc.friendly.message).model_dump()
    if exc.checks:
        detail["checks"] = exc.checks
    return HTTPException(status_code=exc.status, detail=detail)


def post_out(p: dict) -> PostOut:
    opts = {**posting.default_options(p["platform"]), **(p.get("options") or {})}
    return PostOut(
        id=p["id"], clip_id=p["clip_id"], platform=p["platform"], state=p["state"], message=p.get("message") or "",
        remote_url=p.get("remote_url"), options=PostOptions(**{k: v for k, v in opts.items() if k in PostOptions.model_fields}),
        created_at=p["created_at"], updated_at=p["updated_at"], started_at=p.get("started_at"), posted_at=p.get("posted_at"),
        can_stop=p["state"] == "queued",
        can_say_not_there=p["state"] == "unknown" and bool((p.get("remote") or {}).get("checked")),
        reconnect=bool((p.get("error") or {}).get("reconnect")),
        **plan_fields(p),
    )


def plan_fields(p: dict) -> dict:
    from backend.services import plan
    from backend.services.plan import rules, slots

    if not p.get("planned_at"):
        return {}
    local = slots.local(p["planned_at"], rules.tz())
    return {"planned_at": p["planned_at"], "planned_words": plan._when(p["planned_at"]),
            "planned_day": local.date().isoformat(), "planned_time": f"{local:%H:%M}",
            "approved": bool(p.get("approved_at")), "needs_ok": plan.needs_ok(p), "plan_note": p.get("plan_note") or "",
            "at_its_time": plan.at_its_time(p)}


NOTES = {
    "youtube": ["YouTube's API can't turn comments off; change that in YouTube Studio after posting.",
                "A cover needs a verified channel, and YouTube doesn't always show chosen covers in the Shorts feed."],
    "instagram": ["Instagram takes the cover from a frame of the video; text on the cover can't be added by an app."],
    "facebook": ["Facebook chooses the Reel's cover itself; the cover picture goes in the export pack."],
    "tiktok": ["TikTok asks its own questions when you post (who can watch, comments, branded content, AI-made). "
               "ClipMaker never adds logos or watermarks to TikTok videos."],
}


def _panel(clip_id: int, pid: str) -> PanelOut:
    from backend.api.post_text import get_post_text

    get_post_text(clip_id, pid)  # the first time, the text is written for free from the clip's words
    try:
        post = posting.open_post(clip_id, pid)
        checks = posting.run_checks(post["id"])
    except posting.PostError as exc:
        raise _error(exc) from None
    with db.db() as conn:
        post = store.get(conn, post["id"])
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
        cover = posting.cover_state(conn, post) if post["state"] in store.EDITABLE else {"status": "none", "path": None}
        exp = conn.execute("SELECT kind FROM exports WHERE id=?", (post["export_id"],)).fetchone() if post["export_id"] else None
    f = checks["file"]
    url = poster = None
    if f.get("path"):
        path = Path(f["path"])
        stamp = int(path.stat().st_mtime) if path.exists() else None
        url = media_url(clip["project_id"], rel_in_project(path), stamp)
        jpg = path.with_suffix(".jpg")
        if jpg.exists():
            poster = media_url(clip["project_id"], rel_in_project(jpg), stamp)
    cover_url = None
    if cover["status"] == "ready":
        cover_url = media_url(clip["project_id"], rel_in_project(Path(cover["path"])), int(time.time()) // 60)
    rec_route = posting.route(pid)
    can_playlist = False
    if pid == "youtube" and rec_route["connected"]:
        from backend.services.accounts import core
        from backend.services.posting.youtube import PUBLISHER

        can_playlist = PUBLISHER.can_playlist(core.record("youtube"))
    asked = bool((db.get_setting("disclosures_confirmed") or {}).get(pid))
    return PanelOut(
        post=post_out(post), route=RouteOut(**rec_route),
        file=FileOut(status=f["status"], progress=f["progress"], url=url, poster_url=poster, error=f.get("error"),
                     same_as_download=bool(exp and exp["kind"] == "export")),
        cover=CoverOut(status=cover["status"], url=cover_url),
        checks=[PostCheckOut(**c) for c in checks["checks"]], ready=checks["ready"], waiting=checks["waiting"],
        questions=[QuestionOut(id=k, label=label) for k, label in preflight.DISCLOSURES[pid]],
        disclosures_asked_before=asked, upload_page=posting.MANUAL.get(pid), can_playlist=can_playlist,
        notes=NOTES[pid], safe_area=SafeAreaOut(**{k: platforms.load()["safe_area"][k] for k in ("top", "bottom", "left", "right")}),
        project_id=clip["project_id"], rights=project.get("rights") or "unset",
    )


@router.get("/clips/{clip_id}/post/{platform}", response_model=PanelOut)
def get_panel(clip_id: int, platform: PlatformId) -> PanelOut:
    """The Post panel's tab for one platform. Opening it asks for the platform's file and checks everything."""
    return _panel(clip_id, platform)


@router.get("/clips/{clip_id}/posts", response_model=ClipPostsOut)
def clip_posts(clip_id: int) -> ClipPostsOut:
    """Where the clip has been posted (or is on its way), for the clip cards."""
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        rows = [p for p in store.for_clip(conn, clip_id) if p["state"] != "draft"]
    return ClipPostsOut(posts=[post_out(p) for p in rows])


def _post(post_id: int) -> dict:
    with db.db() as conn:
        p = store.get(conn, post_id)
    if p is None:
        raise fail("unexpected", status=404, message="That post doesn't exist.")
    return p


@router.put("/posts/{post_id}/options", response_model=PanelOut)
def put_options(post_id: int, body: PostOptionsIn) -> PanelOut:
    p = _post(post_id)
    changes = body.model_dump(exclude_none=True, exclude={"clear_cover"})
    if "disclosures" in changes:
        changes["disclosures"] = body.disclosures.model_dump() if body.disclosures else {}
    if body.clear_cover:
        changes["cover_at"] = None
        changes["cover_text"] = ""
    if body.playlist == "":
        changes["playlist"] = None
    try:
        posting.set_options(post_id, changes)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/fix", response_model=PanelOut)
def post_fix(post_id: int, body: FixIn) -> PanelOut:
    """Put one problem right: encode the file again, shorten the text, or move captions into the safe area."""
    p = _post(post_id)
    try:
        posting.fix(post_id, body.fix)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/publish", response_model=PanelOut)
def publish(post_id: int) -> PanelOut:
    """Post now: everything is checked again, then the post waits for the worker, which sends it."""
    p = _post(post_id)
    try:
        posting.post_now(post_id)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/stop", response_model=PanelOut)
def stop(post_id: int) -> PanelOut:
    p = _post(post_id)
    try:
        posting.stop(post_id)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/manual-done", response_model=PanelOut)
def manual_done(post_id: int, body: ManualDoneIn) -> PanelOut:
    """The manual post helper's "I posted it"."""
    p = _post(post_id)
    try:
        posting.mark_manual(post_id, body.url)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/link", response_model=PanelOut)
def set_link(post_id: int, body: ManualDoneIn) -> PanelOut:
    """The link to a post you finished yourself, given or corrected later (Insights reads its numbers by it)."""
    p = _post(post_id)
    try:
        posting.set_link(post_id, body.url or "")
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/not-there", response_model=PanelOut)
def not_there(post_id: int) -> PanelOut:
    """You looked on the platform after ClipMaker couldn't tell, and the post isn't there."""
    p = _post(post_id)
    try:
        posting.not_there(post_id)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/check-now", response_model=PanelOut)
def check_now(post_id: int) -> PanelOut:
    p = _post(post_id)
    posting.check_now(post_id)
    return _panel(p["clip_id"], p["platform"])


@router.post("/posts/{post_id}/pack", response_model=PackOut)
def make_pack(post_id: int) -> PackOut:
    """Export pack: a folder with the video, cover, caption.txt, title.txt, captions (.srt) and upload tips."""
    _post(post_id)
    try:
        folder = posting.make_pack(post_id)
    except posting.PostError as exc:
        raise _error(exc) from None
    return PackOut(folder=str(folder), zip_url=f"/api/posts/{post_id}/pack.zip")


@router.get("/posts/{post_id}/pack.zip")
def pack_zip(post_id: int) -> FileResponse:
    p = _post(post_id)
    from backend.services import storage

    with db.db() as conn:
        clip = get_clip_row(conn, p["clip_id"])
        pdir = storage.project_dir(get_project_row(conn, clip["project_id"]))
    stem = Path(storage.clip_filename(clip["rank"], clip["title"] or f"Clip {clip['rank']}")).stem
    path = pdir / "exports" / "packs" / f"{stem} - {platforms.name(p['platform'])}.zip"
    if not path.exists():
        raise fail("unexpected", status=404, message="Make the pack first.")
    return FileResponse(path, media_type="application/zip", filename=path.name)


@router.get("/youtube/playlists", response_model=list[PlaylistOut])
def youtube_playlists() -> list[PlaylistOut]:
    from backend.services.posting.youtube import PUBLISHER

    return [PlaylistOut(**p) for p in PUBLISHER.playlists()]


@router.post("/accounts/{platform}/test-upload", response_model=TestUploadOut)
def test_upload(platform: PlatformId, body: TestUploadIn) -> TestUploadOut:
    """A short test video, uploaded without publishing it (private on YouTube). Only when you confirm."""
    if not body.confirm:
        raise fail("unexpected", status=422, message="Confirm the test upload first.")
    try:
        return TestUploadOut(message=posting.test_upload(platform))
    except posting.PostError as exc:
        raise _error(exc) from None
