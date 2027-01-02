"""Insights (brief section 11): when to read each post's numbers, reading them, and what the clip was like.

Stats are read about 1 hour, 24 hours, 48 hours and 7 days after a post went out, then weekly until it's 4 weeks
old (AGES). If ClipMaker was closed at one of those times, it reads them once when it's back (one snapshot covers
every age it missed) and keeps the true age, so a "48-hour" number is never a 5-day number. The schedule is worked
out from `posts.posted_at` and the snapshots in `post_stats`, so it survives restarts with no job table. A fetch that
fails waits RETRY before it's tried again; a platform-wide problem (not connected, a missing permission) is kept
on the posts and shown on the Insights screen in words.

Each post also carries the facts Insights compares posts by, taken when it went out (`facts()`, stored in
`posts.sent["facts"]`): the clip's length, kind, how it opens, voices, caption style, hook title, and privacy.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional

from backend import db
from backend.services.insights import fetch
from backend.services.plan import clock

log = logging.getLogger("clipmaker.insights")

AGES = (1, 24, 48, 168, 336, 504, 672)  # hours after posting
LAST = AGES[-1] + 48  # after this age a post isn't read any more (a missed last fetch still gets 2 days)
RETRY = 20.0 if clock.testing() else 1800.0  # a failed fetch waits this long
EVERY = 3.0 if clock.testing() else 300.0  # how often the worker looks for due fetches
REFRESH_GAP = 5.0 if clock.testing() else 600.0  # "Check now" at most this often
TRACKED = ("posted", "posted_manual")
PLATFORMS = ("youtube", "instagram", "facebook", "tiktok")
_lock = threading.Lock()
_last_refresh = {"at": 0.0}


# --- the clip's facts ----------------------------------------------------------------------------------------------

def _teaser(doc) -> bool:
    """The clip opens with a teaser: a moment from later moved to the front (backend/pipeline/teaser.py)."""
    from backend.timeline.document import main_track

    items = list(main_track(doc).items)
    return len(items) >= 2 and getattr(items[0], "source_in", 0) > getattr(items[1], "source_in", 0) + 0.5


def facts(conn, clip_id: Optional[int], privacy: str = "public") -> dict[str, Any]:
    """What the clip is like now, for comparing posts later. Missing parts are left out (never guessed)."""
    out: dict[str, Any] = {"privacy": privacy or "public"}
    if not clip_id:
        return out
    row = conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
    if row is None:
        return out
    clip = dict(row)
    out["category"] = clip.get("category") or ""
    try:
        from backend.services import learning

        f = learning.clip_features(conn, clip)
        out["voices"] = 2 if f.get("two_voices") else 1
    except Exception:  # noqa: BLE001 - a fact we can't read is left out
        pass
    try:
        from backend.timeline import store as tstore
        from backend.timeline.document import OverlayTrack

        doc, _, _ = tstore.load(conn, clip_id)
        out["length_s"] = round(float(doc.duration), 1)
        cap = doc.captions()
        out["caption_style"] = "none" if cap is None or cap.hidden or cap.style.preset == "none" else cap.style.preset
        out["hook_title"] = any(it.id.startswith("hook") and getattr(it, "start", 1) < 1.0
                                for t in doc.tracks if isinstance(t, OverlayTrack) for it in t.items)
        opening, words = _opening_words(conn, clip, doc)
        out["hook"] = "teaser" if _teaser(doc) else ("question" if opening.rstrip().endswith("?") else "statement")
        from backend.pipeline import post_text

        found = post_text.topics(words)
        if found:
            out["topics"] = found
    except Exception:  # noqa: BLE001 - an old or broken document: keep what's known
        log.warning("couldn't read the facts of clip %s", clip_id, exc_info=True)
        out.setdefault("length_s", round(float(clip["end"] - clip["start"]), 1))
    return out


def _opening_words(conn, clip: dict, doc) -> tuple[str, list[str]]:
    """The clip's first sentence (to tell a question opening from a statement) and all the words said in its pieces
    (for its topics), from the transcript."""
    from backend.api.common import cached_transcript
    from backend.services import storage
    from backend.timeline.document import main_track

    project = conn.execute("SELECT * FROM projects WHERE id=?", (clip["project_id"],)).fetchone()
    t = cached_transcript(storage.project_dir(dict(project))) if project else None
    if t is None:
        return "", []
    pieces = main_track(doc).items
    start = getattr(pieces[0], "source_in", clip["start"])
    first = next((s.text for s in t.sentences if s.end > start + 0.05), "")
    spans = [(getattr(p, "source_in", clip["start"]), getattr(p, "source_out", clip["end"])) for p in pieces]
    words = [w.text for w in t.words if any(a - 0.05 <= w.start < b for a, b in spans)]
    return first, words


# --- the schedule --------------------------------------------------------------------------------------------------

def _snapshots(conn, post_ids: list[int]) -> dict[int, list[dict]]:
    if not post_ids:
        return {}
    marks = ",".join("?" * len(post_ids))
    out: dict[int, list[dict]] = {i: [] for i in post_ids}
    for r in conn.execute(f"SELECT * FROM post_stats WHERE post_id IN ({marks}) ORDER BY fetched_at", post_ids):
        out[r["post_id"]].append({"fetched_at": r["fetched_at"], "age_hours": r["age_hours"], "metrics": db.loads(r["metrics"], {}) or {}})
    return out


def next_age(posted_at: float, snaps: list[dict], now: float) -> Optional[int]:
    """The age (hours) this post is due to be read for now, or None. A snapshot covers an age once it was taken at
    or after it, so one late fetch covers every age missed before it."""
    age = (now - posted_at) / 3600
    if age > LAST:
        return None
    taken = max((s["age_hours"] for s in snaps), default=-1.0)
    due = [a for a in AGES if a <= age and taken < a * 0.98]
    return due[-1] if due else None


def next_due_at(posted_at: float, snaps: list[dict]) -> Optional[float]:
    taken = max((s["age_hours"] for s in snaps), default=-1.0)
    for a in AGES:
        if taken < a * 0.98:
            return posted_at + a * 3600
    return None


def tracked(conn) -> list[dict]:
    """Posts whose numbers ClipMaker reads: out there, as the user asked (not made private by the platform)."""
    from backend.services.posting import store

    rows = conn.execute(f"SELECT * FROM posts WHERE state IN ({','.join('?' * len(TRACKED))}) AND posted_at IS NOT NULL "
                        "ORDER BY posted_at", TRACKED).fetchall()
    return [store.from_row(r) for r in rows]


def due(now: float) -> list[dict]:
    with db.db() as conn:
        posts = tracked(conn)
        snaps = _snapshots(conn, [p["id"] for p in posts])
    out = []
    for p in posts:
        if p.get("stats_tried_at") and now - p["stats_tried_at"] < RETRY:
            continue
        if next_age(p["posted_at"], snaps[p["id"]], now) is not None:
            out.append(p)
    return out


def _save(result: fetch.Result, posts: list[dict], now: float) -> int:
    from backend.services.posting import store

    saved = 0
    with db.db() as conn:
        for p in posts:
            fields: dict[str, Any] = {"stats_tried_at": now}
            if p["id"] in result.remote:
                fields["remote"] = {**(p.get("remote") or {}), **result.remote[p["id"]]}
            if p["id"] in result.numbers:
                conn.execute("INSERT INTO post_stats(post_id, fetched_at, age_hours, metrics) VALUES(?,?,?,?)",
                             (p["id"], now, round((now - p["posted_at"]) / 3600, 3), db.dumps(result.numbers[p["id"]])))
                fields["stats_problem"] = None
                fields["stats_tried_at"] = None
                saved += 1
            else:
                fields["stats_problem"] = result.problems.get(p["id"]) or result.platform_problem or None
            store.update(conn, p["id"], **fields)
    return saved


def read(posts: list[dict], now: Optional[float] = None) -> int:
    """Read the numbers of these posts now, platform by platform. Returns how many snapshots were saved."""
    now = clock.now() if now is None else now
    saved = 0
    with _lock:
        for pid in PLATFORMS:
            mine = [p for p in posts if p["platform"] == pid]
            if not mine:
                continue
            try:
                result = fetch.FETCHERS[pid](mine)
            except Exception:  # noqa: BLE001 - one platform's surprise never stops the rest
                log.exception("reading %s stats failed", pid)
                result = fetch.Result(platform_problem="Something went wrong reading the numbers. ClipMaker tries again later.")
            saved += _save(result, mine, now)
    return saved


def tick(now: float) -> int:
    """The worker's turn: read every post that is due, and once a week save what was learned."""
    posts = due(now)
    n = read(posts, now) if posts else 0
    try:
        from backend.services.insights import learn

        learn.snapshot_if_due(now)
    except Exception:  # noqa: BLE001 - learning never stops the readings
        log.warning("couldn't save this week's learning snapshot", exc_info=True)
    return n


def refresh_now() -> dict:
    """Check now: read every tracked post younger than 4 weeks (at most every 10 minutes)."""
    now = clock.now()
    wait = REFRESH_GAP - (now - _last_refresh["at"])
    if wait > 0:
        return {"read": 0, "wait_seconds": int(wait) + 1}
    _last_refresh["at"] = now
    with db.db() as conn:
        posts = [p for p in tracked(conn) if (now - p["posted_at"]) / 3600 <= LAST]
    return {"read": read(posts, now), "wait_seconds": 0}
