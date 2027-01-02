"""Smart tools for a clip in the editor: filler words, pauses, fit to length, key words for the captions and
title ideas. Each one only suggests (the editor shows the list for review); nothing here changes the clip.

They read the edit as it is in the editor (it may not be saved yet), so the body carries the document."""

from __future__ import annotations

import re
from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import Field

from backend import config, db
from backend.api.common import fail, get_clip_row, get_project_row
from backend.models import Out
from backend.pipeline import runner, smart
from backend.services import storage
from backend.timeline import compiler

router = APIRouter(prefix="/api/clips", tags=["smart"])


class DocRequest(Out):
    document: dict  # the edit as it is in the editor


class Loaded:
    def __init__(self, clip_id: int, body: DocRequest, need_words: bool = True):
        from backend.timeline import upgrade

        with db.db() as conn:
            clip = get_clip_row(conn, clip_id)
            self.project = get_project_row(conn, clip["project_id"])
        self.pdir = storage.project_dir(self.project)
        self.transcript = runner.load_transcript(self.pdir)
        if need_words and (self.transcript is None or not self.transcript.words):
            raise fail("unexpected", status=404, message="There are no words in this video to work with.")
        try:
            self.doc = upgrade.load(body.document)
        except (upgrade.Unreadable, upgrade.TooNew) as exc:
            raise fail("bad_timeline", message=str(exc)[:300])
        self.spans = list(compiler.word_spans(self.doc, self.transcript, "src")) if self.transcript else []
        track = self.doc.captions()
        edits = track.word_edits if track else {}
        seen: set[int] = set()
        self.words: list[smart.ClipWord] = []
        self.shown: dict[int, str] = {}  # the words as the captions show them (corrected), for the AI
        for _it, i, w, s, e in sorted(self.spans, key=lambda x: x[3]):
            if i in seen:
                continue  # the same moment used twice: once is enough to judge it
            seen.add(i)
            self.words.append(smart.ClipWord(i, w.text, s, e))
            self.shown[i] = edits.get(str(i), w.text) or w.text

    def ai(self) -> Optional[tuple[str, str]]:
        """(model id, key) when a key is saved, else None."""
        from backend.services import secrets

        key = secrets.get_api_key()
        if not key:
            return None
        settings = db.all_settings()
        model_key = settings.get("ai_model") or config.AI_DEFAULT_MODEL
        return config.AI_MODELS.get(model_key, config.AI_MODELS[config.AI_DEFAULT_MODEL])["id"], key


def _ai_failed(exc) -> str:
    return f"The AI didn't answer ({exc.user_message})"


# --- filler words ------------------------------------------------------------------------------------------


class FillerOut(Out):
    kind: Literal["filler", "repeat"]
    words: list[int]  # word numbers in the transcript to take out
    text: str
    t: float  # timeline seconds
    before: str
    after: str


class FillersOut(Out):
    fillers: list[FillerOut]


@router.post("/{clip_id}/find-fillers", response_model=FillersOut)
def find_fillers(clip_id: int, body: DocRequest) -> FillersOut:
    """"Um", "uh", "er", "ah", "hmm" and words said twice by accident, for review. "Like" and "so" are never
    on the list: they are often meant."""
    got = Loaded(clip_id, body)
    return FillersOut(fillers=[FillerOut(**vars(f)) for f in smart.find_fillers(got.words)])


# --- pauses --------------------------------------------------------------------------------------------------


class PausesRequest(DocRequest):
    min_length: float = Field(0.6, ge=0.3, le=2.0)  # seconds: quiet at least this long counts


class PauseOut(Out):
    t: float
    length: float
    cuts: list[tuple[float, float]]  # source seconds to take out
    saves: float
    where: Literal["start", "middle", "end"]
    before: str
    after: str


class PausesOut(Out):
    pauses: list[PauseOut]
    saves: float


@router.post("/{clip_id}/find-pauses", response_model=PausesOut)
def find_pauses(clip_id: int, body: PausesRequest) -> PausesOut:
    """Quiet stretches between words longer than `min_length`, measured on the sound, each shortened to a
    natural gap."""
    from backend.pipeline import emphasis as em

    got = Loaded(clip_id, body)
    preview = got.pdir / "preview" / "preview.mp4"
    if not preview.is_file():
        raise fail("unexpected", status=404, message="This video isn't ready yet.")
    items = got.doc.main().items
    index = {it.id: n for n, it in enumerate(items)}
    spoken = [smart.Spoken(i, w.text, index[it.id], max(w.start, it.source_in), min(w.end, it.source_out), s, e)
              for it, i, w, s, e in got.spans]
    pieces = {}
    for n in sorted({w.piece for w in spoken}):
        it = items[n]
        pieces[n] = smart.Piece(n, it.source_in, it.source_out, it.speed, em.pcm(preview, it.source_in, it.source_out))
    found = smart.find_pauses(spoken, pieces, 0, len(items) - 1, body.min_length)
    return PausesOut(pauses=[PauseOut(**vars(p)) for p in found], saves=round(sum(p.saves for p in found), 3))


