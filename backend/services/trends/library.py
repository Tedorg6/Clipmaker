"""Moments in the user's own processed videos where a topic comes up (brief section 13.3, "Matches in your
library"): a search of the saved transcripts, on this computer. AI matching is not used."""

from __future__ import annotations

import re
import threading
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from backend import db

_lock = threading.Lock()
_cache: dict[int, tuple[float, str, list[tuple[float, float, str]], list[str], str]] = {}


@dataclass
class Match:
    project_id: int
    project_title: str
    start: float
    end: float
    quote: str
    clip_id: Optional[int]  # a clip that already covers this moment


def _projects() -> list[dict]:
    with db.db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, title, media_dir, updated_at FROM projects WHERE status='done' ORDER BY updated_at DESC")]


def _load(p: dict) -> Optional[tuple[list[tuple[float, float, str]], list[str], str]]:
    """The project's sentences (start, end, text), its words and its language, cached until it changes."""
    from backend.pipeline import runner
    from backend.services import storage

    got = _cache.get(p["id"])
    if got and got[0] == p["updated_at"]:
        return got[2], got[3], got[4]
    try:
        t = runner.load_transcript(storage.project_dir(p))
    except Exception:
        t = None
    if t is None or t.no_speech:
        return None
    sentences = [(s.start, s.end, s.text) for s in t.sentences]
    words = [w.text for w in t.words]
    with _lock:
        _cache[p["id"]] = (p["updated_at"], p["title"] or "", sentences, words, t.language or "")
    return sentences, words, t.language or ""


def _pattern(term: str) -> re.Pattern:
    parts = [re.escape(w) + r"(?:s|es)?" for w in term.lower().split()]
    return re.compile(r"\b" + r"[\s\-]+".join(parts) + r"\b", re.I)


def mentions(term: str) -> int:
    """How many of the user's videos mention the topic."""
    pat = _pattern(term)
    n = 0
    for p in _projects():
        got = _load(p)
        if got and any(pat.search(s[2]) for s in got[0]):
            n += 1
    return n


def matches(term: str, most: int = 3) -> list[Match]:
    """Up to `most` moments that mention the topic, one per video, newest videos first."""
    pat = _pattern(term)
    out: list[Match] = []
    for p in _projects():
        got = _load(p)
        if not got:
            continue
        for start, end, text in got[0]:
            if pat.search(text):
                out.append(Match(p["id"], p["title"] or "Untitled video", start, end, _quote(text), _covering(p["id"], start, end)))
                break
        if len(out) >= most:
            break
    return out


def _covering(project_id: int, start: float, end: float) -> Optional[int]:
    with db.db() as conn:
        row = conn.execute("SELECT id FROM clips WHERE project_id=? AND start<=? AND end>=? ORDER BY rank LIMIT 1",
                           (project_id, start + 1.0, end - 1.0)).fetchone()
    return int(row["id"]) if row else None


def _quote(text: str, limit: int = 160) -> str:
    t = " ".join(text.split())
    return t if len(t) <= limit else t[: limit - 1].rsplit(" ", 1)[0] + "…"


def suggestions(have: list[str], most: int = 10) -> list[str]:
    """Topics and key words from the user's own videos, for the niche profile: the topics each video is about
    (post_text.topics: broad topics, then words said at least twice), counted across videos; ones the profile
    already has are left out."""
    from backend.pipeline import post_text

    known = {h.lower() for h in have}
    counts: Counter[str] = Counter()
    for p in _projects():
        got = _load(p)
        if got:
            counts.update(set(post_text.topics(got[1], most=6)))
    return [t for t, _n in counts.most_common() if t.lower() not in known and not _verb_like(t)][:most]


def _verb_like(word: str) -> bool:
    """"hoped", "walked": past tenses say what happened, not what a video is about."""
    return " " not in word and len(word) > 4 and word.endswith("ed") and not word.endswith("eed")


def main_language() -> str:
    """The language most of the user's videos are in ("" when there are none)."""
    langs: Counter[str] = Counter()
    for p in _projects():
        got = _load(p)
        if got and got[2]:
            langs[got[2]] += 1
    return langs.most_common(1)[0][0] if langs else ""
