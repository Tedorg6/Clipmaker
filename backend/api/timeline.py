"""Timeline routes: read and save a clip's document, its restore points, and the effects registry."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError

from backend import db
from backend.api.common import fail, get_clip_row, get_project_row
from backend.models import CaptionLayout, Out
from backend.services import assets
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
        clip = get_clip_row(conn, clip_id)
        conn.execute("BEGIN IMMEDIATE")
        try:
            old = store.load(conn, clip_id)[0]
            store.save(conn, clip_id, doc, body.version)
            conn.execute("COMMIT")
        except store.Conflict as exc:
            conn.execute("ROLLBACK")
            raise fail("edit_conflict", status=409, details=f"saved version {exc.current}, this edit started from {body.version}")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        out = _out(conn, clip_id)
    if upgrade.dump(old) != upgrade.dump(doc):
        from backend.services import learning

        learning.record_safely(clip_id, "edited", learning.edit_amount(doc, clip["orig_start"], clip["orig_end"]))
    return out


def _reason(exc: Exception) -> str:
    text = str(exc).split("\n")
    lines = [t.strip() for t in text if t.strip() and not t.strip().startswith("For further")]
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
    with db.db() as conn:
        found = assets.resolve(conn, doc, project["id"])
    from backend.pipeline import clean

    extra = runner.clean_context(doc)
    if extra.get("clean") is not None and extra["clean"].stars:  # the stars show in the preview as in the export
        doc = clean.starred(doc, transcript, clean.found(doc, transcript, list(extra["clean_words"])))
    lay, _ = compiler.caption_layout(doc, transcript, "src", found.fonts)
    return lay  # None when the captions are off


class SpeechOut(Out):
    """When people talk on an unsaved edit's timeline (music marked to get quieter under speech follows this, in
    the preview as in the export)."""

    segments: list[tuple[float, float]]


def _doc_of(body: CaptionsRequest) -> TimelineDoc:
    try:
        return upgrade.load(body.document)
    except (upgrade.Unreadable, upgrade.TooNew, ValidationError) as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))


@router.post("/clips/{clip_id}/timeline-speech", response_model=SpeechOut)
def timeline_speech(clip_id: int, body: CaptionsRequest) -> SpeechOut:
    from backend.pipeline import runner
    from backend.services import storage
    from backend.timeline import audio

    doc = _doc_of(body)
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    transcript = runner.load_transcript(storage.project_dir(project))
    return SpeechOut(segments=audio.speech_segments(doc, transcript) if transcript else [])


class VoiceSampleRequest(BaseModel):
    document: dict
    at: float = Field(0.0, ge=0, le=4 * 3600)  # timeline time: the sample starts at the piece playing here
    clean: float = Field(0.5, gt=0, le=1)


SAMPLE_SECONDS = 4.0


@router.post("/clips/{clip_id}/voice-sample")
def voice_sample(clip_id: int, body: VoiceSampleRequest) -> Response:
    """Hear Clean up voice: a few seconds of the video's own sound as it is, a short pause, then the same seconds
    through the export's exact steps. Both are brought to the same loudness, so only the cleaning differs."""
    import subprocess

    import numpy as np

    from backend.pipeline import probe
    from backend.services import ffmpeg, sounds, storage
    from backend.timeline import audio

    doc = _doc_of(CaptionsRequest(document=body.document))
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    pdir = storage.project_dir(project)
    src = storage.source_file(pdir)
    if src is None:
        raise fail("source_missing", status=404, message="The original video is gone.")
    items = doc.main().items
    piece = next((it for it in items if it.start <= body.at < it.start + it.duration), items[0])
    start = piece.source_in + max(0.0, body.at - piece.start) * piece.speed
    rate = sounds.RATE

    def decode(steps: list[str]) -> np.ndarray:
        chain = ",".join(["aresample=48000", *steps]) if steps else "aresample=48000"
        out = subprocess.run([ffmpeg.tools().ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}",
                              "-t", f"{SAMPLE_SECONDS:.3f}", "-i", str(src), "-vn", "-af", chain, "-ac", "1", "-ar", str(rate),
                              "-f", "f32le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        if out.returncode != 0:
            raise fail("unexpected", status=500, message="The sample couldn't be made.")
        return np.frombuffer(out.stdout, dtype="<f4").astype(np.float64)

    before = decode([])
    floor = probe.noise_floor(src, [(it.source_in, it.source_out) for it in items])  # as the export will
    after = decode(audio.clean_steps(body.clean, floor))
    if before.size == 0 or not np.any(before):
        raise fail("unexpected", status=422, message="There's no sound here to clean up.")

    def level(x: np.ndarray) -> np.ndarray:
        rms = float(np.sqrt(np.mean(x * x))) or 1.0
        y = x * (10 ** (-20 / 20) / rms)
        peak = float(np.max(np.abs(y))) or 1.0
        return y / max(1.0, peak / 0.95)

    pause = np.zeros(int(0.5 * rate))
    return Response(content=sounds.wav_bytes(np.concatenate([level(before), pause, level(after)])), media_type="audio/wav",
                    headers={"Cache-Control": "no-store"})


class EmojiSuggestion(Out):
    word: int  # word number in the video's transcript
    text: str
    emoji: str


@router.post("/clips/{clip_id}/caption-emoji", response_model=list[EmojiSuggestion])
def caption_emoji(clip_id: int, body: CaptionsRequest) -> list[EmojiSuggestion]:
    """Emoji that fit the words of an (unsaved) document, at most one every 2.5 seconds. Nothing changes until
    the editor applies the ones the user keeps."""
    from backend.pipeline import runner
    from backend.services import emoji, storage

    try:
        doc = upgrade.load(body.document)
    except (upgrade.Unreadable, upgrade.TooNew, ValidationError) as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    transcript = runner.load_transcript(storage.project_dir(project))
    if transcript is None:
        return []
    track = doc.captions()
    edits = track.word_edits if track else {}
    spans = [(it.source_in, it.source_out) for it in doc.main().items]
    out: list[EmojiSuggestion] = []
    last = -1e9
    for i, w in enumerate(transcript.words):
        mid = (w.start + w.end) / 2
        if not any(a <= mid <= b for a, b in spans) or w.start - last < 2.5:
            continue
        text = edits.get(str(i), w.text)
        pick = emoji.suggest_for(text)
        if pick:
            out.append(EmojiSuggestion(word=i, text=text, emoji=pick))
            last = w.start
    return out


class CaptionLookIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    style: dict


class CaptionLookOut(Out):
    name: str
    style: dict


def _looks() -> list[dict]:
    v = db.get_setting("caption_looks")
    return v if isinstance(v, list) else []


@router.get("/caption-looks", response_model=list[CaptionLookOut])
def list_caption_looks() -> list[CaptionLookOut]:
    """Caption looks the user saved, to use on any clip."""
    return [CaptionLookOut(**x) for x in _looks()]


@router.post("/caption-looks", response_model=list[CaptionLookOut])
def save_caption_look(body: CaptionLookIn) -> list[CaptionLookOut]:
    from backend.timeline.document import CaptionStyleDoc

    try:
        style = CaptionStyleDoc.model_validate(body.style).model_dump(by_alias=True)
    except ValidationError as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))
    name = body.name.strip()
    looks = [x for x in _looks() if x.get("name") != name]
    if len(looks) >= 30:
        raise fail("unexpected", message="You can keep 30 caption looks. Delete one first.")
    looks.append({"name": name, "style": style})
    db.set_setting("caption_looks", looks)
    return [CaptionLookOut(**x) for x in looks]


