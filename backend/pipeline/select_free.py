"""Stage 5, free mode: find good moments without AI, from the words and the sound.

Every candidate is a run of whole sentences between `lo` and `hi` seconds long. It is scored on five
things (strong opening, energy, reactions, most-replayed parts, a complete thought) minus penalties
(starting mid-thought, long silences, intros/outros). Sponsor reads are never included. Scores are 0..100.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

import numpy as np

from backend import config
from backend.models import Candidate, Signals, Transcript, Why, WhyPart

CONNECTORS = {
    "and", "but", "so", "because", "or", "then", "also", "which", "like", "um", "uh", "plus", "anyway", "anyways",
    "although", "though", "however", "therefore", "besides", "nor", "yet", "cause", "'cause", "whereas",
}
DANGLING = {"the", "a", "an", "to", "of", "with", "for", "in", "on", "at", "my", "your", "our", "their", "is", "are", "was"}
REFERRING = {"it", "this", "that", "these", "those", "he", "she", "they", "him", "her", "them", "there", "here"}
HOOK_PATTERNS = [
    r"\b(here'?s|this is) (the|why|how|what)\b", r"\bthe (secret|truth|key|problem|reason|biggest|best|worst|number one)\b",
    r"\b(never|always|nobody|everyone|everybody|no one)\b", r"\bmost people\b", r"\byou (need|have|should|won'?t|can'?t|will)\b",
    r"\b(why|how|what if|what happens)\b", r"\bi (can'?t believe|was shocked|realized|learned|discovered)\b",
    r"\b(stop|don'?t)\b", r"\b\d+\b", r"\b(mistake|lesson|crazy|insane|wild|incredible|unbelievable)\b",
]
REACTION_WORDS = re.compile(r"\b(haha+|hahaha|lol|wow|whoa|oh my god|omg|no way|holy|wait what)\b|\[(laugh|applause)", re.I)
HOWTO = re.compile(r"\b(how to|step|tip|trick|here'?s how|the way to|you can|first,|second,|make sure)\b", re.I)
STORY = re.compile(r"\b(i remember|one time|one day|when i was|years ago|this one time|so there i was|back when)\b", re.I)
FUNNY = re.compile(r"\b(haha+|lol|funny|hilarious|joke|laugh)", re.I)
DEBATE = re.compile(r"\b(i disagree|wrong|the truth is|honestly|controversial|unpopular opinion|i think)\b", re.I)
INSIGHT = re.compile(r"\b(the key|the secret|important|lesson|learned|realized|the reason|because)\b", re.I)
INTRO_OUTRO = re.compile(
    r"\b(subscribe|welcome back|hey guys|hi everyone|what'?s up everyone|thanks for watching|thank you for watching|"
    r"see you (next time|in the next)|link in the description|hit the (bell|like)|smash that|before we (start|begin|get started)|"
    r"in today'?s video|in this video)\b", re.I)
SPONSOR = re.compile(
    r"\b(sponsored by|this video is (brought to you|sponsored)|today'?s sponsor|promo code|use code|discount code|"
    r"thanks to .{0,30} for sponsoring|percent off|% off|free trial|sign up (today|now) at)\b", re.I)
SENTENCE_END = re.compile(r"[.!?。！？…]['\"”’)]*$")


@dataclass
class _S:
    start: float
    end: float
    text: str
    words: int
    loud: float
    rate: float
    jumps: float
    heat: float
    hook: float
    connector: bool
    referring: bool
    mid_sentence: bool  # the sentence before didn't finish (split at a pause)
    complete: bool
    pause_after: float
    gap_inside: float
    intro_outro: bool
    sponsor: bool
    reaction_words: bool
    question: bool
    speaker: Optional[int] = None
    jump_times: tuple[float, ...] = ()
    word_times: tuple[tuple[str, float, float], ...] = ()  # (text, start, end) of its words


def _first_word(text: str) -> str:
    m = re.match(r"\W*([\w']+)", text.lower())
    return m.group(1) if m else ""


def hook_score(text: str) -> float:
    t = text.lower()
    hits = sum(1 for p in HOOK_PATTERNS if re.search(p, t))
    score = min(1.0, hits / 2.5)
    if t.rstrip().endswith("?"):
        score = max(score, 0.7)
    words = len(t.split())
    if words <= 3:
        score *= 0.5  # "Yeah." is not a hook
    elif words > 30:
        score *= 0.7
    return score


def _mean_over(values: list[float], step: float, a: float, b: float, default: float) -> float:
    if not values:
        return default
    i, j = int(a / step), max(int(a / step) + 1, int(math.ceil(b / step)))
    chunk = values[i:j]
    return float(np.mean(chunk)) if chunk else default


def _heat_at(heatmap, a: float, b: float) -> float:
    vals = [p.value for p in heatmap if p.end > a and p.start < b]
    return float(np.mean(vals)) if vals else 0.0


def _analyse(transcript: Transcript, sig: Signals, start: float, end: float) -> tuple[list[_S], list[int]]:
    words = transcript.words
    sentences = transcript.sentences
    keep = [k for k, s in enumerate(sentences) if s.start >= start - 0.01 and s.end <= end + 0.01]
    heat_max = max((p.value for p in sig.heatmap), default=0.0) or 1.0
    infos: list[_S] = []
    for pos, k in enumerate(keep):
        s = sentences[k]
        wlist = words[s.first_word: s.last_word + 1]
        gaps = [b.start - a.end for a, b in zip(wlist, wlist[1:])]
        nxt = sentences[k + 1].start if k + 1 < len(sentences) else s.end + 2.0
        first = _first_word(s.text)
        duration_whole = transcript.duration or (sentences[-1].end if sentences else 0)
        near_edges = s.start < max(60.0, 0.06 * duration_whole) or s.end > duration_whole - max(60.0, 0.06 * duration_whole)
        jt = tuple(t for t in sig.jumps if s.start <= t <= s.end + 1.5)
        infos.append(_S(
            start=s.start, end=s.end, text=s.text, words=len(wlist),
            loud=_mean_over(sig.loudness, sig.step, s.start, s.end, -30.0),
            rate=len(wlist) / max(s.end - s.start, 0.3),
            jumps=len(jt),
            heat=_heat_at(sig.heatmap, s.start, s.end) / heat_max,
            hook=hook_score(s.text),
            connector=first in CONNECTORS,
            referring=first in REFERRING,
            mid_sentence=k > 0 and not SENTENCE_END.search(sentences[k - 1].text.strip()) and bool(re.match(r"\W*[a-z]", s.text)),
            complete=bool(SENTENCE_END.search(s.text.strip())),
            pause_after=max(0.0, nxt - s.end),
            gap_inside=max(gaps, default=0.0),
            intro_outro=near_edges and bool(INTRO_OUTRO.search(s.text)),
            sponsor=bool(SPONSOR.search(s.text)),
            reaction_words=bool(REACTION_WORDS.search(s.text)),
            question=s.text.strip().endswith("?"),
            speaker=s.speaker,
            jump_times=jt,
            word_times=tuple((w.text, w.start, w.end) for w in wlist),
        ))
    return infos, keep


def _z(value: float, mean: float, std: float) -> float:
    return (value - mean) / std if std > 1e-6 else 0.0


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


FILLERS = {"um", "uh", "erm", "er", "uhm", "umm", "uhh", "hmm", "mm", "like", "so", "well", "okay", "ok", "basically",
           "actually", "anyway", "right", "yeah"}
CURIOUS = re.compile(r"\b(why|how come|what if|what happens|here'?s (why|how|what)|the (secret|reason|truth) (is|about|behind)|"
                     r"guess what|you won'?t believe|did you know|ever wondered)\b", re.I)
LAUGH_WORDS = re.compile(r"\b(haha+|hahaha|lol|laugh\w*)\b|\[laugh", re.I)
EXCHANGE_BONUS = 6.0  # points: a question and its whole answer (two voices)
PUNCHLINE_BONUS = 5.0  # points: a set-up, then the laugh, and the clip ends soon after
MID_ANSWER = 8.0  # points off: starts in the middle of an answer, its question just before
BEFORE_ANSWER = 8.0  # points off: ends on a question that the other voice answers after the clip
LAUGH_AFTER = 6.0  # points off: the big reaction comes just after the clip ends


@dataclass
class _Ctx:
    loud_mean: float
    loud_std: float
    rate_mean: float
    rate_std: float
    weights: dict
    total_weight: float
    ideal: float
    lo: float
    hi: float
    chapter_edges: list[float]
    has_heat: bool


def _context(infos: list[_S], sig: Signals, lo: float, hi: float) -> _Ctx:
    loud = np.array([s.loud for s in infos]) if infos else np.zeros(1)
    rate = np.array([s.rate for s in infos]) if infos else np.zeros(1)
    weights = dict(config.FREE_WEIGHTS)
    has_heat = bool(sig.heatmap)
    if not has_heat:
        weights.pop("heatmap")
    return _Ctx(loud_mean=float(np.median(loud)), loud_std=float(loud.std()) or 1.0, rate_mean=float(np.median(rate)),
                rate_std=float(rate.std()) or 1.0, weights=weights, total_weight=sum(weights.values()),
                ideal=lo + 0.55 * (hi - lo), lo=lo, hi=hi, chapter_edges=[c.start for c in sig.chapters if c.start > 0],
                has_heat=has_heat)


def _clock(t: float) -> str:
    t = max(0, int(round(t)))
    return f"{t // 60}:{t % 60:02d}"


def _quote(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return f"“{text}”"


def _opening_checks(first: _S) -> dict[str, float]:
    """The first sentence: does it hook, make sense alone, raise a question, start cleanly (no filler, no pause
    in the first 2 seconds)? Each 0..1."""
    alone = 0.0 if (first.connector or first.mid_sentence) else 0.4 if first.referring else 1.0
    if first.words < 4:
        alone *= 0.5
    question = 1.0 if first.question else 0.7 if CURIOUS.search(first.text) else 0.0
    early = [(t, a, b) for t, a, b in first.word_times if a < first.start + 2.0]
    fillers = sum(1 for t, _, _ in early if re.sub(r"[^\w']", "", t.lower()) in FILLERS)
    fillers += sum(1 for (t1, _, _), (t2, _, _) in zip(early, early[1:])
                   if f"{t1} {t2}".lower().strip(",.") in ("you know", "i mean", "kind of", "sort of"))
    pause = max((b2 - e1 for (_, _, e1), (_, b2, _) in zip(early, early[1:])), default=0.0)
    clean = max(0.0, 1.0 - 0.5 * fillers - (0.5 if pause > 0.7 else 0.0))
    return {"pull": first.hook, "alone": alone, "question": question, "clean": clean, "fillers": float(fillers),
            "pause": pause}


def _window(infos: list[_S], i: int, j: int, ctx: _Ctx) -> tuple[float, dict[str, float], list[WhyPart]]:
    """Score the run of sentences i..j: the total (0..100), its components (0..1) and the parts in plain words,
    whose points add up to the total before it is kept between 0 and 100."""
    win = infos[i: j + 1]
    first, last = infos[i], infos[j]
    nxt = infos[j + 1] if j + 1 < len(infos) else None
    dur = last.end - first.start
    t0 = first.start
    energy_raw = np.mean([_z(s.loud, ctx.loud_mean, ctx.loud_std) + 0.5 * _z(s.rate, ctx.rate_mean, ctx.rate_std) for s in win])
    oc = _opening_checks(first)
    loud_first = _sigmoid(_z(first.loud, ctx.loud_mean, ctx.loud_std))
    turn_ends = last.pause_after >= 0.4 or (nxt is not None and nxt.speaker is not None and nxt.speaker != last.speaker)
    comps = {
        # A pull (hook words, a question raised, a strong voice), kept whole only if the sentence stands on its
        # own and starts cleanly.
        "opening": ((0.60 * oc["pull"] + 0.20 * oc["question"] + 0.20 * loud_first)
                    * (0.55 + 0.45 * oc["alone"]) * (0.65 + 0.35 * oc["clean"])),
        "energy": _sigmoid(1.2 * float(energy_raw)),
        "reaction": min(1.0, (sum(s.jumps for s in win) + sum(0.5 for s in win if s.reaction_words)
                              + 0.5 * sum(s.jumps for s in win[len(win) * 2 // 3:])) / 2.0),
        "completeness": (0.45 * last.complete + 0.30 * turn_ends
                         + 0.25 * max(0.0, 1 - abs(dur - ctx.ideal) / max(ctx.hi - ctx.lo, 1.0))),
    }
    if ctx.has_heat:
        comps["heatmap"] = float(np.mean([s.heat for s in win]))
    parts: list[WhyPart] = []

    def pts(key: str) -> tuple[float, float]:
        top = 100 * ctx.weights[key] / ctx.total_weight
        return round(top * comps[key], 1), round(top, 1)

    # Opening.
    p, top = pts("opening")
    notes = []
    if oc["alone"] >= 1:
        notes.append("makes sense on its own")
    elif oc["alone"] < 0.5:
        notes.append("needs what was said before")
    if oc["fillers"]:
        notes.append("a filler word in the first 2 seconds")
    if oc["pause"] > 0.7:
        notes.append("a pause in the first 2 seconds")
    if comps["opening"] < 0.4 and not (oc["alone"] < 0.5 or oc["fillers"] or oc["pause"] > 0.7):
        # A weak opening says why, not only what is fine about it.
        notes.append("no question or striking words to pull people in" if oc["question"] < 0.7
                     else "a question, but said quietly and without striking words")
    if comps["opening"] >= 0.6:
        label = "Strong opening question" if oc["question"] >= 1 else "Strong opening"
    elif comps["opening"] >= 0.4:
        label = "Opens with a question" if oc["question"] >= 1 else "Good opening"
    else:
        label = "Slow start" if (oc["fillers"] or oc["pause"] > 0.7) else "Weak opening"
    parts.append(WhyPart(key="opening", label=label, detail=" · ".join([_quote(first.text)] + notes), points=p, max_points=top,
                         kind="good" if comps["opening"] >= 0.4 else "weak", spans=[(first.start, first.end)]))
    # Energy.
    p, top = pts("energy")
    liveliest = max(win, key=lambda s: _z(s.loud, ctx.loud_mean, ctx.loud_std) + 0.5 * _z(s.rate, ctx.rate_mean, ctx.rate_std))
    if comps["energy"] >= 0.6:
        parts.append(WhyPart(key="energy", label="Lively delivery", detail=f"liveliest at {_clock(liveliest.start - t0)}",
                             points=p, max_points=top, spans=[(liveliest.start, liveliest.end)]))
    elif comps["energy"] >= 0.4:
        parts.append(WhyPart(key="energy", label="Steady delivery", points=p, max_points=top, kind="info"))
    else:
        parts.append(WhyPart(key="energy", label="Quiet, slow delivery", detail="quieter and slower than the rest of the video",
                             points=p, max_points=top, kind="weak"))
    # Reaction.
    p, top = pts("reaction")
    moments = sorted({t for s in win for t in s.jump_times if t <= last.end + 1.5})
    laughs = [s for s in win if s.reaction_words]
    if comps["reaction"] > 0:
        at = moments[0] if moments else laughs[0].start
        laughing = any(LAUGH_WORDS.search(s.text) for s in win)
        big = comps["reaction"] >= 0.75
        what = ("Big laugh" if big else "A laugh") if laughing else ("Big reaction" if big else "A reaction")
        spans = [(max(t0, t - 1.5), min(last.end, t + 0.5)) for t in moments] + [(s.start, s.end) for s in laughs]
        detail = "a sudden burst of sound, like laughter or applause" if moments and not laughing else ""
        parts.append(WhyPart(key="reaction", label=f"{what} at {_clock(at - t0)}", detail=detail, points=p, max_points=top,
                             spans=spans))
    else:
        parts.append(WhyPart(key="reaction", label="No big reaction", points=0.0, max_points=top, kind="info"))
    # Most replayed.
    if ctx.has_heat:
        p, top = pts("heatmap")
        hot = max(win, key=lambda s: s.heat)
        if comps["heatmap"] >= 0.5:
            parts.append(WhyPart(key="heatmap", label="One of the most replayed parts", points=p, max_points=top,
                                 spans=[(hot.start, hot.end)]))
        else:
            parts.append(WhyPart(key="heatmap", label="Not among the most replayed parts", points=p, max_points=top, kind="info"))
    # Completeness.
    p, top = pts("completeness")
    story = bool(STORY.search(" ".join(s.text for s in win)))
    if comps["completeness"] >= 0.75:
        parts.append(WhyPart(key="completeness", label="Complete story" if story else "Complete thought",
                             detail="ends where the thought ends", points=p, max_points=top, spans=[(last.start, last.end)]))
    elif comps["completeness"] >= 0.5:
        parts.append(WhyPart(key="completeness", label="Mostly complete", points=p, max_points=top, kind="info",
                             spans=[(last.start, last.end)]))
    else:
        why = "the last sentence doesn't finish" if not last.complete else "the talking carries on straight after"
        parts.append(WhyPart(key="completeness", label="Ends a little abruptly", detail=why, points=p, max_points=top,
                             kind="weak", spans=[(last.start, last.end)]))

    score = sum(part.points for part in parts)
    pen = config.FREE_PENALTIES
    if first.connector or first.mid_sentence:
        word = _first_word(first.text)
        parts.append(WhyPart(key="connector_start", label="Starts mid-thought",
                             detail=f"with “{word}”" if first.connector and word else "the sentence before didn't finish",
                             points=-pen["connector_start"], kind="weak", spans=[(first.start, first.end)]))
    gaps = [(s.end, s.pause_after) for s in win[:-1] if s.pause_after > 2.5]
    inside = [s for s in win if s.gap_inside > 2.5]
    if gaps or inside:
        at = gaps[0][0] if gaps else inside[0].start
        parts.append(WhyPart(key="long_silence", label=f"A long silence at {_clock(at - t0)}", points=-pen["long_silence"],
                             kind="weak", spans=[(at, at + (gaps[0][1] if gaps else 0.5))]))
    if any(s.intro_outro for s in win):
        s = next(s for s in win if s.intro_outro)
        parts.append(WhyPart(key="intro_outro", label="Sounds like an intro or outro", detail=_quote(s.text, 60),
                             points=-pen["intro_outro"], kind="weak", spans=[(s.start, s.end)]))
    if any(first.start < e < last.end - 1 for e in ctx.chapter_edges):
        parts.append(WhyPart(key="chapters", label="Runs across two chapters", points=-5.0, kind="weak"))

    # Two voices: a question and its whole answer; not starting mid-answer or ending before it.
    voiced = all(s.speaker is not None for s in win)
    if voiced:
        early = [n for n, s in enumerate(win) if s.question and n < max(1, int(len(win) * 0.6))]
        for n in early:
            answer = [s for s in win[n + 1:] if s.speaker != win[n].speaker]
            if answer and answer[0] is win[n + 1] and turn_ends and last.speaker != win[n].speaker:
                parts.append(WhyPart(key="exchange", label="A question and its whole answer", points=EXCHANGE_BONUS,
                                     detail=_quote(win[n].text, 60),
                                     spans=[(win[n].start, win[n].end), (win[n + 1].start, last.end)]))
                break
        # Back to where this voice's turn began: was it answering a question from the other voice?
        k = i
        while k > 0 and infos[k - 1].speaker == first.speaker and infos[k].start - infos[k - 1].end < 1.5:
            k -= 1
        q = infos[k - 1] if k > 0 else None
        if q is not None and q.question and q.speaker is not None and q.speaker != first.speaker and infos[k].start - q.end < 1.5:
            parts.append(WhyPart(key="mid_answer",
                                 label="Starts with an answer, without its question" if k == i else "Starts in the middle of an answer",
                                 detail=f"the question before: {_quote(q.text, 50)}", points=-MID_ANSWER, kind="weak",
                                 spans=[(first.start, first.end)]))
        if last.question and nxt is not None and nxt.speaker is not None and nxt.speaker != last.speaker and nxt.start - last.end < 1.5:
            parts.append(WhyPart(key="before_answer", label="Ends before the answer", detail=_quote(last.text, 60),
                                 points=-BEFORE_ANSWER, kind="weak", spans=[(last.start, last.end)]))
    # A set-up and its punchline: the laugh comes late, after a set-up, and the clip ends soon after it.
    late = [t for t in moments if t >= t0 + 0.6 * dur]
    if late and late[0] - t0 >= 8.0 and last.end - late[-1] <= 4.0:
        parts.append(WhyPart(key="punchline", label="Set-up and punchline, with the reaction", points=PUNCHLINE_BONUS,
                             detail=f"the reaction at {_clock(late[0] - t0)}", spans=[(max(t0, late[0] - 3.0), late[0])]))
    after = [t for t in (nxt.jump_times if nxt else ()) if last.end < t <= last.end + 2.5]
    if after:
        parts.append(WhyPart(key="laugh_after", label="The reaction comes just after the clip ends",
                             points=-LAUGH_AFTER, kind="weak", spans=[(last.start, last.end)]))
    score = sum(part.points for part in parts)
    return score, comps, parts


def select_free(transcript: Transcript, sig: Signals, lo: float, hi: float, start: float, end: float) -> list[Candidate]:
    infos, keep = _analyse(transcript, sig, start, end)
    if not infos:
        return []
    ctx = _context(infos, sig, lo, hi)
    candidates: list[Candidate] = []
    for i in range(len(infos)):
        for j in range(i, len(infos)):
            dur = infos[j].end - infos[i].start
            if dur > hi or infos[j].sponsor:  # sponsor reads are never part of a clip
                break
            if dur < lo:
                continue
            raw, comps, parts = _window(infos, i, j, ctx)
            score = max(0.0, min(100.0, raw))
            win = infos[i: j + 1]
            candidates.append(Candidate(
                start=infos[i].start, end=infos[j].end, first_sentence=keep[i], last_sentence=keep[j],
                scores={k: round(v, 3) for k, v in comps.items()}, score=round(score, 1), source="free",
                title=make_title([s.text for s in win]), reason=make_reason(comps, infos[i], parts),
                category=guess_category(" ".join(s.text for s in win), comps),
                why=Why(total=round(score, 1), source="free", parts=parts, capped=abs(raw - score) > 0.05),
            ))
    return candidates


def explain(transcript: Transcript, sig: Signals, start: float, end: float, lo: float = 20.0, hi: float = 60.0) -> Optional[Why]:
    """The measured parts of any stretch of whole sentences (an AI pick, a clip from before this explanation
    existed): what select_free would say about it."""
    near = [k for k, s in enumerate(transcript.sentences) if s.end > start + 0.05 and s.start < end - 0.05]
    if not near:
        return None
    a, b = transcript.sentences[near[0]], transcript.sentences[near[-1]]
    # Its neighbours too, for "starts in the middle of an answer" and "ends before the answer".
    lo_t = transcript.sentences[near[0] - 1].start if near[0] > 0 else a.start
    hi_t = transcript.sentences[near[-1] + 1].end if near[-1] + 1 < len(transcript.sentences) else b.end
    infos, keep = _analyse(transcript, sig, lo_t, hi_t)
    if not infos:
        return None
    i = keep.index(near[0]) if near[0] in keep else 0
    j = keep.index(near[-1]) if near[-1] in keep else len(infos) - 1
    ctx = _context(_analyse(transcript, sig, 0.0, transcript.duration or hi_t)[0] or infos, sig, lo, hi)
    raw, _, parts = _window(infos, i, j, ctx)
    score = max(0.0, min(100.0, raw))
    return Why(total=round(score, 1), source="free", parts=parts, capped=abs(raw - score) > 0.05)


def make_title(texts: list[str], max_words: int = 9, max_chars: int = 60) -> str:
    """A title taken from the clip's own words: its strongest sentence, shortened."""
    best = max(texts[:3], key=lambda t: hook_score(t) + (0.2 if t is texts[0] else 0)) if texts else ""
    words = best.split()
    while words and words[0].lower().strip(",.") in CONNECTORS | {"well", "okay", "ok", "yeah", "right", "now"}:
        words = words[1:]
    short = words[:max_words]
    if len(short) < len(words):  # don't end a shortened title on "and", "the", "to"...
        while len(short) > 3 and short[-1].lower().strip(",.") in CONNECTORS | DANGLING:
            short = short[:-1]
    title = " ".join(short)
    if len(title) > max_chars:
        title = title[:max_chars].rsplit(" ", 1)[0]
    title = title.strip(" ,;:-")
    if len(short) < len(words) or len(title) < len(" ".join(words)):
        title = title.rstrip(".!?") + "…"
    return title[:1].upper() + title[1:] if title else "A good moment"


