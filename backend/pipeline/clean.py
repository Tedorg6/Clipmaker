"""Clean language (brief section 6.5): swear words found from an editable word list, then left alone, muted or
bleeped in the sound, and starred out in the captions ("f***").

What happens is a setting for downloads and for each platform, and a clip can choose for itself in the editor
(the document's `clean`). Only the video's own speech is muted or bleeped, never the music. Nothing is cut: the
words stay where they were said, so nobody seems to say something else.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from backend.timeline.document import CleanChoice, TimelineDoc

PLATFORMS = ("youtube", "instagram", "facebook", "tiktok")
PAD = 0.04  # seconds of sound muted on each side of a word, so no edge of it slips through
BLEEP_HZ = 1000
BLEEP_LEVEL = 0.22  # about -13 dBFS before the loudness pass
MAX_WORDS = 400

# A starting list: common English swear words. "*" at the end matches any ending ("fuck*": fucking, fucked).
# Everyone can change it in Settings.
DEFAULT_WORDS = [
    "fuck*", "motherfuck*", "shit*", "bullshit*", "bitch*", "bastard*", "asshole*", "arsehole*", "dick", "dickhead*",
    "cock", "cocks", "cunt*", "piss", "pissed", "prick*", "twat*", "wanker*", "bollocks", "damn*", "goddamn*",
    "crap", "crappy", "slut*", "whore*", "douche*", "jackass*",
]


class Platforms(BaseModel):
    youtube: CleanChoice = Field(default_factory=CleanChoice)
    instagram: CleanChoice = Field(default_factory=CleanChoice)
    facebook: CleanChoice = Field(default_factory=CleanChoice)
    tiktok: CleanChoice = Field(default_factory=CleanChoice)


class CleanSettings(BaseModel):
    words: list[str] = Field(default_factory=lambda: list(DEFAULT_WORDS), max_length=MAX_WORDS)
    downloads: CleanChoice = Field(default_factory=CleanChoice)  # clips you download or export yourself
    platforms: Platforms = Field(default_factory=Platforms)


def tidy_words(words: list[str]) -> list[str]:
    """Lower case, trimmed, no duplicates, letters, digits, apostrophes and a trailing "*" only."""
    out: list[str] = []
    for w in words:
        w = w.strip().lower()
        star = w.endswith("*")
        w = re.sub(r"[^\w']", "", w)[:40]
        if w and (w + ("*" if star else "")) not in out:
            out.append(w + ("*" if star else ""))
    return out[:MAX_WORDS]


def settings() -> CleanSettings:
    from backend import db

    try:
        return CleanSettings.model_validate(db.get_setting("clean_language") or {})
    except ValueError:
        return CleanSettings()


def save(s: CleanSettings) -> CleanSettings:
    from backend import db

    s = s.model_copy(update={"words": tidy_words(s.words)})
    db.set_setting("clean_language", s.model_dump())
    return s


def choice_for(doc: TimelineDoc, platform: Optional[str] = None, s: Optional[CleanSettings] = None) -> CleanChoice:
    """What to do in this clip: its own choice in the editor, else the setting for the platform (None: a download)."""
    if doc.clean is not None:
        return doc.clean
    s = s or settings()
    if platform in PLATFORMS:
        return getattr(s.platforms, platform)
    return s.downloads


def _bare(text: str) -> str:
    return re.sub(r"[^\w']", "", text.lower()).strip("'")


def matcher(words: list[str]):
    exact = {w for w in words if not w.endswith("*")}
    prefixes = tuple(w[:-1] for w in words if w.endswith("*") and len(w) > 1)

    def is_swear(text: str) -> bool:
        b = _bare(text)
        if not b:
            return False
        return b in exact or b.replace("'", "") in exact or (bool(prefixes) and b.startswith(prefixes))
    return is_swear


def star(text: str) -> str:
    """"fucking!" -> "f******!": the first letter stays, the other letters become stars, punctuation stays."""
    seen = False

    def one(m: re.Match) -> str:
        nonlocal seen
        if not seen:
            seen = True
            return m.group(0)
        return "*"
    return re.sub(r"\w", one, text)


def found(doc: TimelineDoc, transcript, words: Optional[list[str]] = None, asset: str = "src") -> list[tuple[int, float, float, str]]:
    """The swear words heard in the edit: (word number, start, end on the timeline, text as said)."""
    from backend.timeline import compiler

    if transcript is None or not transcript.words:
        return []
    is_swear = matcher(words if words is not None else settings().words)
    track = doc.captions()
    edits = track.word_edits if track else {}
    out = []
    for _it, i, w, s, e in compiler.word_spans(doc, transcript, asset):
        said = edits.get(str(i), w.text) or w.text
        if is_swear(w.text) or is_swear(said):
            out.append((i, round(s, 3), round(e, 3), w.text.strip()))
    return sorted(out, key=lambda x: x[1])


def spans(hits: list[tuple[int, float, float, str]], duration: float) -> list[tuple[float, float]]:
    """Where the sound goes quiet (or bleeps), a little wider than each word, joined where they touch."""
    out: list[list[float]] = []
    for _i, s, e, _t in hits:
        a, b = max(0.0, s - PAD), min(duration, e + PAD)
        if b <= a:
            continue
        if out and a <= out[-1][1] + 0.02:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def starred(doc: TimelineDoc, transcript, hits: list[tuple[int, float, float, str]]) -> TimelineDoc:
    """A copy of the document with the swear words starred in the captions (as caption corrections, so burned-in
    captions, the preview and the .srt file all show the stars)."""
    track = doc.captions()
    if track is None or not hits:
        return doc
    out = doc.model_copy(deep=True)
    t = out.captions()
    edits = dict(t.word_edits)
    for i, _s, _e, _text in hits:
        shown = edits.get(str(i), transcript.words[i].text.strip()) or transcript.words[i].text.strip()
        edits[str(i)] = star(shown)
    t.word_edits = edits
    return out


def filters(cut: list[tuple[float, float]], mode: Literal["leave", "mute", "bleep"], duration: float, label: str,
            chains: list[str]) -> str:
    """ffmpeg filters on the speech (`label`, e.g. "[a]") that mute or bleep `cut`. Returns the new label."""
    if mode == "leave" or not cut:
        return label
    when = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in cut)
    chains.append(f"{label}volume=0:enable='{when}'[aswear]")
    if mode == "mute":
        return "[aswear]"
    chains.append(f"aevalsrc=exprs='{BLEEP_LEVEL}*sin(2*PI*{BLEEP_HZ}*t)*({when})':c=stereo:s=48000:d={duration:.6f},"
                  "aformat=sample_fmts=fltp:channel_layouts=stereo[ableep]")
    chains.append("[aswear][ableep]amix=inputs=2:duration=first:normalize=0[aclean_words]")
    return "[aclean_words]"
