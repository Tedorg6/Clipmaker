"""Clip edges: always on sentence boundaries with a little breathing room, never cutting a word,
and picking the best set of moments that don't overlap much.
"""

from __future__ import annotations

from typing import Optional, Union

from backend import config
from backend.models import Candidate, Transcript


def length_bounds(options) -> tuple[float, float]:
    """Shortest and longest clip, in seconds, for the chosen length (the wheel, or an older project's choice)."""
    cl = options.clip_length
    if cl is None:
        return config.LENGTHS.get(options.length, config.LENGTHS["auto"])
    if cl.mode == "auto":
        return config.LENGTHS["auto"]
    if cl.mode == "target":
        lo_f, hi_f = config.TARGET_SPREAD
        return cl.seconds * lo_f, cl.seconds * hi_f
    lo, hi = float(cl.min), float(cl.max)
    if hi - lo < 0.2 * lo:  # (nearly) equal ends: leave a little room so clips can end on whole sentences
        mid = (lo + hi) / 2
        lo, hi = mid * 0.9, mid * 1.1
    return lo, hi


def target_count(count: Union[str, int], seconds: float, lo: float, hi: float) -> int:
    """How many clips to make. "auto" is about one per four minutes, between 3 and 12."""
    if count != "auto":
        return max(1, int(count))
    fit = max(1, int(seconds // (lo * 1.6)))
    return max(1, min(fit, max(3, min(12, round(seconds / 240)))))


def snap(c: Candidate, transcript: Transcript, lo: float, hi: float, start: float, end: float) -> Optional[Candidate]:
    """Put the clip's edges on whole sentences, inside the chosen part of the video. None if it can't fit."""
    sentences = transcript.sentences
    if c.first_sentence < 0 or c.last_sentence < 0 or not sentences:
        return c
    first = max(0, min(c.first_sentence, len(sentences) - 1))
    last = max(first, min(c.last_sentence, len(sentences) - 1))
    while first < last and sentences[first].start < start - 0.01:
        first += 1
    while last > first and sentences[last].end > end + 0.01:
        last -= 1
    if sentences[first].start < start - 0.01 or sentences[last].end > end + 0.01:
        return None
    # Too long: drop sentences from the end. Too short: add following sentences if they fit.
    while last > first and sentences[last].end - sentences[first].start > hi + 2.0:
        last -= 1
    while (sentences[last].end - sentences[first].start < lo - 1.0 and last + 1 < len(sentences)
           and sentences[last + 1].end <= end + 0.01 and sentences[last + 1].end - sentences[first].start <= hi
           and sentences[last + 1].start - sentences[last].end < 2.0):
        last += 1

    words = transcript.words
    s_first, s_last = sentences[first], sentences[last]
    new_start = max(start, s_first.start - config.PAD_BEFORE)
    if s_first.first_word > 0:
        new_start = max(new_start, words[s_first.first_word - 1].end + 0.02)
    new_start = min(new_start, s_first.start)
    new_end = min(end, s_last.end + config.PAD_AFTER)
    if s_last.last_word + 1 < len(words):
        new_end = min(new_end, words[s_last.last_word + 1].start - 0.02)
    new_end = max(new_end, s_last.end)
    if new_end - new_start < 3.0:
        return None
    moved = (first, last) != (c.first_sentence, c.last_sentence)
    return c.model_copy(update={
        "start": round(new_start, 3), "end": round(new_end, 3), "first_sentence": first, "last_sentence": last,
        **({"why": None} if moved else {}),  # it explained other sentences; it is worked out again when saved
    })


def overlap_fraction(a: Candidate, b: Candidate) -> float:
    shared = min(a.end, b.end) - max(a.start, b.start)
    if shared <= 0:
        return 0.0
    return shared / max(0.1, min(a.end - a.start, b.end - b.start))


def choose(candidates: list[Candidate], target: int, existing: list[Candidate] | None = None,
           min_score: float = config.MIN_GOOD_SCORE) -> list[Candidate]:
    """The best `target` moments that overlap each other (and clips already made) by at most 30%."""
    existing = list(existing or [])
    chosen: list[Candidate] = []
    for c in sorted(candidates, key=lambda c: (-c.score, c.start)):
        if len(chosen) >= target:
            break
        if c.score < min_score:
            break
        if any(overlap_fraction(c, other) > config.OVERLAP_LIMIT for other in chosen + existing):
            continue
        chosen.append(c)
    return chosen
