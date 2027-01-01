"""Translated captions (brief section 5.5): what languages are offered and how (AI, or an offline model to download),
translating a clip's caption groups, the second language as text layers for the preview, and as an .srt file.
The editor keeps the translation in the captions track of the edit, where every line stays editable."""

from __future__ import annotations

from typing import Annotated, Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, Path, Response
from pydantic import Field

from backend import db
from backend.api.common import fail, get_clip_row, get_project_row
from backend.models import ActionResult, Out
from backend.pipeline import argos, translate
from backend.services import budget, storage
from backend.timeline import translation
from backend.timeline.document import CaptionTranslation, TextItem

router = APIRouter(tags=["translations"])

NATIVE_NOTE = ("Machine translations can be wrong or sound odd. Before an important post, ask someone who speaks "
               "the language to check it.")
ARGOS_SOURCE = "https://github.com/argosopentech/argos-translate"


class LanguageOut(Out):
    code: str
    name: str
    offline: Literal["ready", "download", "none"]  # an offline model is installed, can be downloaded, or doesn't exist
    via_english: bool = False
    download: list[str] = []  # directions still to download, like "en_es"
    models: list[str] = []  # every direction used, downloaded or not


class TranslateOptions(Out):
    source: str  # the clip's spoken language
    source_name: str
    ai: bool  # AI mode is on, a key is saved and the month's budget isn't used up
    ai_note: str = ""
    languages: list[LanguageOut]
    native_note: str = NATIVE_NOTE
    offline_about: str


def _clip_language(clip_id: int) -> tuple[dict, dict, Optional[object]]:
    from backend.pipeline import runner

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
    return clip, project, runner.load_transcript(storage.project_dir(project))


def _ai_state() -> tuple[Optional[tuple[str, str]], str]:
    from backend import config
    from backend.services import secrets

    if db.get_setting("picking_mode") != "ai":
        return None, "AI mode is off in Settings, so translations are made offline on this computer."
    key = secrets.get_api_key()
    if not key:
        return None, "AI mode is on, but no Anthropic key is saved."
    if budget.paused():
        return None, budget.pause_note()
    model_key = db.get_setting("ai_model") or config.AI_DEFAULT_MODEL
    return config.AI_MODELS.get(model_key, config.AI_MODELS[config.AI_DEFAULT_MODEL])["id"], key


@router.get("/api/clips/{clip_id}/translate", response_model=TranslateOptions)
def options(clip_id: int) -> TranslateOptions:
    _clip, _p, transcript = _clip_language(clip_id)
    src = (getattr(transcript, "language", None) or "en").split("-")[0]
    ai, note = _ai_state()
    packages = argos.index()
    langs = []
    for code, name in sorted(translate.LANGUAGES.items(), key=lambda kv: kv[1]):
        if code == src:
            continue
        steps = argos.route(src, code, packages)
        if steps is None:
            langs.append(LanguageOut(code=code, name=name, offline="none"))
            continue
        missing = [f"{a}_{b}" for a, b in steps if not argos.installed(a, b)]
        langs.append(LanguageOut(code=code, name=name, offline="download" if missing else "ready",
                                 via_english=len(steps) == 2, download=missing, models=[f"{a}_{b}" for a, b in steps]))
    about = ("Offline translations use Argos Translate's free models, downloaded once per language from the Argos "
             "package index when you ask, and run on this computer. The captions never leave it.")
    return TranslateOptions(source=src, source_name=translate.language_name(src), ai=ai is not None, ai_note=note,
                            languages=langs, offline_about=about)


class TranslateRequest(Out):
    document: dict  # the edit as it is in the editor
    lang: str = Field(pattern=r"^[a-z]{2,3}$")
    how: Literal["ai", "offline", "blank"] = "ai"  # blank: the lines, to type the translation yourself


class TranslateOut(Out):
    translation: CaptionTranslation
    source: Literal["ai", "offline", "typed"]
    cost_usd: float = 0.0
    note: str = ""


