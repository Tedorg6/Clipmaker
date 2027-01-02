"""Teaser opening (brief section 6.2): the best two or three seconds of a clip's payoff, shown first as a taste
of what's coming, then the clip from the start. ClipMaker only suggests the moment; the person listens to it and
adds it in the editor.

A teaser is always a whole clause (from a sentence start or a comma to a sentence end or a comma) from the second
part of the clip, and the clip then plays it again in its place, so nobody seems to say something they did not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from backend.models import Signals, Transcript
from backend.pipeline import select_free

MIN_SECONDS = 1.5
MAX_SECONDS = 3.5
BEST_SECONDS = 2.5
FROM_SHARE = 0.4  # a teaser comes from after this share of the clip (the opening is already at the start)
CLAUSE_END = re.compile(r"[,;:.!?。！？…]['\"”’)]*$")
SENTENCE_END = select_free.SENTENCE_END


@dataclass
class Suggestion:
    words: list[int]  # word numbers in the transcript
    source_start: float
    source_end: float
    t: float  # where it is now, on the clip's timeline
    text: str
    reasons: list[str] = field(default_factory=list)
    score: float = 0.0


def suggest(transcript: Transcript, sig: Optional[Signals], heard: list[tuple[int, float, float]],
            duration: float) -> Optional[Suggestion]:
    """`heard`: the words heard in the clip as (word number, start, end on the clip's timeline), in order. The
    best clause to open with, or None if the clip has none that works."""
    if not heard or duration < 8:
        return None
    words = transcript.words
    sentence_of: dict[int, int] = {}
    for k, s in enumerate(transcript.sentences):
        for i in range(s.first_word, s.last_word + 1):
            sentence_of[i] = k
    jumps = sorted(sig.jumps) if sig else []
    loud = [] if sig is None else sig.loudness
    loud_all = np.array(loud) if loud else np.zeros(1)
    mid, spread = float(np.median(loud_all)), float(loud_all.std()) or 1.0
    # Runs of words heard one after another without a cut in between.
    runs: list[list[tuple[int, float, float]]] = []
    for h in heard:
        if runs and h[0] == runs[-1][-1][0] + 1 and h[1] - runs[-1][-1][2] < 0.8:
            runs[-1].append(h)
        else:
            runs.append([h])
    best: Optional[Suggestion] = None
    for run in runs:
        for a in range(len(run)):
            i0, t0, _ = run[a]
            if t0 < FROM_SHARE * duration:
                continue
            first = words[i0]
            opens = i0 == 0 or sentence_of.get(i0) != sentence_of.get(i0 - 1) or bool(CLAUSE_END.search(words[i0 - 1].text.strip()))
            if not opens:
                continue
            for b in range(a, len(run)):
                i1 = run[b][0]
                last = words[i1]
                length = last.end - first.start
                if length > MAX_SECONDS:
                    break
                if length < MIN_SECONDS or sentence_of.get(i1) != sentence_of.get(i0):
                    continue
                closes = bool(CLAUSE_END.search(last.text.strip())) or i1 + 1 >= len(words) \
                    or sentence_of.get(i1 + 1) != sentence_of.get(i1)
                if not closes:
                    continue
                s = _score(transcript, i0, i1, jumps, loud, sig.step if sig else 0.5, mid, spread)
                if best is None or s.score > best.score:
                    s.t = round(t0, 3)
                    best = s
    if best is None or best.score < 1.0:
        return None
    return best


def _score(transcript: Transcript, i0: int, i1: int, jumps: list[float], loud: list[float], step: float,
           mid: float, spread: float) -> Suggestion:
    words = transcript.words
    first, last = words[i0], words[i1]
    text = " ".join(w.text.strip() for w in words[i0: i1 + 1])
    score, reasons = 0.0, []
    if any(last.end - 0.5 <= j <= last.end + 2.0 for j in jumps):
        score += 3.0
        reasons.append("a big reaction right after it")
    hook = select_free.hook_score(text)
    if hook >= 0.4:
        score += 2.0 * hook
        reasons.append("a strong line")
    for pattern, why in ((select_free.FUNNY, "sounds funny"), (select_free.REACTION_WORDS, "sounds surprising"),
                         (select_free.INSIGHT, "the point of the clip")):
        if pattern.search(text):
            score += 0.6
            reasons.append(why)
    if SENTENCE_END.search(last.text.strip()):
        score += 1.0
        reasons.append("ends a sentence")
    if loud:
        a, b = int(first.start / step), max(int(first.start / step) + 1, int(np.ceil(last.end / step)))
        chunk = loud[a:b]
        if chunk:
            z = (float(np.mean(chunk)) - mid) / spread
            score += 0.6 * max(-1.0, min(2.0, z))
            if z > 0.8:
                reasons.append("said louder than the rest")
    score -= 0.5 * abs((last.end - first.start) - BEST_SECONDS)
    if re.sub(r"[^\w']", "", first.text.lower()) in select_free.FILLERS:
        score -= 1.0
    return Suggestion(words=list(range(i0, i1 + 1)), source_start=round(first.start, 3), source_end=round(last.end, 3),
                      t=0.0, text=text, reasons=reasons, score=round(score, 2))
