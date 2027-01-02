"""Stage 6: framing. Decide which part of the wide picture goes into the tall clip.

Modes: auto (follow faces, or show the whole picture when there are none), face, center, fit (whole
picture over a blurred copy), split (two people, one above the other) and manual (the editor's choice).

Finding faces (YuNet on the light preview copy) is kept apart from deciding the framing, so the
decisions can be tested with made-up face positions.
"""

from __future__ import annotations

import logging
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from backend.errors import Cancelled
from backend.models import CropKey, CropPlan, CropSegment, MediaInfo
from backend.services import ffmpeg, proc

log = logging.getLogger("clipmaker.framing")

SAMPLE_FPS = 5.0
DETECT_WIDTH = 640
MIN_FACE_SCORE = 0.6
MIN_FACE_HEIGHT = 0.06  # of the picture height; smaller faces are background people
DEAD_ZONE = 0.07  # of the crop width: small movements don't move the frame
EASE = 0.35  # share of the remaining distance covered per sample while moving
CUT_DISTANCE = 0.45  # of the crop width: a bigger change of subject is a cut, not a pan
SWITCH_HOLD = 1.0  # seconds another person must be clearly more active before switching to them
HOLD_LOST = 1.5  # seconds a face may disappear and still be the same person
TALKING = 0.035  # how much more the mouth changes than the rest of the face (0..1) to count as talking; a still photo measures about 0.01-0.02
VOICE_LIFT = 0.01  # a face's lips must move this much more while a voice talks than otherwise to be that voice
VOICE_MARGIN = 1.5  # ...and this many times more than any other face's lips do


# --- sizes --------------------------------------------------------------------------------------

def crop_size(src_w: int, src_h: int, out_w: int, out_h: int) -> tuple[int, int]:
    """The biggest window of the source with the output's shape (even numbers, for the encoder)."""
    target = out_w / out_h
    if src_w / src_h > target:
        ch = src_h - src_h % 2
        cw = min(src_w, int(round(ch * target / 2)) * 2)
    else:
        cw = src_w - src_w % 2
        ch = min(src_h, int(round(cw / target / 2)) * 2)
    return max(2, cw), max(2, ch)


def clamp_center(x: float, y: float, cw: int, ch: int, src_w: int, src_h: int) -> tuple[float, float]:
    return (min(max(x, cw / 2), src_w - cw / 2), min(max(y, ch / 2), src_h - ch / 2))


# --- finding faces --------------------------------------------------------------------------------

@dataclass
class Face:
    x: float  # centre, in source pixels
    y: float
    w: float
    h: float
    score: float = 1.0
    mouth: Optional[np.ndarray] = field(default=None, repr=False)  # small grey patch, to see lips move
    upper: Optional[np.ndarray] = field(default=None, repr=False)  # eyes and nose: moves with the head, not the lips


@dataclass
class Samples:
    times: list[float]  # seconds from clip start
    faces: list[list[Face]]


_detector = None


def _get_detector(w: int, h: int):
    global _detector
    import cv2

    from backend.services.setup import yunet_path

    if _detector is None:
        path = yunet_path()
        if path is None:
            return None
        _detector = cv2.FaceDetectorYN.create(str(path), "", (w, h), MIN_FACE_SCORE, 0.3, 50)
    _detector.setInputSize((w, h))
    return _detector


def _mouth_patch(gray: np.ndarray, row: np.ndarray) -> Optional[np.ndarray]:
    import cv2

    rx, ry, lx, ly = row[10], row[11], row[12], row[13]
    width = abs(lx - rx) * 1.5
    if width < 4:
        return None
    cx, cy = (rx + lx) / 2, (ry + ly) / 2 + width * 0.1
    x0, x1 = int(max(0, cx - width / 2)), int(min(gray.shape[1], cx + width / 2))
    y0, y1 = int(max(0, cy - width * 0.35)), int(min(gray.shape[0], cy + width * 0.35))
    if x1 - x0 < 4 or y1 - y0 < 3:
        return None
    return cv2.resize(gray[y0:y1, x0:x1], (24, 12), interpolation=cv2.INTER_AREA)


