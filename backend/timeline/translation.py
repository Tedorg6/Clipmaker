"""A second caption language (brief section 5.5). Each translated line belongs to a run of transcript words (a
caption group when it was translated), so it keeps to the speech when the clip is trimmed or cut: a line shows
while its words are heard. On screen it is an ordinary text layer, made here for the export and, through
/api/clips/{id}/timeline-translation, for the editor's preview, so both draw the same thing."""

from __future__ import annotations

from typing import Optional

from backend import config
from backend.models import Transcript
from backend.timeline.document import (
    CaptionTranslation, OverlayTrack, Stroke, TextBox, TextItem, TextStyle, TimelineDoc, Transform,
)

TRACK_ID = "translation-track"
MIN_SHOW = 0.8  # seconds a line stays up at least
JOIN_GAP = 0.6  # a line stays up until the next one when the pause between them is shorter than this
SPLIT_GAP = 1.5  # the same words heard twice (a repeated piece) show the line twice
POSITIONS = {"top": config.SAFE_TOP + 0.13, "bottom": 1 - config.SAFE_BOTTOM - 0.04}


def default_position(doc: TimelineDoc) -> str:
    """Away from the main captions: at the top unless they are high up (or off, when the translation is the only
    caption)."""
    track = doc.captions()
    if track is None or track.hidden or track.style.preset == "none":
        return "bottom"
    if track.style.y is not None:
        return "bottom" if track.style.y < 0.5 else "top"
    return "bottom" if track.style.position == "high" else "top"


def of(doc: TimelineDoc) -> Optional[CaptionTranslation]:
    track = doc.captions()
    return track.translation if track is not None else None


def timed_lines(doc: TimelineDoc, transcript: Transcript) -> list[tuple[float, float, str]]:
    """(start, end, text) on timeline time for every translated line whose words are still heard."""
    from backend.timeline import compiler

    tr = of(doc)
    if tr is None or not tr.lines:
        return []
    words, origin = compiler.timeline_words(doc, transcript, "src")
    heard: dict[int, list[tuple[float, float]]] = {}
    for n, i in origin.items():
        w = words.words[n]
        heard.setdefault(i, []).append((w.start, w.end))
    runs: list[list[float | str]] = []
    for line in tr.lines:
        text = " ".join(line.text.split())
        if not text:
            continue
        spans = sorted(t for i in range(line.first, line.last + 1) for t in heard.get(i, []))
        cur: Optional[list] = None
        for s, e in spans:
            if cur is not None and s - cur[1] <= SPLIT_GAP:
                cur[1] = max(cur[1], e)
                continue
            if cur is not None:
                runs.append(cur + [text])
            cur = [s, e]
        if cur is not None:
            runs.append(cur + [text])
    runs.sort(key=lambda r: r[0])
    out: list[tuple[float, float, str]] = []
    for k, (s, e, text) in enumerate(runs):
        nxt = runs[k + 1][0] if k + 1 < len(runs) else doc.duration
        e = max(e, s + MIN_SHOW)
        if nxt - e < JOIN_GAP:
            e = nxt
        e = min(e, nxt, doc.duration)
        if e - s > 0.05:
            out.append((round(s, 3), round(e, 3), text))
    return out


def style_for(doc: TimelineDoc) -> TextStyle:
    """Plain, readable and smaller than the main captions: white on a dark box, in Inter (a Noto font for other
    scripts, as every text layer)."""
    k = min(doc.canvas.width, doc.canvas.height) / 1080
    return TextStyle(font="inter", size=round(56 * k, 1), fill="#FFFFFF", stroke=Stroke(color="#000000", width=0),
                     box=TextBox(color="#000000", opacity=0.6, padding=round(16 * k, 1), radius=round(12 * k, 1)),
                     line_height=1.15, width=0.82)


def items(doc: TimelineDoc, transcript: Transcript) -> list[TextItem]:
    tr = of(doc)
    if tr is None or not tr.on_screen:
        return []
    y = POSITIONS.get(tr.position, POSITIONS["top"])
    style = style_for(doc)
    return [TextItem(id=f"tr{n}", start=s, duration=round(e - s, 3), text=text[:500], style=style,
                     transform=Transform(x=0.5, y=y))
            for n, (s, e, text) in enumerate(timed_lines(doc, transcript), 1)]


def track(doc: TimelineDoc, transcript: Transcript) -> Optional[OverlayTrack]:
    got = items(doc, transcript)
    if not got:
        return None
    tr = of(doc)
    return OverlayTrack(id=TRACK_ID, name=f"Captions ({tr.lang})", locked=True, items=got)


def apply(doc: TimelineDoc, transcript: Optional[Transcript]) -> TimelineDoc:
    """The document with the second language drawn on top, for the export (the saved edit doesn't change)."""
    if transcript is None:
        return doc
    t = track(doc, transcript)
    if t is None:
        return doc
    out = doc.model_copy(deep=True)
    out.tracks.append(t)
    return out


def srt(doc: TimelineDoc, transcript: Transcript) -> str:
    """The second language as subtitles, on the clip's own time."""
    from backend.pipeline.captions import _balanced_break, _srt_time

    cues = []
    for n, (s, e, text) in enumerate(timed_lines(doc, transcript), 1):
        if len(text) > 42 and " " in text:
            cut = _balanced_break(text)
            text = text[:cut].rstrip() + "\n" + text[cut:].lstrip()
        cues.append(f"{n}\n{_srt_time(s)} --> {_srt_time(e)}\n{text}\n")
    return "\n".join(cues)
