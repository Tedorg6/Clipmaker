"""Learning what I keep (brief section 6.4).

Every clip's fate is written down as it happens: downloaded, exported, edited (and how much), posted, skipped in
Autopilot, deleted, thumbs up or down. Each record keeps the clip's features as they were, so a deleted clip still
counts. From these, a small logistic regression learns which kinds of clips this person keeps. Its guess is
blended into the ranking with a weight that is zero until about 30 decisions and grows with more, and every clip
it moved says so in plain words ("Picked for you: you usually keep short funny stories.").

Nothing leaves the computer. Settings can turn it off and reset it.
"""

from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from typing import Iterable, Optional

import numpy as np

from backend import db

KEEP = {"downloaded", "exported", "posted", "thumbs_up"}
DROP = {"deleted", "thumbs_down", "skipped"}
KINDS = KEEP | DROP | {"edited"}
MIN_DECISIONS = 30  # below this the model doesn't count at all
FULL_DECISIONS = 110  # ...and from here it counts as much as it ever will
MAX_WEIGHT = 0.35  # at most this share of a clip's ranking comes from what was learned

CATEGORIES = ("funny", "story", "how-to", "insightful", "surprising", "debate", "emotional")
FEATURES = ("opening", "energy", "reaction", "completeness", "short", "long", "two_voices", "exchange", *CATEGORIES)

# How each feature reads in "you usually keep ..." (adjective, noun), and when it is present.
ADJ = {"short": "short", "long": "longer", "funny": "funny", "energy": "lively", "surprising": "surprising",
       "emotional": "emotional"}  # in the order they are said: "short funny stories"
NOUN = {"story": "stories", "how-to": "how-tos", "two_voices": "conversations", "exchange": "questions with their answers",
        "debate": "debates", "insightful": "insights", "reaction": "moments with a big reaction",
        "completeness": "complete thoughts"}


def features(scores: dict, category: str, duration: float, why_keys: Iterable[str] = (),
             shares: Iterable[tuple[int, float]] = ()) -> dict[str, float]:
    """What the model looks at: the score's own parts (0..1), the length, the kind of clip, and who talks."""
    s = scores or {}
    shares = list(shares)
    f = {
        "opening": float(s.get("opening", s.get("hook", 0.5))),
        "energy": float(s.get("energy", 0.5)),
        "reaction": float(s.get("reaction", 0.0)),
        "completeness": float(s.get("completeness", s.get("payoff", 0.5))),
        "short": 1.0 if duration <= 30 else 0.0,
        "long": 1.0 if duration >= 60 else 0.0,
        "two_voices": 1.0 if sum(1 for _, v in shares if v >= 0.2) >= 2 else 0.0,
        "exchange": 1.0 if "exchange" in set(why_keys) else 0.0,
    }
    for c in CATEGORIES:
        f[c] = 1.0 if category == c else 0.0
    return {k: round(max(0.0, min(1.0, v)), 4) for k, v in f.items()}


def clip_features(conn, clip: dict) -> dict[str, float]:
    """A saved clip's features, from its row (and who talks in it, if the voices were told apart)."""
    why = db.loads(clip.get("why")) or {}
    keys = [p.get("key") for p in why.get("parts", [])]
    shares: list[tuple[int, float]] = []
    try:
        from backend.api.common import cached_transcript
        from backend.pipeline import speakers
        from backend.services import storage

        project = conn.execute("SELECT * FROM projects WHERE id=?", (clip["project_id"],)).fetchone()
        t = cached_transcript(storage.project_dir(dict(project))) if project else None
        if t is not None and len(t.speakers) > 1:
            shares = speakers.shares(t, clip["start"], clip["end"])
    except Exception:  # noqa: BLE001 - who talks is a detail; the rest still counts
        shares = []
    return features(db.loads(clip.get("scores"), {}) or {}, clip.get("category") or "", clip["end"] - clip["start"], keys, shares)


def record(clip_id: int, kind: str, amount: float = 0.0, once: bool = True) -> None:
    """Write down what happened to a clip. `once`: a second "downloaded" of the same clip adds nothing."""
    if kind not in KINDS:
        raise ValueError(kind)
    with db.db() as conn:
        clip = conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
        if clip is None:
            return
        clip = dict(clip)
        if kind == "edited":
            row = conn.execute("SELECT id, amount FROM feedback WHERE clip_id=? AND kind='edited'", (clip_id,)).fetchone()
            if row is not None:
                if amount > row["amount"]:
                    conn.execute("UPDATE feedback SET amount=?, created_at=? WHERE id=?", (round(amount, 3), db.now(), row["id"]))
                return
        elif once and conn.execute("SELECT 1 FROM feedback WHERE clip_id=? AND kind=?", (clip_id, kind)).fetchone():
            return
        conn.execute("INSERT INTO feedback(clip_id, project_id, kind, amount, features, created_at) VALUES(?,?,?,?,?,?)",
                     (clip_id, clip["project_id"], kind, round(float(amount), 3), json.dumps(clip_features(conn, clip)), db.now()))
    _model_cache.clear()


