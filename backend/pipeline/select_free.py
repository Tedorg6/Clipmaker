"""Stage 5, free mode: find good moments without AI, from the words and the sound.

Every candidate is a run of whole sentences between `lo` and `hi` seconds long. It is scored on five
things (strong opening, energy, reactions, most-replayed parts, a complete thought) minus penalties
(starting mid-thought, long silences, intros/outros). Sponsor reads are never included. Scores are 0..100.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np

from backend import config
from backend.models import Candidate, Signals, Transcript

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
        infos.append(_S(
            start=s.start, end=s.end, text=s.text, words=len(wlist),
            loud=_mean_over(sig.loudness, sig.step, s.start, s.end, -30.0),
            rate=len(wlist) / max(s.end - s.start, 0.3),
            jumps=sum(1 for t in sig.jumps if s.start <= t <= s.end + 1.5),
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
        ))
    return infos, keep


def _z(value: float, mean: float, std: float) -> float:
    return (value - mean) / std if std > 1e-6 else 0.0


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def select_free(transcript: Transcript, sig: Signals, lo: float, hi: float, start: float, end: float) -> list[Candidate]:
    infos, keep = _analyse(transcript, sig, start, end)
    if not infos:
        return []
    loud = np.array([s.loud for s in infos])
    rate = np.array([s.rate for s in infos])
    loud_mean, loud_std = float(np.median(loud)), float(loud.std()) or 1.0
    rate_mean, rate_std = float(np.median(rate)), float(rate.std()) or 1.0
    has_heat = bool(sig.heatmap)
    weights = dict(config.FREE_WEIGHTS)
    if not has_heat:
        weights.pop("heatmap")
    total_weight = sum(weights.values())
    pen = config.FREE_PENALTIES
    ideal = lo + 0.55 * (hi - lo)
    chapter_edges = [c.start for c in sig.chapters if c.start > 0]

    candidates: list[Candidate] = []
    for i in range(len(infos)):
        for j in range(i, len(infos)):
            dur = infos[j].end - infos[i].start
            if dur > hi or infos[j].sponsor:  # sponsor reads are never part of a clip
                break
            if dur < lo:
                continue
            win = infos[i: j + 1]
            first, last = infos[i], infos[j]
            energy_raw = np.mean([_z(s.loud, loud_mean, loud_std) + 0.5 * _z(s.rate, rate_mean, rate_std) for s in win])
            comps = {
                "opening": 0.75 * first.hook + 0.25 * _sigmoid(_z(first.loud, loud_mean, loud_std)),
                "energy": _sigmoid(1.2 * float(energy_raw)),
                "reaction": min(1.0, (sum(s.jumps for s in win) + sum(0.5 for s in win if s.reaction_words)
                                      + 0.5 * sum(s.jumps for s in win[len(win) * 2 // 3:])) / 2.0),
                "completeness": (0.40 * last.complete + 0.25 * (last.pause_after >= 0.4)
                                 + 0.20 * (not first.connector and not first.referring and not first.mid_sentence)
                                 + 0.15 * max(0.0, 1 - abs(dur - ideal) / max(hi - lo, 1.0))),
            }
            if has_heat:
                comps["heatmap"] = float(np.mean([s.heat for s in win]))
            score = 100 * sum(weights[k] * v for k, v in comps.items()) / total_weight
            penalties = 0.0
            if first.connector or first.mid_sentence:
                penalties += pen["connector_start"]
            if any(s.gap_inside > 2.5 for s in win) or any(s.pause_after > 2.5 for s in win[:-1]):
                penalties += pen["long_silence"]
            if any(s.intro_outro for s in win):
                penalties += pen["intro_outro"]
            if any(first.start < e < last.end - 1 for e in chapter_edges):
                penalties += 5  # runs across two chapters
            score = max(0.0, min(100.0, score - penalties))
            candidates.append(Candidate(
                start=first.start, end=last.end, first_sentence=keep[i], last_sentence=keep[j],
                scores={k: round(v, 3) for k, v in comps.items()}, score=round(score, 1), source="free",
                title=make_title([s.text for s in win]), reason=make_reason(comps, first),
                category=guess_category(" ".join(s.text for s in win), comps),
            ))
    return candidates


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


def make_reason(comps: dict[str, float], first: _S) -> str:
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
        out.append(Candidate(start=round(s0, 2), end=round(e0, 2), score=round(40 + 50 * rel, 1), source="visual",
                             title=f"Moment at {m}:{s:02d}", reason=_visual_reason(parts),
                             category="highlight", scores={"visual": round(rel, 3)}))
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