# --- fit to length -------------------------------------------------------------------------------------------


class FitRequest(DocRequest):
    target: Optional[float] = Field(None, ge=5, le=600)  # seconds; empty: Auto
    use_ai: bool = False


class SentenceOut(Out):
    n: int
    words: list[int]
    text: str
    t: float
    end: float
    saves: float
    drop: bool
    fixed: Literal["", "hook", "payoff"]


class FitOut(Out):
    sentences: list[SentenceOut]
    duration: float
    length_after: float
    target: Optional[float]
    source: Literal["scoring", "ai"]
    cost_usd: float = 0.0
    note: str = ""


@router.post("/{clip_id}/fit-length", response_model=FitOut)
def fit_length(clip_id: int, body: FitRequest) -> FitOut:
    """Sentences to drop so the clip is at most `target` seconds, keeping the first (the hook) and the last
    (the payoff). Auto: bring a long clip down to a minute, else drop only the sentences that add little."""
    got = Loaded(clip_id, body)
    t = got.transcript
    sentence_of = {i: s.id for s in t.sentences for i in range(s.first_word, s.last_word + 1)}
    duration = got.doc.duration
    sentences = smart.clip_sentences(got.words, sentence_of, duration)
    if len(sentences) < 3:
        return FitOut(sentences=[SentenceOut(**vars(s)) for s in sentences], duration=duration, length_after=duration,
                      target=body.target, source="scoring",
                      note="This clip has too few sentences to drop any: trim it on the timeline instead.")
    note, source, cost = "", "scoring", 0.0
    if body.target is not None and duration <= body.target + 0.05:
        note = f"The clip is already {duration:.0f} seconds, no longer than that."
        smart.fit_free(sentences, duration, duration)
    else:
        ai = got.ai() if body.use_ai else None
        if body.use_ai and ai is None:
            note = "No Anthropic key is saved, so ClipMaker chose by itself."
        if ai is not None:
            from backend.pipeline import select_ai

            try:
                for s in sentences:
                    s.text = " ".join(got.shown.get(i, "") for i in s.words).strip() or s.text
                _, cost = smart.fit_ai(sentences, duration, body.target, model=ai[0], api_key=ai[1])
                source = "ai"
            except select_ai.AIError as exc:
                note = _ai_failed(exc) + ", so ClipMaker chose by itself."
                ai = None
        if ai is None:
            if body.target is None:
                smart.fit_auto(sentences, duration)
            else:
                smart.fit_free(sentences, duration, body.target)
        after = smart.length_after(sentences, duration)
        if body.target is not None and after > body.target + 0.5 and not note:
            note = (f"Keeping the first and last sentences, {after:.0f} seconds is as short as it gets by dropping "
                    "sentences. Trim on the timeline for the rest.")
    return FitOut(sentences=[SentenceOut(**vars(s)) for s in sentences], duration=duration,
                  length_after=smart.length_after(sentences, duration), target=body.target, source=source,
                  cost_usd=round(cost, 4), note=note)


# --- key words and emoji for the captions ------------------------------------------------------------------


class KeywordsRequest(DocRequest):
    use_ai: bool = False


class KeyWordOut(Out):
    i: int
    text: str
    t: float


class EmojiOut(Out):
    i: int
    text: str
    emoji: str


class KeywordsOut(Out):
    keywords: list[KeyWordOut]
    emoji: list[EmojiOut]
    source: Literal["words", "ai"]
    cost_usd: float = 0.0
    note: str = ""


@router.post("/{clip_id}/keywords", response_model=KeywordsOut)
def keywords(clip_id: int, body: KeywordsRequest) -> KeywordsOut:
    """Words to show in the keyword colour (numbers and names first, without AI), and with AI also a few
    emoji, for review."""
    from backend.services import emoji

    got = Loaded(clip_id, body)
    by_i = {w.i: w for w in got.words}
    note = ""
    ai = got.ai() if body.use_ai else None
    if body.use_ai and ai is None:
        note = "No Anthropic key is saved, so these were picked from the words themselves."
    if ai is not None:
        from backend.pipeline import select_ai

        shown = [smart.ClipWord(w.i, got.shown.get(w.i, w.text), w.t, w.end) for w in got.words]
        try:
            keys, picks, cost = smart.keywords_ai(shown, model=ai[0], api_key=ai[1],
                                                  known_emoji=lambda c: emoji.normalize(c) if c and emoji.known(c) else None)
            return KeywordsOut(keywords=[KeyWordOut(i=i, text=got.shown[i], t=by_i[i].t) for i in keys],
                               emoji=[EmojiOut(i=i, text=got.shown[i], emoji=c) for i, c in picks],
                               source="ai", cost_usd=round(cost, 4))
        except select_ai.AIError as exc:
            note = _ai_failed(exc) + ", so these were picked from the words themselves."
    keys = smart.guess_keywords(got.words)
    picks = []
    for i in keys:
        c = emoji.suggest_for(got.shown.get(i, ""))
        if c:
            picks.append(EmojiOut(i=i, text=got.shown[i], emoji=c))
    return KeywordsOut(keywords=[KeyWordOut(i=i, text=got.shown[i], t=by_i[i].t) for i in keys], emoji=picks,
                       source="words", note=note)