@router.post("/api/clips/{clip_id}/translate", response_model=TranslateOut)
def translate_clip(clip_id: int, body: TranslateRequest) -> TranslateOut:
    from backend.api.smart import DocRequest, Loaded
    from backend.pipeline import select_ai

    if body.lang not in translate.LANGUAGES:
        raise fail("unexpected", status=422, message="ClipMaker can't translate into that language.")
    got = Loaded(clip_id, DocRequest(document=body.document))
    src = (got.transcript.language or "en").split("-")[0]
    if body.lang == src:
        raise fail("unexpected", status=422, message="The clip is already in that language.")
    lines = translate.source_lines(got.doc, got.transcript)
    if not lines:
        raise fail("unexpected", status=422, message="There are no words in this clip to translate.")
    pos = translation.default_position(got.doc)
    if body.how == "blank":
        return TranslateOut(translation=translate.build(lines, ["" for _ in lines], body.lang, "typed", pos), source="typed")
    cost, note = 0.0, ""
    if body.how == "ai":
        ai, why = _ai_state()
        if ai is None:
            raise fail("unexpected", status=409, message=why)
        try:
            texts, cost = translate.translate_ai(lines, src, body.lang, model=ai[0], api_key=ai[1])
        except select_ai.AIError as exc:
            if exc.budget:
                raise fail("unexpected", status=409, message=budget.pause_note())
            raise fail("unexpected", status=502, message=f"The AI didn't answer ({exc.user_message}). Try again, or translate offline.")
        source: Literal["ai", "offline", "typed"] = "ai"
    else:
        steps = argos.route(src, body.lang)
        if steps is None:
            raise fail("unexpected", status=409, message=f"There's no offline model for {translate.language_name(body.lang)} yet.")
        if any(not argos.installed(a, b) for a, b in steps):
            raise fail("unexpected", status=409, message=f"Download the offline model for {translate.language_name(body.lang)} first.")
        texts = translate.translate_offline(lines, src, body.lang)
        source = "offline"
        if len(steps) == 2:
            note = "Translated through English, so a little more may be lost than usual."
    return TranslateOut(translation=translate.build(lines, texts, body.lang, source, pos), source=source,
                        cost_usd=round(cost, 4), note=note)


# --- offline models -----------------------------------------------------------------------------------------


class ModelOut(Out):
    pair: str
    state: Literal["missing", "running", "done", "failed"]
    done: int = 0
    total: Optional[int] = None
    error: Optional[str] = None
    license: str = ""  # the package's own README, once downloaded
    license_name: str = ""  # the license that README names for the model, "" if none


def _model_out(src: str, dst: str) -> ModelOut:
    j = argos.job(src, dst)
    if argos.installed(src, dst):
        return ModelOut(pair=f"{src}_{dst}", state="done", license=argos.license_text(src, dst),
                        license_name=argos.license_name(src, dst))
    if j:
        return ModelOut(pair=f"{src}_{dst}", state=j["state"] if j["state"] != "done" else "failed", done=j["done"],
                        total=j["total"], error=j["error"])
    return ModelOut(pair=f"{src}_{dst}", state="missing")  # the size is learnt when the download starts, not before


Code = Annotated[str, Path(pattern=r"^[a-z]{2,3}$")]


@router.get("/api/translate/models/{src}/{dst}", response_model=ModelOut)
def model_state(src: Code, dst: Code) -> ModelOut:
    return _model_out(src, dst)


@router.post("/api/translate/models/{src}/{dst}", response_model=ModelOut)
def model_download(src: Code, dst: Code) -> ModelOut:
    if argos.route(src, dst) != [(src, dst)]:
        raise fail("unexpected", status=404, message="There's no offline model for that direction.")
    if not argos.installed(src, dst):
        argos.start_install(src, dst)
    return _model_out(src, dst)


@router.delete("/api/translate/models/{src}/{dst}", response_model=ActionResult)
def model_remove(src: Code, dst: Code) -> ActionResult:
    argos.remove(src, dst)
    return ActionResult(ok=True, message="Removed the offline model.")


# --- on screen and as subtitles -------------------------------------------------------------------------------


class TranslationLayers(Out):
    items: list[TextItem]


@router.post("/api/clips/{clip_id}/timeline-translation", response_model=TranslationLayers)
def timeline_translation(clip_id: int, body: dict) -> TranslationLayers:
    """The second language of an unsaved edit as text layers, exactly as the export adds them."""
    from backend.api.smart import DocRequest, Loaded

    got = Loaded(clip_id, DocRequest(document=body.get("document") or {}), need_words=False)
    if got.transcript is None:
        return TranslationLayers(items=[])
    return TranslationLayers(items=translation.items(got.doc, got.transcript))


@router.get("/api/clips/{clip_id}/translation.srt")
def translation_srt(clip_id: int) -> Response:
    """The saved edit's second language as an .srt file, on the clip's own time."""
    from backend.pipeline import runner
    from backend.timeline import store

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        project = get_project_row(conn, clip["project_id"])
        doc, _, _ = store.load(conn, clip_id)
    tr = translation.of(doc)
    transcript = runner.load_transcript(storage.project_dir(project))
    if tr is None or transcript is None:
        raise fail("unexpected", status=404, message="This clip has no translated captions yet.")
    text = translation.srt(doc, transcript)
    name = storage.clip_filename(clip["rank"], clip["title"] or f"Clip {clip['rank']}", f".{tr.lang}.srt")
    return Response(text.encode("utf-8"), media_type="application/x-subrip", headers={
        "Content-Disposition": f"attachment; filename=\"captions.{tr.lang}.srt\"; filename*=UTF-8''{quote(name)}",
    })