def _upper_patch(gray: np.ndarray, row: np.ndarray) -> Optional[np.ndarray]:
    import cv2

    x0, y0 = int(max(0, row[0])), int(max(0, row[1]))
    x1, y1 = int(min(gray.shape[1], row[0] + row[2])), int(min(gray.shape[0], row[1] + row[3] * 0.55))
    if x1 - x0 < 4 or y1 - y0 < 3:
        return None
    return cv2.resize(gray[y0:y1, x0:x1], (24, 12), interpolation=cv2.INTER_AREA)


def _change(a: Optional[np.ndarray], b: Optional[np.ndarray]) -> float:
    if a is None or b is None:
        return 0.0
    return float(np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16)))) / 255


def _video_size(video: Path) -> tuple[int, int]:
    info = ffmpeg.probe_json(video)
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and s.get("width"):
            return int(s["width"]), int(s["height"])
    return 0, 0


def detect_faces(video: Path, start: float, end: float, src_w: int, src_h: int,
                 cancel: proc.CancelToken = proc.NEVER) -> Optional[Samples]:
    """Faces at SAMPLE_FPS between start and end, in source pixels. None if the face finder is missing.

    `video` is the preview copy (same picture as the source, smaller), so positions are scaled up.
    Samples sit on a fixed grid (whole multiples of 1/SAMPLE_FPS seconds into the video), so a search of
    a wider stretch gives exactly the samples a search of this stretch would. Times are from `start`.
    """
    import cv2

    vw, vh = _video_size(video)
    if not vw:
        return None
    scale = min(1.0, DETECT_WIDTH / vw)
    w, h = max(2, int(vw * scale) // 2 * 2), max(2, int(vh * scale) // 2 * 2)
    detector = _get_detector(w, h)
    if detector is None:
        return None
    fx, fy = src_w / w, src_h / h
    frame_bytes = w * h * 3
    buf = bytearray()
    samples = Samples(times=[], faces=[])
    first = math.ceil(max(0.0, start) * SAMPLE_FPS - 1e-6) / SAMPLE_FPS
    offset = first - start

    def on_chunk(data: bytes) -> None:
        buf.extend(data)
        while len(buf) >= frame_bytes:
            frame = np.frombuffer(bytes(buf[:frame_bytes]), dtype=np.uint8).reshape(h, w, 3)
            del buf[:frame_bytes]
            _, rows = detector.detect(frame)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            found = []
            for row in rows if rows is not None else []:
                bw, bh = float(row[2]), float(row[3])
                if bh / h < MIN_FACE_HEIGHT * 0.5:
                    continue
                found.append(Face(x=(row[0] + bw / 2) * fx, y=(row[1] + bh / 2) * fy, w=bw * fx, h=bh * fy,
                                  score=float(row[14]), mouth=_mouth_patch(gray, row), upper=_upper_patch(gray, row)))
            samples.times.append(round(offset + len(samples.times) / SAMPLE_FPS, 3))
            samples.faces.append(found)

    ffmpeg.stream_raw(
        ["-ss", f"{first:.3f}", "-t", f"{max(0.1, end - first):.3f}", "-i", str(video), "-an",
         "-vf", f"fps={SAMPLE_FPS},scale={w}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"],
        on_chunk=on_chunk, cancel=cancel, chunk_size=frame_bytes * 4,
    )
    return samples


_CACHE_SIZE = 6
_cache_lock = threading.Lock()
_cache: "OrderedDict[tuple, tuple[float, float, Samples]]" = OrderedDict()


def _slice(samples: Samples, searched_from: float, start: float, end: float) -> Samples:
    out = Samples(times=[], faces=[])
    for t, faces in zip(samples.times, samples.faces):
        at = searched_from + t
        if start - 1e-3 <= at < end - 1e-3:  # same samples a search of just start..end finds
            out.times.append(round(at - start, 3))
            out.faces.append(faces)
    return out


def faces_between(video: Path, start: float, end: float, src_w: int, src_h: int, pad: float = 0.0,
                  limit: Optional[float] = None, cancel: proc.CancelToken = proc.NEVER) -> Optional[Samples]:
    """Like detect_faces, but reuses an earlier search of the same video that covered start..end.

    On a miss it searches `pad` seconds more on each side (up to `limit`), so small trims in the editor
    are answered at once.
    """
    try:
        key = (str(video), video.stat().st_mtime_ns, src_w, src_h)
    except OSError:
        key = None
    if key is not None:
        with _cache_lock:
            for (k, searched_from, searched_to), samples in _cache.items():
                if k == key and searched_from <= start + 1e-3 and searched_to >= end - 1e-3:
                    return _slice(samples, searched_from, start, end)
    lo = max(0.0, start - pad)
    hi = end + pad if limit is None else min(limit, end + pad)
    samples = detect_faces(video, lo, hi, src_w, src_h, cancel=cancel)
    if samples is None:
        return None
    if key is not None:
        with _cache_lock:
            _cache[(key, lo, hi)] = samples
            while len(_cache) > _CACHE_SIZE:
                _cache.popitem(last=False)
    return _slice(samples, lo, start, end)


# --- following people -------------------------------------------------------------------------------

@dataclass
class Track:
    id: int
    points: dict[int, Face] = field(default_factory=dict)  # sample index -> face
    activity: dict[int, float] = field(default_factory=dict)  # sample index -> how much the mouth moved

    @property
    def last(self) -> int:
        return max(self.points)


def link_tracks(samples: Samples) -> list[Track]:
    """Join the faces of neighbouring samples into people, and measure how much each mouth moves."""
    tracks: list[Track] = []
    max_gap = int(HOLD_LOST * SAMPLE_FPS)
    for i, faces in enumerate(samples.faces):
        live = [t for t in tracks if i - t.last <= max_gap]
        taken: set[int] = set()
        for f in sorted(faces, key=lambda f: -f.h):
            best, best_d = None, 0.0
            for t in live:
                if t.id in taken:
                    continue
                p = t.points[t.last]
                d = ((p.x - f.x) ** 2 + (p.y - f.y) ** 2) ** 0.5 / max(p.h, f.h)
                if d < 1.0 and abs(p.h - f.h) / max(p.h, f.h) < 0.5 and (best is None or d < best_d):
                    best, best_d = t, d
            if best is None:
                best = Track(id=len(tracks))
                tracks.append(best)
            prev = best.points[best.last] if best.points else None
            best.points[i] = f
            if prev is not None and prev.mouth is not None and f.mouth is not None:
                # Lips moving = the mouth changes more than the rest of the face (which also changes when
                # the camera or the head moves, or the video is compressed).
                best.activity[i] = max(0.0, _change(f.mouth, prev.mouth) - _change(f.upper, prev.upper))
            taken.add(best.id)
    return tracks


def shots(cuts: list[float], duration: float) -> list[tuple[float, float]]:
    """The clip split at scene cuts."""
    edges = [0.0] + [c for c in sorted(cuts) if 0.3 < c < duration - 0.3] + [duration]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b - a > 0.05]


