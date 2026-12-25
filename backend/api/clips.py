"""Clip routes: save edits, render one clip, delete, download, caption layout for the live preview."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import FileResponse

from backend import config, db
from backend.api.common import clip_out, fail, get_clip_row, get_project_row
from backend.models import (
    ActionResult, CaptionLayout, CaptionLayoutRequest, ClipEdit, ClipOut, CropPlan, FramingPreviewRequest,
)
from backend.pipeline import runner
from backend.services import storage
from backend.timeline import compiler, store

router = APIRouter(prefix="/api/clips", tags=["clips"])

MIN_CLIP = 3.0
MAX_CLIP = 180.0


@router.get("/{clip_id}", response_model=ClipOut)
def get_clip(clip_id: int) -> ClipOut:
    with db.db() as conn:
        return clip_out(get_clip_row(conn, clip_id))


@router.patch("/{clip_id}", response_model=ClipOut)
def edit_clip(clip_id: int, body: ClipEdit) -> ClipOut:
    """Save edits (or a draft). Rendering happens only when /render is called."""
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    duration = project["duration"] or 1e9
    fields: dict = {}
    if body.title is not None:
        fields["title"] = body.title.strip() or clip["title"]
    start = body.start if body.start is not None else clip["start"]
    end = body.end if body.end is not None else clip["end"]
    if body.start is not None or body.end is not None:
        start = max(0.0, round(start, 3))
        end = min(duration, round(end, 3))
        if end - start < MIN_CLIP:
            raise fail("unexpected", message=f"A clip needs to be at least {MIN_CLIP:.0f} seconds long.")
        if end - start > MAX_CLIP:
            raise fail("unexpected", message=f"A clip can be at most {MAX_CLIP / 60:.0f} minutes long.")
        fields["start"], fields["end"] = start, end
    if body.shape is not None:
        fields["shape"] = body.shape
    if body.framing_mode is not None:
        fields["framing_mode"] = body.framing_mode
    if body.manual_crop is not None:
        x = float(body.manual_crop.get("x", 0.5))
        y = float(body.manual_crop.get("y", 0.5))
        fields["manual_crop"] = db.dumps({"x": min(1.0, max(0.0, x)), "y": min(1.0, max(0.0, y))})
    if body.caption_style is not None:
        fields["caption_style"] = body.caption_style.model_dump_json()
    if body.caption_words is not None:
        # An empty text hides that word in the captions (it is still heard).
        cleaned = {str(int(k)): str(v).strip()[:60] for k, v in body.caption_words.items() if str(k).isdigit()}
        fields["caption_words"] = db.dumps(cleaned)
    if body.draft is not None:
        fields["draft"] = db.dumps(body.draft)
    if body.clear_draft:
        fields["draft"] = None
    if fields:
        fields["updated_at"] = db.now()
        cols = ", ".join(f"{k}=?" for k in fields)
        with db.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(f"UPDATE clips SET {cols} WHERE id=?", (*fields.values(), clip_id))
                if fields.keys() & {"start", "end", "shape", "framing_mode", "manual_crop", "caption_style", "caption_words"}:
                    store.apply_clip_edit(conn, clip_id)  # the timeline document follows the old editor's change
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
    with db.db() as conn:
        return clip_out(get_clip_row(conn, clip_id))


@router.post("/{clip_id}/render", response_model=ClipOut)
def render_clip(clip_id: int) -> ClipOut:
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    if storage.source_file(storage.project_dir(project)) is None:
        raise fail("source_missing")
    with db.db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            doc, _, _ = store.load(conn, clip_id)
            missing = compiler.unsupported(doc)
            if not missing:
                store.mark(conn, clip_id, doc, "export")  # a restore point for every export
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    if missing:
        reason = "this version can't export " + ", ".join(missing) + " yet"
        raise fail("cant_export", status=422, message=reason[:1].upper() + reason[1:] + ".")
    with db.db() as conn:
        conn.execute("UPDATE clips SET draft=NULL, status=CASE WHEN status='rendering' THEN status ELSE 'pending' END,"
                     " error=NULL WHERE id=?", (clip_id,))
    runner.enqueue(clip["project_id"], "render", clip_id=clip_id)
    with db.db() as conn:
        return clip_out(get_clip_row(conn, clip_id))


@router.get("/{clip_id}/original", response_model=ClipEdit)
def original_settings(clip_id: int) -> ClipEdit:
    """How the clip was first picked. The editor shows these for "Reset to original"; nothing is saved here."""
    from backend.pipeline.captions import default_style

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    options = db.loads(project["options"], {})
    return ClipEdit(start=clip["orig_start"], end=clip["orig_end"], shape=options.get("shape", "9:16"),
                    framing_mode="auto", manual_crop=None, caption_words={},
                    caption_style=default_style(options.get("caption_style", "bold")))


@router.delete("/{clip_id}", response_model=ActionResult)
def delete_clip(clip_id: int) -> ActionResult:
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        conn.execute("DELETE FROM clips WHERE id=?", (clip_id,))
    for key in ("output_path", "srt_path"):
        if clip.get(key):
            Path(clip[key]).unlink(missing_ok=True)
    if clip.get("output_path"):
        Path(clip["output_path"]).with_suffix(".jpg").unlink(missing_ok=True)
    return ActionResult(ok=True)


@router.get("/{clip_id}/download")
def download_clip(clip_id: int, kind: str = "mp4") -> FileResponse:
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    path_str = clip.get("srt_path") if kind == "srt" else clip.get("output_path")
    if not path_str or not Path(path_str).exists():
        raise fail("unexpected", status=404, message="This clip isn't ready yet.")
    path = Path(path_str)
    if not storage.is_inside(path, storage.project_dir(project)):
        raise fail("unexpected", status=403, message="That file isn't part of this project.")
    media = "application/x-subrip" if kind == "srt" else "video/mp4"
    return FileResponse(path, media_type=media, headers={
        "Content-Disposition": f"attachment; filename=\"clip{path.suffix}\"; filename*=UTF-8''{quote(path.name)}",
    })


@router.post("/{clip_id}/caption-layout", response_model=CaptionLayout)
def caption_layout(clip_id: int, body: CaptionLayoutRequest) -> CaptionLayout:
    """The exact caption groups and sizes the render will use, so the browser preview matches."""
    from backend.pipeline import captions

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    transcript = runner.load_transcript(storage.project_dir(project))
    if transcript is None:
        raise fail("unexpected", status=404, message="There's no transcript for this video yet.")
    w, h = config.SHAPES[body.shape]
    return captions.layout(transcript, body.start, body.end, w, h, body.caption_style, body.caption_words)


@router.post("/{clip_id}/framing-preview", response_model=CropPlan)
def framing_preview(clip_id: int, body: FramingPreviewRequest) -> CropPlan:
    """How the clip would be framed with these settings (finds faces in the preview copy; takes a moment)."""
    from backend.pipeline import framing

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    pdir = storage.project_dir(project)
    media = runner.load_media(pdir)
    if media is None:
        raise fail("unexpected", status=404, message="This video isn't ready yet.")
    if body.end - body.start < 0.5:
        raise fail("unexpected", message="The clip is too short to frame.")
    w, h = config.SHAPES[body.shape]
    sig = runner.load_signals(pdir)
    return framing.plan_crop(
        storage.source_file(pdir) or pdir / "preview" / "preview.mp4", media, body.start, body.end, w, h,
        mode=body.framing_mode, manual=body.manual_crop, preview=pdir / "preview" / "preview.mp4",
        scene_cuts=sig.scene_cuts if sig else None, pad=20.0,
    )
