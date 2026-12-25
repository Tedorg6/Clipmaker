"""Timeline routes: read and save a clip's document, its restore points, and the effects registry."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, ValidationError

from backend import db
from backend.api.common import fail, get_clip_row, get_project_row
from backend.models import CaptionLayout, Out
from backend.timeline import registry, store, upgrade
from backend.timeline.document import TimelineDoc

router = APIRouter(prefix="/api", tags=["timeline"])


class TimelineOut(Out):
    clip_id: int
    version: int  # send it back when saving; it goes up by one with every save
    updated_at: float
    document: TimelineDoc


class TimelineSave(BaseModel):
    version: int  # the version this edit started from
    document: dict  # checked here, so a bad document gets a plain reason instead of a wall of field errors


class SnapshotOut(Out):
    id: int
    reason: str  # autosave | export | before restore
    created_at: float
    duration: float


def _out(conn, clip_id: int) -> TimelineOut:
    try:
        doc, version, updated = store.load(conn, clip_id)
    except upgrade.TooNew as exc:
        raise fail("too_new", status=409, details=str(exc))
    except upgrade.Unreadable as exc:
        raise fail("unexpected", status=500, details=str(exc))
    return TimelineOut(clip_id=clip_id, version=version, updated_at=updated, document=doc)


@router.get("/clips/{clip_id}/timeline", response_model=TimelineOut, response_model_by_alias=True)
def get_timeline(clip_id: int) -> TimelineOut:
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        return _out(conn, clip_id)


@router.put("/clips/{clip_id}/timeline", response_model=TimelineOut, response_model_by_alias=True)
def save_timeline(clip_id: int, body: TimelineSave) -> TimelineOut:
    """Save a new version. A version that doesn't match the stored one means another window saved first."""
    try:
        doc = upgrade.load(body.document)
    except upgrade.TooNew as exc:
        raise fail("too_new", status=409, details=str(exc))
    except (upgrade.Unreadable, ValidationError) as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        conn.execute("BEGIN IMMEDIATE")
        try:
            store.save(conn, clip_id, doc, body.version)
            conn.execute("COMMIT")
        except store.Conflict as exc:
            conn.execute("ROLLBACK")
            raise fail("edit_conflict", status=409, details=f"saved version {exc.current}, this edit started from {body.version}")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return _out(conn, clip_id)


def _reason(exc: Exception) -> str:
    text = str(exc).split("\n")
    lines = [t.strip() for t in text if t.strip() and not t.startswith(("For further", "  For further"))]
    first = next((t for t in lines if t.startswith("Value error,")), lines[-1] if lines else "it isn't a timeline")
    first = first.removeprefix("Value error, ").split(" [type=")[0]
    return f"The edit can't be saved: {first}."


@router.get("/clips/{clip_id}/snapshots", response_model=list[SnapshotOut])
def list_snapshots(clip_id: int) -> list[SnapshotOut]:
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        rows = conn.execute("SELECT * FROM snapshots WHERE clip_id=? ORDER BY created_at DESC, id DESC", (clip_id,)).fetchall()
    out = []
    for r in rows:
        try:
            duration = upgrade.load(db.loads(r["document"])).duration
        except ValueError:
            continue  # unreadable (written by a newer version): not offered
        out.append(SnapshotOut(id=r["id"], reason=r["reason"], created_at=r["created_at"], duration=duration))
    return out


@router.post("/clips/{clip_id}/snapshots/{snapshot_id}/restore", response_model=TimelineOut, response_model_by_alias=True)
def restore_snapshot(clip_id: int, snapshot_id: int) -> TimelineOut:
    """Go back to a restore point. What was there before becomes a restore point itself, so this can be undone."""
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        conn.execute("BEGIN IMMEDIATE")
        try:
            store.restore(conn, clip_id, snapshot_id)
            conn.execute("COMMIT")
        except KeyError:
            conn.execute("ROLLBACK")
            raise fail("unexpected", status=404, message="That restore point isn't there any more.")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return _out(conn, clip_id)


class CaptionsRequest(BaseModel):
    document: dict


@router.post("/clips/{clip_id}/timeline-captions", response_model=Optional[CaptionLayout])
def timeline_captions(clip_id: int, body: CaptionsRequest) -> Optional[CaptionLayout]:
    """The captions of an unsaved document, laid out on timeline time exactly as the export will draw them."""
    from backend.pipeline import runner
    from backend.services import storage
    from backend.timeline import compiler

    try:
        doc = upgrade.load(body.document)
    except (upgrade.Unreadable, upgrade.TooNew, ValidationError) as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    transcript = runner.load_transcript(storage.project_dir(project))
    if transcript is None:
        raise fail("unexpected", status=404, message="There's no transcript for this video yet.")
    lay, _ = compiler.caption_layout(doc, transcript, "src")
    return lay  # None when the captions are off


@router.get("/registry", response_model=list[registry.RegistryEntry])
def get_registry() -> list[registry.RegistryEntry]:
    """Transitions (and later looks, effects and text animations) the editor can offer."""
    return registry.public()