REASONS = {
    "opening": "opens with a strong hook",
    "energy": "lively, energetic delivery",
    "reaction": "a burst of sound, like laughter or applause",
    "heatmap": "one of the most replayed parts of the video",
    "completeness": "a complete thought from start to finish",
}


def make_reason(comps: dict[str, float], first: _S, why: Optional[list[WhyPart]] = None) -> str:
    """One short sentence: the clip's two strongest good points (the "Why this clip" panel has the rest)."""
    good = sorted((p for p in why or [] if p.kind == "good" and p.points > 0), key=lambda p: -p.points)
    if good:
        named = [p.label[0].lower() + p.label[1:] for p in good[:2]]
        text = " and ".join(named)
        return text[0].upper() + text[1:] + "."
    weights = config.FREE_WEIGHTS
    ranked = sorted(comps, key=lambda k: comps[k] * weights.get(k, 0), reverse=True)
    parts = []
    for k in ranked[:2]:
        if comps[k] < 0.45:
            continue
        parts.append("starts with a question" if k == "opening" and first.question else REASONS[k])
    if not parts:
        parts = [REASONS["completeness"]]
    text = " and ".join(parts)
    return text[0].upper() + text[1:] + "."


def guess_category(text: str, comps: dict[str, float]) -> str:
    if FUNNY.search(text):
        return "funny"
    if REACTION_WORDS.search(text):
        return "surprising"
    if HOWTO.search(text):
        return "how-to"
    if STORY.search(text):
        return "story"
    if DEBATE.search(text):
        return "debate"
    if INSIGHT.search(text):
        return "insightful"
    return "highlight"


