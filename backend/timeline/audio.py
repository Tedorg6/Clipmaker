"""Sound on the timeline: when people talk, how much quieter the music gets then, and cleaning up the voice.

Ducking ("make music quieter when people talk") follows the transcript, not the sound itself, so the preview
and the export do exactly the same thing: speech is the words heard on the timeline, joined across short
pauses; the music starts getting quieter ATTACK seconds before each stretch of speech and comes back over
RELEASE seconds after it. The quietness is the item's duck amount in dB, eased in a straight line in dB.

The editor's preview has a copy of the envelope (frontend/src/studio/audio.ts). tests/test_audio.py writes
shared cases to tests/golden/audio_cases.json and audio.test.ts checks the copy gives the same answers.
"""

from __future__ import annotations

from typing import Optional

from backend.timeline.document import AudioTrack, TimelineDoc

ATTACK = 0.25  # seconds the music takes to get quieter, ending as the first word starts
RELEASE = 0.5  # seconds it takes to come back after the last word
MERGE_GAP = 0.6  # pauses shorter than this stay quiet

Segment = tuple[float, float]


def merge(spans: list[Segment]) -> list[Segment]:
    """Stretches of speech, sorted, with pauses shorter than MERGE_GAP closed."""
    out: list[list[float]] = []
    for a, b in sorted((float(a), float(b)) for a, b in spans if b > a):
        if out and a - out[-1][1] < MERGE_GAP:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def speech_segments(doc: TimelineDoc, transcript, asset: str = "src") -> list[Segment]:
    """When people talk on the timeline: the words of the main track, and of pieces whose sound was detached."""
    from backend.timeline.compiler import word_spans

    spans: list[Segment] = []
    if not doc.main().muted:
        spans += [(s, e) for item, _i, _w, s, e in word_spans(doc, transcript, asset) if not item.muted]
    for t in doc.tracks:
        if not isinstance(t, AudioTrack) or t.muted or t.hidden:
            continue
        for it in t.items:
            if it.asset_id != asset or it.muted:
                continue
            for w in transcript.words:
                mid = (w.start + w.end) / 2
                if it.source_in <= mid <= it.source_out:
                    s = it.start + (max(w.start, it.source_in) - it.source_in) / it.speed
                    e = it.start + (min(w.end, it.source_out) - it.source_in) / it.speed
                    if not it.loop or e <= it.start + it.duration:
                        spans.append((s, e))
    return merge(spans)


def _clip01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def duck_weight(t: float, segments: list[Segment]) -> float:
    """0 (music at its own level) to 1 (fully ducked) at timeline time t."""
    w = 0.0
    for a, b in segments:
        w = max(w, min(_clip01((t - (a - ATTACK)) / ATTACK), _clip01(((b + RELEASE) - t) / RELEASE)))
        if w >= 1.0:
            break
    return w


def duck_gain(t: float, segments: list[Segment], amount_db: float) -> float:
    """The music's gain (a multiplier) at time t."""
    return 10 ** (amount_db * duck_weight(t, segments) / 20)


def duck_filter(segments: list[Segment], amount_db: float, lo: float, hi: float) -> Optional[str]:
    """The ffmpeg step that ducks a sound playing from `lo` to `hi` on the timeline (its t is timeline time).
    None when no speech touches it. Frames are made short first, so the level moves in small steps."""
    near = [(a, b) for a, b in segments if a - ATTACK < hi and b + RELEASE > lo]
    if not near or amount_db >= 0:
        return None
    def since(a: float) -> str:
        return f"t-{a:.4f}" if a >= 0 else f"t+{-a:.4f}"

    terms = [f"min(clip(({since(a - ATTACK)})/{ATTACK},0,1),clip(({b + RELEASE:.4f}-t)/{RELEASE},0,1))" for a, b in near]
    # ffmpeg's max() takes two values: pair them up level by level, so a long talk doesn't nest deeply.
    while len(terms) > 1:
        terms = [f"max({terms[i]},{terms[i + 1]})" if i + 1 < len(terms) else terms[i] for i in range(0, len(terms), 2)]
    return f"asetnsamples=n=256:p=0,volume='pow(10,{amount_db:.3f}*({terms[0]})/20)':eval=frame"


# --- clean up voice --------------------------------------------------------------------------------------

NOISE_FLOOR = -50.0  # dB, when the video's levels aren't known


def noise_floor(levels_db: list[float]) -> float:
    """How loud the steady background is, from a video's loudness every 0.05 s (probe.audio_levels): its
    quietest tenth, leaving out digital silence. Between -80 and -20 dB, as ffmpeg's afftdn takes it."""
    heard = sorted(v for v in levels_db if v > -89.0)
    if len(heard) < 20:
        return NOISE_FLOOR
    return round(min(-20.0, max(-80.0, heard[len(heard) // 10])), 1)


def clean_steps(clean: float, floor: float = NOISE_FLOOR) -> list[str]:
    """Clean up voice at a strength from 0 to 1: take away low rumble, reduce the steady background noise (told
    how loud it is: `floor`, from noise_floor), and even out the level (loud and quiet words closer together).
    The whole mix is then brought to the target loudness by the export's loudnorm, as always."""
    if clean <= 0:
        return []
    c = min(1.0, clean)
    return [
        "highpass=f=80:poles=2",
        f"afftdn=nr={6 + 18 * c:.1f}:nf={floor:.1f}",
        f"acompressor=threshold=0.1:ratio={1.5 + 2.5 * c:.2f}:attack=5:release=150:knee=3",
    ]


def clean_preview(clean: float) -> dict:
    """What the preview does live (Web Audio has no noise reduction; the export's is heard with "Hear a sample")."""
    c = min(1.0, max(0.0, clean))
    return {"highpass": 80.0, "threshold_db": -20.0, "ratio": round(1.5 + 2.5 * c, 2), "attack": 0.005, "release": 0.15, "knee": 3.0}