def record_safely(clip_id: int, kind: str, amount: float = 0.0) -> None:
    """For hooks in downloads, exports and edits: a problem here never stops what the person was doing."""
    import logging

    try:
        record(clip_id, kind, amount)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("clipmaker.learning").warning("couldn't write down %s for clip %s: %s", kind, clip_id, exc)


def decisions(conn=None) -> list[tuple[dict[str, float], int, float]]:
    """One (features, kept 1 or 0, weight) per clip that was decided on. A clip deleted or given a thumbs down
    was not kept, even if it was downloaded first; one only edited was kept, counting for half."""
    own = conn is None
    if own:
        ctx = db.db()
        conn = ctx.__enter__()
    try:
        rows = conn.execute("SELECT clip_id, kind, amount, features, created_at FROM feedback ORDER BY created_at, id").fetchall()
    finally:
        if own:
            ctx.__exit__(None, None, None)
    by_clip: dict[int, dict] = {}
    for r in rows:
        d = by_clip.setdefault(r["clip_id"], {"kinds": set(), "features": None, "last_thumb": None})
        d["kinds"].add(r["kind"])
        d["features"] = json.loads(r["features"])
        if r["kind"] in ("thumbs_up", "thumbs_down"):
            d["last_thumb"] = r["kind"]
    out = []
    for d in by_clip.values():
        k = d["kinds"]
        if d["last_thumb"] == "thumbs_down" or "deleted" in k:
            out.append((d["features"], 0, 1.0))
        elif d["last_thumb"] == "thumbs_up" or k & {"downloaded", "exported", "posted"}:
            out.append((d["features"], 1, 1.0))
        elif "skipped" in k:
            out.append((d["features"], 0, 1.0))
        elif "edited" in k:
            out.append((d["features"], 1, 0.5))
    return out


@dataclass
class Model:
    mean: np.ndarray
    std: np.ndarray
    coef: np.ndarray
    intercept: float
    n: int  # decisions it learned from
    weight: float  # how much it counts in the ranking

    def vector(self, f: dict[str, float]) -> np.ndarray:
        return (np.array([f.get(k, 0.0) for k in FEATURES]) - self.mean) / self.std

    def keep_chance(self, f: dict[str, float]) -> float:
        z = float(self.vector(f) @ self.coef + self.intercept)
        return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def weight_for(n: int) -> float:
    if n < MIN_DECISIONS:
        return 0.0
    return round(MAX_WEIGHT * min(1.0, (n - MIN_DECISIONS + 10) / (FULL_DECISIONS - MIN_DECISIONS + 10)), 3)


def train(rows: list[tuple[dict[str, float], int, float]], steps: int = 800) -> Optional[Model]:
    """Logistic regression by gradient descent, on standardised features with a little L2, so a handful of
    decisions can't swing it. None without both kept and dropped clips."""
    if not rows:
        return None
    y = np.array([r[1] for r in rows], dtype=float)
    if y.min() == y.max():
        return None
    x = np.array([[r[0].get(k, 0.0) for k in FEATURES] for r in rows], dtype=float)
    w = np.array([r[2] for r in rows], dtype=float)
    mean, std = x.mean(axis=0), x.std(axis=0)
    std[std < 1e-6] = 1.0
    xs = (x - mean) / std
    coef = np.zeros(len(FEATURES))
    b = float(np.log((y * w).sum() / max(1e-9, ((1 - y) * w).sum())))
    lam, rate = 10.0, 0.5  # about ten imagined neutral decisions hold each weight near zero
    total = w.sum()
    for _ in range(steps):
        p = 1 / (1 + np.exp(-np.clip(xs @ coef + b, -30, 30)))  # clipped: no overflow on well-separated data
        g = xs.T @ ((p - y) * w) / total + lam * coef / total
        coef -= rate * g
        b -= rate * float(((p - y) * w).sum() / total)
    return Model(mean=mean, std=std, coef=coef, intercept=b, n=len(rows), weight=weight_for(len(rows)))


_model_cache: dict[str, Optional[Model]] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(db.get_setting("learn_from_me"))


def model() -> Optional[Model]:
    """What was learned so far (kept until something new happens), or None."""
    with _lock:
        if "m" not in _model_cache:
            _model_cache["m"] = train(decisions())
        return _model_cache["m"]


def forget_cache() -> None:
    _model_cache.clear()