# --- videos without speech ----------------------------------------------------------------------

def select_visual(sig: Signals, duration: float, lo: float, hi: float, start: float, end: float) -> list[Candidate]:
    """For music or silent videos: the stretches with the most movement and sound."""
    length = min((lo + hi) / 2, max(3.0, end - start))
    if end - start < 3:
        return []
    motion = np.asarray(sig.motion or [0.0], dtype=np.float64)
    loud = np.asarray(sig.loudness or [-90.0], dtype=np.float64)
    loud_norm = np.clip((loud + 60) / 60, 0, 1)
    raw = []
    t = start
    while t + length <= end + 0.01:
        a, b = int(t / sig.step), int((t + length) / sig.step)
        m = float(motion[a:b].mean()) if b > a and a < motion.size else 0.0
        lv = float(loud_norm[a:b].mean()) if b > a and a < loud_norm.size else 0.0
        cuts = sum(1 for c in sig.scene_cuts if t <= c <= t + length)
        parts = {"movement": 0.45 * m, "sound": 0.35 * lv, "scene changes": 0.2 * min(1.0, cuts / 4)}
        raw.append((t, sum(parts.values()), parts))
        t += 2.0
    vals = np.array([r[1] for r in raw]) if raw else np.zeros(1)
    lo_v, hi_v = float(vals.min()), float(vals.max())
    if hi_v < 0.02:
        return []  # nothing moves, nothing sounds, no scene changes: there's no moment to pick
    out = []
    for t0, v, parts in raw:
        rel = (v - lo_v) / (hi_v - lo_v) if hi_v > lo_v else 0.5
        s0 = _snap_to_cut(t0, sig.scene_cuts, start)
        e0 = min(end, s0 + length)
        m, s = divmod(int(s0), 60)
        why = Why(total=round(40 + 50 * rel, 1), source="visual", parts=[
            WhyPart(key="visual_base", label="No talking to judge, so it's picked by what you see and hear",
                    points=40.0, max_points=40.0, kind="info"),
            WhyPart(key="visual", label=_visual_reason(parts).rstrip("."), detail="compared with the rest of the video",
                    points=round(50 * rel, 1), max_points=50.0, kind="good" if rel >= 0.5 else "info"),
        ])
        out.append(Candidate(start=round(s0, 2), end=round(e0, 2), score=round(40 + 50 * rel, 1), source="visual",
                             title=f"Moment at {m}:{s:02d}", reason=_visual_reason(parts),
                             category="highlight", scores={"visual": round(rel, 3)}, why=why))
    return out


def _visual_reason(parts: dict[str, float]) -> str:
    """Name only what is really there: movement, sound and/or scene changes."""
    total = sum(parts.values())
    names = [name for name, value in parts.items() if value > 0.01 and value >= 0.25 * total]
    if not names:
        return "A bit more happens here than in the rest of the video."
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Lots of {listed} here."


def _snap_to_cut(t: float, cuts: list[float], start: float) -> float:
    near = [c for c in cuts if t <= c <= t + 2.0]
    return max(start, near[0]) if near else t