# --- title ideas -------------------------------------------------------------------------------------------------


class TitlesOut(Out):
    titles: list[str]
    cost_usd: float
    source: Literal["ai", "free"] = "ai"


class TitlesRequest(DocRequest):
    free: bool = False  # the free ideas even when AI mode is on


def sentence_texts(got: Loaded) -> list[str]:
    """The clip's sentences in timeline order, as its captions show them."""
    t = got.transcript
    sentence_of = {i: s.id for s in t.sentences for i in range(s.first_word, s.last_word + 1)}
    return [" ".join(x for x in (got.shown.get(i, "") for i in s.words) if x).strip()
            for s in smart.clip_sentences(got.words, sentence_of, got.doc.duration)]


def topic_word(got: Loaded, min_said: int = 0) -> str:
    """The word the clip is most about, guessed without AI: a guessed key word that comes back, else the first one.
    A word said twice in a row ("basic basic": a stutter, or the listening model repeating itself) counts once.
    With `min_said`, nothing ("") unless the word comes up at least that many times."""
    picks = [got.shown.get(i, "") for i in smart.guess_keywords(got.words)]
    picks = [re.sub(r"[^\w'-]", "", p) for p in picks]
    picks = [p for p in picks if len(p) >= 4 and p.replace("'", "").replace("-", "").isalpha()]
    if not picks:
        return ""
    counts = {p.lower(): 0 for p in picks}
    last = ""
    for w in got.words:
        b = re.sub(r"[^\w'-]", "", got.shown.get(w.i, "")).lower()
        if b in counts and b != last:
            counts[b] += 1
        last = b
    best = max(picks, key=lambda p: (counts[p.lower()], -picks.index(p)))
    return best if counts[best.lower()] >= min_said else ""


@router.post("/{clip_id}/hook-titles", response_model=TitlesOut)
def hook_titles(clip_id: int, body: TitlesRequest) -> TitlesOut:
    """Three hook title ideas. In AI mode (with a saved key) the AI writes them, for a little money; otherwise they
    are made from the clip's own strongest lines, for free. Either way they stay true to what the clip says."""
    from backend.pipeline import select_ai

    got = Loaded(clip_id, body)
    ai = None if body.free or db.get_setting("picking_mode") != "ai" else got.ai()
    if ai is None:
        titles = smart.titles_free(sentence_texts(got), topic_word(got))
        if not titles:
            raise fail("unexpected", status=422, message="This clip has too few words to make a title from. Write one yourself in Text.")
        return TitlesOut(titles=titles, cost_usd=0.0, source="free")
    text = " ".join(got.shown.get(w.i, w.text) for w in got.words)
    try:
        titles, cost = smart.titles_ai(text, model=ai[0], api_key=ai[1])
    except select_ai.AIError as exc:
        raise fail("unexpected", status=502, message=_ai_failed(exc) + ". Try again in a moment.")
    return TitlesOut(titles=titles, cost_usd=round(cost, 4), source="ai")


# --- teaser opening ------------------------------------------------------------------------------------------


class TeaserOut(Out):
    found: bool
    words: list[int] = Field(default_factory=list)  # word numbers in the transcript
    source_start: float = 0.0
    source_end: float = 0.0
    t: float = 0.0  # where it is now, on the clip's timeline
    text: str = ""
    reasons: list[str] = Field(default_factory=list)


@router.post("/{clip_id}/teaser", response_model=TeaserOut)
def suggest_teaser(clip_id: int, body: DocRequest) -> TeaserOut:
    """The best two or three seconds of the payoff, to show first (brief section 6.2). Only a suggestion: the
    editor plays it and adds it when asked."""
    from backend.pipeline import teaser

    got = Loaded(clip_id, body)
    heard = [(w.i, w.t, w.end) for w in got.words]
    found = teaser.suggest(got.transcript, runner.load_signals(got.pdir), heard, got.doc.duration)
    if found is None:
        return TeaserOut(found=False)
    return TeaserOut(found=True, words=found.words, source_start=found.source_start, source_end=found.source_end,
                     t=found.t, text=found.text, reasons=found.reasons)