def status() -> dict:
    """For Settings: whether it's on, how many decisions it has, how much they count, and what stands out."""
    rows = decisions()
    m = model()
    return {"enabled": enabled(), "decisions": len(rows), "needed": MIN_DECISIONS,
            "weight": m.weight if m else 0.0, "summary": summary(m)}


def reset() -> int:
    """Forget everything learned. Returns how many records were removed."""
    with db.db() as conn:
        n = conn.execute("DELETE FROM feedback").rowcount
    _model_cache.clear()
    return n


def _present(k: str, f: dict[str, float], m: Model) -> bool:
    """A yes/no feature that is there, or a measured one clearly above the usual."""
    j = FEATURES.index(k)
    if k in ("short", "long", "two_voices", "exchange", *CATEGORIES):
        return f.get(k, 0.0) > 0.5
    return (f.get(k, 0.0) - float(m.mean[j])) / float(m.std[j]) > 0.5


def phrase(m: Model, f: dict[str, float]) -> str:
    """Why the model likes this clip, as "you usually keep short funny stories", from the features that pushed
    it up most. Empty when nothing stands out."""
    contrib = m.vector(f) * m.coef
    ranked = [FEATURES[j] for j in np.argsort(-contrib) if contrib[j] > 0.05 and _present(FEATURES[j], f, m)]
    top = [k for k in ranked if k in ADJ][:2]
    adjs = [ADJ[k] for k in ADJ if k in top]
    nouns = [NOUN[k] for k in ranked if k in NOUN][:1]
    opening = "opening" in ranked[:3]
    if not adjs and not nouns and not opening:
        return ""
    return f"you usually keep {' '.join(adjs + (nouns or ['clips']))}{' with a strong opening' if opening else ''}"


def summary(m: Optional[Model]) -> list[str]:
    """The strongest things it learned, for Settings ("short clips", "funny ones")."""
    if m is None or m.weight <= 0:
        return []
    out = []
    for j in np.argsort(-np.abs(m.coef)):
        if abs(m.coef[j]) < 0.3 or len(out) >= 4:
            continue
        k = FEATURES[j]
        word = f"{ADJ[k]} clips" if k in ADJ else NOUN.get(k, "clips with a strong opening" if k == "opening" else k)
        out.append(("More often keeps " if m.coef[j] > 0 else "Less often keeps ") + word)
    return out


def blend(candidates: list, shares_of=None) -> list:
    """Move each candidate's score toward what this person usually keeps: score + weight × (100 × chance - score).
    The change is one more part of its "Why this clip", so the parts still add up. Nothing changes when learning is
    off or has too few decisions. `shares_of(start, end)` gives who talks in a stretch."""
    from backend.models import WhyPart

    if not candidates or not enabled():
        return candidates
    m = model()
    if m is None or m.weight <= 0:
        return candidates
    out = []
    for c in candidates:
        keys = [p.key for p in c.why.parts] if c.why else []
        f = features(c.scores, c.category, c.end - c.start, keys, shares_of(c.start, c.end) if shares_of else ())
        chance = m.keep_chance(f)
        delta = round(m.weight * (100 * chance - c.score), 1)
        new = max(0.0, min(100.0, round(c.score + delta, 1)))
        delta = round(new - c.score, 1)
        if abs(delta) < 0.05:
            out.append(c)
            continue
        said = phrase(m, f) if delta > 0 else ""
        part = WhyPart(key="learned", label="Picked for you" if delta > 0 else "Not what you usually keep",
                       detail=said[0].upper() + said[1:] if said else "from the clips you kept and the ones you didn't",
                       points=delta, kind="good" if delta > 0 else "weak")
        why = c.why
        if why is not None:
            why = why.model_copy(update={"total": new, "parts": [*why.parts, part],
                                         "learned": f"Picked for you: {said}." if said else why.learned})
        scores = {**c.scores, "learned": delta}
        out.append(c.model_copy(update={"score": new, "scores": scores, "why": why}))
    return out


def edit_amount(doc, orig_start: float, orig_end: float) -> float:
    """How much of the clip the person changed, 0..1: the seconds of video added or taken away against the
    moment ClipMaker picked, as a share of it, and at least 0.05 for any change (a new caption style counts)."""
    spans = sorted((it.source_in, it.source_out) for it in doc.main().items if it.asset_id == "src" and not it.freeze)
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 1e-3:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    kept = sum(max(0.0, min(b, orig_end) - max(a, orig_start)) for a, b in merged)
    total = sum(b - a for a, b in merged)
    length = max(0.5, orig_end - orig_start)
    changed = (length - kept) + (total - kept)
    return round(max(0.05, min(1.0, changed / length)), 3)
