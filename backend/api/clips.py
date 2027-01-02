"""Clip routes: save edits, render one clip, delete, download, caption layout for the live preview."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import FileResponse

from backend import config, db
from backend.api.common import clip_with_speakers, fail, get_clip_row, get_project_row
from pydantic import Field

from backend.models import (
    ActionResult, CaptionLayout, CaptionLayoutRequest, ClipEdit, ClipOut, CropPlan, FramingPreviewRequest, Out, Why, WhyPart,
)
from backend.pipeline import exports, runner
from backend.services import learning, storage
from backend.timeline import compiler, store

router = APIRouter(prefix="/api/clips", tags=["clips"])

MIN_CLIP = 3.0
MAX_CLIP = 180.0


@router.get("/{clip_id}", response_model=ClipOut)
def get_clip(clip_id: int) -> ClipOut:
    with db.db() as conn:
        return clip_with_speakers(conn, get_clip_row(conn, clip_id))


@router.get("/{clip_id}/why", response_model=Why)
def get_why(clip_id: int) -> Why:
    """What the clip's score is made of. A clip made before ClipMaker explained its picks gets its parts measured
    now, once; its score stays what it was."""
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    if clip.get("why"):
        return Why(**db.loads(clip["why"]))
    pdir = storage.project_dir(project)
    t = runner.load_transcript(pdir)
    scores = db.loads(clip["scores"], {}) or {}
    source = "ai" if "ai" in scores else "visual" if "visual" in scores else "free"
    why = runner.explain_clip(project["id"], t, clip["orig_start"], clip["orig_end"], clip["score"], source) if t else None
    if why is None:
        visual = source == "visual" or (t is not None and t.no_speech)
        label = "Picked for movement and sound" if visual else "Nothing to measure"
        why = Why(total=clip["score"], source=source, measured=True, parts=[WhyPart(
            key="visual" if visual else "none", label=label, detail=clip["reason"] or "", points=0.0, kind="info")])
    with db.db() as conn:
        conn.execute("UPDATE clips SET why=? WHERE id=?", (why.model_dump_json(), clip_id))
    return why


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
        return clip_with_speakers(conn, get_clip_row(conn, clip_id))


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
        return clip_with_speakers(conn, get_clip_row(conn, clip_id))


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
        project = get_project_row(conn, clip["project_id"])
    learning.record_safely(clip_id, "deleted")  # before the row goes: the record keeps what the clip was like
    with db.db() as conn:
        conn.execute("DELETE FROM clips WHERE id=?", (clip_id,))
    for key in ("output_path", "srt_path"):
        if clip.get(key):
            Path(clip[key]).unlink(missing_ok=True)
    if clip.get("output_path"):
        Path(clip["output_path"]).with_suffix(".jpg").unlink(missing_ok=True)
    shutil.rmtree(exports.folder(storage.project_dir(project), clip_id), ignore_errors=True)  # its versions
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
    if kind != "srt":
        learning.record_safely(clip_id, "downloaded")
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
    if body.end - body.start < 0.02:  # a piece left by cutting fillers or pauses can be very short, but not empty
        raise fail("unexpected", status=422, message="There's nothing to frame between those times.")
    w, h = config.SHAPES[body.shape]
    if body.asset_id is not None:
        from backend.pipeline import probe
        from backend.services import assets

        with db.db() as conn:
            a = assets.get(conn, body.asset_id, project["id"])
        if a is None or a.kind != "video":
            raise fail("unexpected", status=404, message="That video isn't there any more.")
        return framing.plan_crop(a.path, probe.probe(a.path), body.start, body.end, w, h, mode=body.framing_mode,
                                 manual=body.manual_crop, preview=assets.preview_of(a.path), pad=20.0)
    media = runner.load_media(pdir)
    if media is None:
        raise fail("unexpected", status=404, message="This video isn't ready yet.")
    sig = runner.load_signals(pdir)
    from backend.api.common import cached_transcript
    from backend.pipeline import speakers

    tr = cached_transcript(pdir)
    return framing.plan_crop(
        storage.source_file(pdir) or pdir / "preview" / "preview.mp4", media, body.start, body.end, w, h,
        mode=body.framing_mode, manual=body.manual_crop, preview=pdir / "preview" / "preview.mp4",
        scene_cuts=sig.scene_cuts if sig else None, pad=20.0,
        turns=speakers.turns_between(tr, body.start, body.end) if tr else None,
    )


# --- milestone 10: reversed previews and punch-in suggestions -------------------------------------------


class ReversedRequest(Out):
    asset_id: Optional[int] = None  # an imported video's library id; empty: the project's own video
    start: float = Field(ge=0)
    end: float


class ReversedOut(Out):
    url: str


@router.post("/{clip_id}/reversed", response_model=ReversedOut)
def reversed_preview(clip_id: int, body: ReversedRequest) -> ReversedOut:
    """A light copy of start..end played backwards, for the preview of a reversed piece (made once, then kept)."""
    from backend.api.common import media_url
    from backend.pipeline import probe
    from backend.services import assets
    from backend.timeline.document import REVERSE_MAX

    if not 0.05 <= body.end - body.start <= REVERSE_MAX + 1e-6:
        raise fail("unexpected", message=f"Only pieces up to {REVERSE_MAX:g} seconds can play backwards.")
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
        a = assets.get(conn, body.asset_id, project["id"]) if body.asset_id is not None else None
    pdir = storage.project_dir(project)
    if body.asset_id is not None:
        if a is None or a.kind != "video":
            raise fail("unexpected", status=404, message="That video isn't there any more.")
        proxy, has_audio, key = assets.preview_of(a.path), a.has_audio, f"a{a.id}"
    else:
        media = runner.load_media(pdir)
        proxy, has_audio, key = pdir / "preview" / "preview.mp4", bool(media and media.has_audio), "src"
    if not proxy.is_file():
        raise fail("unexpected", status=404, message="This video isn't ready yet.")
    rel = f"preview/reversed/{key}_{body.start:.3f}_{body.end:.3f}.mp4"
    target = pdir / rel
    if not target.is_file():
        probe.make_reversed(proxy, target, body.start, body.end, has_audio)
        # Keep the folder small: the newest few are what the editor is using.
        kept = sorted(target.parent.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in kept[24:]:
            old.unlink(missing_ok=True)
    return ReversedOut(url=media_url(project["id"], rel))


class EmphasisRequest(Out):
    document: dict  # the edit as it is in the editor (it may not be saved yet)
    use_ai: bool = False


class EmphasisSpot(Out):
    i: int  # word number in the transcript
    text: str
    t: float  # timeline seconds
    end: float
    lift: float = 0.0  # dB louder than the words around it (loudness picks)


class EmphasisOut(Out):
    spots: list[EmphasisSpot]
    source: Literal["loudness", "ai"]
    cost_usd: float = 0.0
    note: str = ""


@router.post("/{clip_id}/emphasis", response_model=EmphasisOut)
def emphasis(clip_id: int, body: EmphasisRequest) -> EmphasisOut:
    """Words to punch in on, for review in the editor: the loudest ones, or the AI's choice when asked and a
    key is saved (it costs a little on the user's Anthropic account)."""
    from backend.pipeline import emphasis as em
    from backend.services import secrets
    from backend.timeline import upgrade

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    pdir = storage.project_dir(project)
    transcript = runner.load_transcript(pdir)
    if transcript is None or not transcript.words:
        raise fail("unexpected", status=404, message="There are no words in this video to stress.")
    try:
        doc = upgrade.load(body.document)
    except (upgrade.Unreadable, upgrade.TooNew) as exc:
        raise fail("bad_timeline", message=str(exc)[:300])
    spans = [(em.Spot(i, w.text, s, e), max(w.start, it.source_in), min(w.end, it.source_out))
             for it, i, w, s, e in compiler.word_spans(doc, transcript, "src")]
    if not spans:
        return EmphasisOut(spots=[], source="loudness", note="No words are heard in this edit.")
    spots = [sp for sp, _, _ in spans]
    note = ""
    if body.use_ai:
        key = secrets.get_api_key()
        if not key:
            note = "No Anthropic key is saved, so these are the loudest words."
        else:
            from backend.pipeline import select_ai

            settings = db.all_settings()
            model_key = settings.get("ai_model") or config.AI_DEFAULT_MODEL
            model = config.AI_MODELS.get(model_key, config.AI_MODELS[config.AI_DEFAULT_MODEL])["id"]
            try:
                chosen, cost = em.ask_ai(spots, doc.duration, model=model, api_key=key)
                return EmphasisOut(spots=[EmphasisSpot(**vars(s)) for s in chosen], source="ai", cost_usd=round(cost, 4))
            except select_ai.AIError as exc:
                note = f"The AI didn't answer ({exc.user_message}), so these are the loudest words."
    preview = pdir / "preview" / "preview.mp4"
    if not preview.is_file():
        raise fail("unexpected", status=404, message="This video isn't ready yet.")
    ranges = sorted({(round(it.source_in, 3), round(it.source_out, 3)) for it in doc.main().items
                     if it.asset_id == "src" and not it.freeze and not it.reverse})
    audio = {r: em.pcm(preview, r[0], r[1]) for r in ranges}
    em.word_levels(spans, audio)
    return EmphasisOut(spots=[EmphasisSpot(**vars(s)) for s in em.loudest(spots, doc.duration)], source="loudness", note=note)


class RatingIn(Out):
    rating: int = Field(ge=-1, le=1)  # 1 thumbs up, -1 thumbs down, 0 neither


@router.put("/{clip_id}/rating", response_model=ActionResult)
def rate_clip(clip_id: int, body: RatingIn) -> ActionResult:
    """A thumbs up or down (brief section 6.4). It only teaches the ranking; nothing else changes."""
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        conn.execute("UPDATE clips SET rating=? WHERE id=?", (body.rating, clip_id))
        conn.execute("DELETE FROM feedback WHERE clip_id=? AND kind IN ('thumbs_up','thumbs_down')", (clip_id,))
    if body.rating:
        learning.record_safely(clip_id, "thumbs_up" if body.rating > 0 else "thumbs_down")
    learning.forget_cache()
    return ActionResult(ok=True)