def main_tracks(tracks: list[Track], src_h: int) -> list[Track]:
    """People big enough to matter (not the crowd behind), biggest and most on screen first."""
    sizes = {t.id: float(np.median([f.h for f in t.points.values()])) for t in tracks}
    big = [t for t in tracks if sizes[t.id] >= MIN_FACE_HEIGHT * src_h]
    if not big:
        return []
    largest = max(sizes[t.id] for t in big)
    big = [t for t in big if sizes[t.id] >= 0.4 * largest]  # the crowd behind the speakers doesn't count
    return sorted(big, key=lambda t: -(len(t.points) * sizes[t.id]))


def _activity_near(t: Track, i: int, span: int) -> float:
    vals = [t.activity[j] for j in range(i - span, i + span + 1) if j in t.activity]
    return float(np.mean(vals)) if vals else 0.0


Turns = list[tuple[float, float, int]]  # (start, end, speaker) in seconds from the clip start


def speaking_at(turns: Optional[Turns], times: list[float]) -> list[Optional[int]]:
    """Who is talking at each sample time (None: nobody, or not known)."""
    if not turns:
        return [None] * len(times)
    ordered = sorted(turns)
    out: list[Optional[int]] = []
    for t in times:
        who = None
        for a, b, k in ordered:
            if a > t:
                break
            if t < b:
                who = k
        out.append(who)
    return out