@router.delete("/caption-looks/{name}", response_model=list[CaptionLookOut])
def delete_caption_look(name: str) -> list[CaptionLookOut]:
    looks = [x for x in _looks() if x.get("name") != name]
    db.set_setting("caption_looks", looks)
    return [CaptionLookOut(**x) for x in looks]


@router.get("/registry", response_model=list[registry.RegistryEntry])
def get_registry() -> list[registry.RegistryEntry]:
    """Everything the editor can offer: transitions, text animations, caption styles, fonts and stickers (later
    looks and effects too). Entries whose preview doesn't match the export closely enough come marked hidden."""
    return registry.public()


class SwearOut(Out):
    """The swear words heard in an unsaved edit (brief section 6.5), and what happens to them in this clip."""

    words: list[tuple[float, float, str]]  # start, end on the timeline, the word as said
    spans: list[tuple[float, float]]  # where the sound is muted or bleeped
    audio: Literal["leave", "mute", "bleep"]
    stars: bool
    own: bool  # the clip's own choice (False: the setting for downloads)


@router.post("/clips/{clip_id}/timeline-swears", response_model=SwearOut)
def timeline_swears(clip_id: int, body: CaptionsRequest) -> SwearOut:
    from backend.pipeline import clean, runner
    from backend.services import storage

    doc = _doc_of(body)
    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    transcript = runner.load_transcript(storage.project_dir(project))
    s = clean.settings()
    choice = clean.choice_for(doc, None, s)
    hits = clean.found(doc, transcript, s.words) if transcript is not None else []
    return SwearOut(words=[(a, b, t) for _i, a, b, t in hits], spans=clean.spans(hits, doc.duration),
                    audio=choice.audio, stars=choice.stars, own=doc.clean is not None)
