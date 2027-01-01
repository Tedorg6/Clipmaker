"""Hook titles: big words at the top of a clip's first seconds. The words always come from the clip itself (or
from the AI, told to stay true to it), so a hook never promises something the clip doesn't deliver."""

from __future__ import annotations

from typing import Optional, Sequence

from backend.models import Candidate, Transcript
from backend.timeline.document import Animation, Animations, OverlayTrack, Stroke, TextItem, TextStyle, TimelineDoc, Transform

LAYERS_TRACK = "t-layers"  # the editor's own layers track (frontend/src/studio/overlay-ops.ts)
SECONDS = 3.0


def hook_item(doc: TimelineDoc, text: str) -> TextItem:
    """The editor's Hook preset with these words (frontend/src/studio/overlay-ops.ts, TEXT_PRESETS "hook")."""
    taken = {it.id for t in doc.tracks for it in getattr(t, "items", [])}
    n = 1
    while f"hook{n}" in taken:
        n += 1
    return TextItem(id=f"hook{n}", start=0.0, duration=round(min(SECONDS, doc.duration), 3), text=text[:120],
                    style=TextStyle(font="anton", size=110, stroke=Stroke(color="#000000", width=7), uppercase=True, width=0.9),
                    transform=Transform(x=0.5, y=0.17),
                    animation=Animations(**{"in": Animation(id="pop", duration=0.4), "out": Animation(id="fade-out", duration=0.4)}))


def with_hook(doc: TimelineDoc, text: str) -> TimelineDoc:
    """The document with a hook title added to its layers (the layers track is made if there isn't one)."""
    out = doc.model_copy(deep=True)
    track = next((t for t in out.tracks if t.id == LAYERS_TRACK and isinstance(t, OverlayTrack)), None)
    if track is None:
        track = OverlayTrack(id=LAYERS_TRACK, name="Layers")
        out.tracks.append(track)
    track.items.append(hook_item(out, text))
    return TimelineDoc.model_validate(out.model_dump(by_alias=True))


def sentences_of(candidate: Candidate, transcript: Transcript) -> list[str]:
    """What the clip says, sentence by sentence."""
    inside = [s.text for s in transcript.sentences if s.end > candidate.start + 0.05 and s.start < candidate.end - 0.05]
    return inside


def hook_for(candidate: Candidate, transcript: Transcript) -> Optional[str]:
    """The hook for a new clip: the AI's own title when the AI picked the clip (already paid for, and asked to stay
    true to the words), else the first of the free ideas, made from the clip's strongest line."""
    from backend.pipeline import smart

    if candidate.source == "ai" and candidate.title.strip():
        return smart.clean_title(candidate.title)
    ideas = smart.titles_free(sentences_of(candidate, transcript))
    return ideas[0] if ideas else None


__all__: Sequence[str] = ["hook_item", "with_hook", "hook_for", "sentences_of"]