def match_voices(people: list[Track], speaking: list[Optional[int]]) -> dict[int, int]:
    """Which face is which voice: the face whose lips move more while that voice talks than while it doesn't, by
    clearly more than any other face's do. Speaker id -> track id; a voice without a clear face (off screen, or
    everyone moving their lips) stays unmatched, and lips decide there."""
    lifts: dict[int, dict[int, float]] = {}
    for v in sorted({k for k in speaking if k is not None}):
        for t in people:
            on = [a for i, a in t.activity.items() if speaking[i] == v]
            off = [a for i, a in t.activity.items() if speaking[i] != v]
            if len(on) < 3 or len(off) < 3:  # under about half a second each way: can't tell
                continue
            lifts.setdefault(v, {})[t.id] = float(np.mean(on)) - float(np.mean(off))
    pairs = sorted(((lift, v, tid) for v, row in lifts.items() for tid, lift in row.items()), reverse=True)
    out: dict[int, int] = {}
    for lift, v, tid in pairs:
        if v in out or tid in out.values() or lift < VOICE_LIFT:
            continue
        others = [x for other, x in lifts[v].items() if other != tid]
        if lift >= VOICE_MARGIN * max(others, default=0.0):
            out[v] = tid
    return out


def focus_points(samples: Samples, tracks: list[Track], cw: int, src_h: int,
                 turns: Optional[Turns] = None) -> list[Optional[tuple[float, float, int]]]:
    """For each sample: where to centre (x, y) and on whom (-1 for a group), or None if nobody is there. With
    `turns` (who speaks when), the person whose voice is heard is followed; otherwise whoever's lips move."""
    main = {t.id: t for t in main_tracks(tracks, src_h)}
    speaking = speaking_at(turns, samples.times)
    face_of = match_voices(list(main.values()), speaking) if turns else {}
    out: list[Optional[tuple[float, float, int]]] = []
    current: Optional[int] = None
    challenger: Optional[int] = None
    challenger_since = 0
    span = int(0.6 * SAMPLE_FPS)
    for i in range(len(samples.times)):
        here = [t for t in main.values() if i in t.points]
        if not here:
            out.append(None)
            continue
        biggest = max(t.points[i].h for t in here)
        here = [t for t in here if t.points[i].h >= 0.5 * biggest]
        left = min(t.points[i].x - t.points[i].w * 0.7 for t in here)
        right = max(t.points[i].x + t.points[i].w * 0.7 for t in here)
        if len(here) == 1 or right - left <= cw * 0.9:
            ys = [t.points[i].y for t in here]
            single = here[0].id if len(here) == 1 else -1
            out.append(((left + right) / 2, float(np.mean(ys)), single))
            if single >= 0:
                current = single
            continue
        # Several people who don't fit together: follow the one whose voice is heard, else whoever is clearly
        # talking (lips moving), else the biggest face, without flicking between them.
        scores = {t.id: _activity_near(t, i, span) for t in here}
        biggest_id = max(here, key=lambda t: t.points[i].h).id
        voice = face_of.get(speaking[i]) if speaking[i] is not None else None
        if voice not in scores:
            voice = None
        if current not in scores:
            if voice is not None:
                current = voice
            else:
                talker = max(scores, key=lambda k: scores[k])
                others = [v for k, v in scores.items() if k != talker]
                clear = scores[talker] >= TALKING and scores[talker] > 2 * max(others, default=0)
                current = talker if clear else biggest_id
            challenger = None
        else:
            best = voice if voice is not None else max(scores, key=lambda k: scores[k])
            clearly = voice is not None or (scores[best] >= TALKING and scores[best] > max(scores[current] * 1.5, scores[current] + 0.01))
            if best != current and clearly:
                if challenger != best:
                    challenger, challenger_since = best, i
                elif (i - challenger_since) / SAMPLE_FPS >= SWITCH_HOLD:
                    current, challenger = best, None
            else:
                challenger = None
        f = main[current].points[i]
        out.append((f.x, f.y, current))
    return out


def smooth(points: list[Optional[tuple[float, float, int]]], times: list[float], shot: tuple[float, float],
           cw: int, ch: int, src_w: int, src_h: int) -> list[CropKey]:
    """Camera-like movement inside one shot: still for small moves, easing for medium ones, a cut for a
    new subject. Key times are from the start of the shot."""
    idx = [i for i, t in enumerate(times) if shot[0] - 1e-6 <= t < shot[1]]
    known = [points[i] for i in idx if points[i] is not None]
    if not known:
        return []
    cx, cy = clamp_center(known[0][0], known[0][1] + ch * 0.1, cw, ch, src_w, src_h)
    goal_x, goal_y = cx, cy
    who = known[0][2]
    keys = [CropKey(t=shot[0], x=round(cx, 1), y=round(cy, 1))]
    for i in idx:
        p = points[i]
        if p is None:
            continue  # nobody visible for a moment: hold still
        t = times[i]
        tx, ty = clamp_center(p[0], p[1] + ch * 0.1, cw, ch, src_w, src_h)
        if (p[2] != who and abs(tx - cx) > cw * CUT_DISTANCE) or abs(tx - cx) > cw * 1.2:
            keys.append(CropKey(t=max(shot[0], t - 0.001), x=round(cx, 1), y=round(cy, 1)))
            cx, cy, goal_x, goal_y = tx, ty, tx, ty
            keys.append(CropKey(t=t, x=round(cx, 1), y=round(cy, 1)))
            who = p[2]
            continue
        who = p[2]
        if abs(tx - goal_x) > cw * DEAD_ZONE or abs(ty - goal_y) > ch * DEAD_ZONE:
            goal_x, goal_y = tx, ty
        cx += (goal_x - cx) * EASE
        cy += (goal_y - cy) * EASE
        if abs(keys[-1].x - cx) >= 1 or abs(keys[-1].y - cy) >= 1:
            keys.append(CropKey(t=t, x=round(cx, 1), y=round(cy, 1)))
    return [k.model_copy(update={"t": round(k.t - shot[0], 3)}) for k in keys]


def split_pair(tracks: list[Track], n_samples: int, cw: int, src_w: int, src_h: int, out_w: int,
               out_h: int) -> Optional[tuple[Track, Track]]:
    """Two people who are both on screen most of the time but too far apart to show together.
    Returns (left person, right person)."""
    main = main_tracks(tracks, src_h)[:2]
    if len(main) < 2 or n_samples == 0:
        return None
    a, b = main
    both = set(a.points) & set(b.points)
    if len(both) < 0.6 * n_samples:
        return None
    spans = [abs(a.points[i].x - b.points[i].x) + (a.points[i].w + b.points[i].w) * 0.7 for i in both]
    if np.median(spans) <= cw * 0.9:
        return None  # they fit in one frame
    # Each half is wider than the full tall frame; if both people would show up in both halves, a split
    # only repeats the picture.
    half_w = crop_size(src_w, src_h, out_w, out_h // 2)[0]
    if np.median([abs(a.points[i].x - b.points[i].x) for i in both]) < half_w * 0.6:
        return None
    a_left = np.median([a.points[i].x for i in both]) < np.median([b.points[i].x for i in both])
    return (a, b) if a_left else (b, a)


def plan_from_faces(samples: Optional[Samples], src_w: int, src_h: int, out_w: int, out_h: int, duration: float,
                    scene_cuts: list[float], mode: str = "auto", turns: Optional[Turns] = None) -> CropPlan:
    """Turn face positions into a crop plan. `scene_cuts` and `turns` are in seconds from the clip start."""
    cw, ch = crop_size(src_w, src_h, out_w, out_h)
    plan = CropPlan(src_w=src_w, src_h=src_h, crop_w=cw, crop_h=ch)
    center = [CropKey(t=0, x=round(src_w / 2, 1), y=round(src_h / 2, 1))]
    if mode == "fit":
        plan.segments = [CropSegment(start=0, end=duration, layout="fit")]
        return plan
    if samples is None or not samples.times or mode == "center":
        plan.segments = [CropSegment(start=0, end=duration, layout="track", keys=center)]
        return plan
    tracks = link_tracks(samples)
    people = main_tracks(tracks, src_h)
    n = len(samples.times)
    with_faces = sum(1 for i in range(n) if any(i in t.points for t in people))
    plan.faces_found = with_faces > 0
    if mode == "split" or (mode == "auto" and out_h > out_w):
        pair = split_pair(tracks, n, cw, src_w, src_h, out_w, out_h)
        if pair is not None:
            plan.segments = _split_segments(pair, samples, scene_cuts, duration, src_w, src_h, out_w, out_h)
            return plan
    if mode == "auto" and with_faces < 0.3 * n:
        # Hardly anyone on screen (slides, gameplay, scenery): show the whole picture.
        plan.segments = [CropSegment(start=0, end=duration, layout="fit")]
        return plan
    points = focus_points(samples, tracks, cw, src_h, turns)
    segs: list[CropSegment] = []
    previous = center
    for a, b in shots(scene_cuts, duration):
        keys = smooth(points, samples.times, (a, b), cw, ch, src_w, src_h)
        if not keys:  # nobody in this shot: keep the framing of the shot before
            keys = [CropKey(t=0, x=previous[-1].x, y=previous[-1].y)]
        segs.append(CropSegment(start=round(a, 3), end=round(b, 3), layout="track", keys=keys))
        previous = keys
    plan.segments = _merge_still(segs)
    return plan


def _split_segments(pair: tuple[Track, Track], samples: Samples, cuts: list[float], duration: float,
                    src_w: int, src_h: int, out_w: int, out_h: int) -> list[CropSegment]:
    hcw, hch = crop_size(src_w, src_h, out_w, out_h // 2)
    segs = []
    for a, b in shots(cuts, duration):
        ids = [i for i, t in enumerate(samples.times) if a <= t < b]
        keys = []
        for person in pair:
            pts = [person.points[i] for i in ids if i in person.points] or list(person.points.values())
            x, y = clamp_center(float(np.median([p.x for p in pts])), float(np.median([p.y for p in pts])) + hch * 0.05,
                                hcw, hch, src_w, src_h)
            keys.append([CropKey(t=0, x=round(x, 1), y=round(y, 1))])
        segs.append(CropSegment(start=round(a, 3), end=round(b, 3), layout="split", keys=keys[0], keys_b=keys[1]))
    return segs


def _merge_still(segs: list[CropSegment]) -> list[CropSegment]:
    """Neighbouring shots with the same still framing become one (fewer pieces to join when rendering)."""
    out: list[CropSegment] = []
    for s in segs:
        prev = out[-1] if out else None
        if (prev is not None and s.layout == prev.layout == "track" and len(s.keys) == 1 and len(prev.keys) == 1
                and abs(s.keys[0].x - prev.keys[0].x) < 1 and abs(s.keys[0].y - prev.keys[0].y) < 1):
            out[-1] = prev.model_copy(update={"end": s.end})
        else:
            out.append(s)
    return out


def plan_crop(src, media: MediaInfo, start: float, end: float, out_w: int, out_h: int,
              mode: str = "auto", manual: Optional[dict] = None, cancel: proc.CancelToken = proc.NEVER,
              preview: Optional[Path] = None, scene_cuts: Optional[list[float]] = None, pad: float = 0.0,
              turns: Optional[Turns] = None) -> CropPlan:
    """The framing for start..end. `pad` > 0 searches a little beyond the clip and remembers it (editor). `turns`:
    who speaks when, in seconds from `start` (speakers.turns_between)."""
    w, h = media.width, media.height
    cw, ch = crop_size(w, h, out_w, out_h)
    duration = max(0.1, end - start)
    if mode == "manual" and manual:
        x, y = clamp_center(float(manual.get("x", 0.5)) * w, float(manual.get("y", 0.5)) * h, cw, ch, w, h)
        return CropPlan(src_w=w, src_h=h, crop_w=cw, crop_h=ch, clip_start=round(start, 3), segments=[
            CropSegment(start=0, end=duration, layout="track", keys=[CropKey(t=0, x=round(x, 1), y=round(y, 1))])])
    cuts = [round(c - start, 3) for c in (scene_cuts or []) if start < c < end]
    samples = None
    whole_picture_fits = cw >= w - 2 and ch >= h - 2
    if mode in ("auto", "face", "split") and not whole_picture_fits:
        video = Path(preview) if preview is not None and Path(preview).exists() else Path(src)
        try:
            samples = faces_between(video, start, end, w, h, pad=pad, limit=media.duration or None, cancel=cancel)
        except Cancelled:
            raise
        except Exception as exc:  # framing must never stop a clip: use the centre instead
            log.warning("finding faces failed, using the centre: %s", exc)
    plan = plan_from_faces(samples, w, h, out_w, out_h, duration, cuts, mode=mode, turns=turns)
    plan.clip_start = round(start, 3)
    return plan
