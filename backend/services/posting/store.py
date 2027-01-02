"""Post rows (the `posts` table, migration 11) and their states.

A post is one clip going to one platform. Its life:

    draft        being set up in the Post panel; nothing has been sent
    queued       Post now was pressed; waiting for the worker (nothing sent yet, so it can still be cancelled)
    publishing   the worker has saved this state and is talking to the platform. If ClipMaker stops here, or the
                 platform's answer is unclear, the post becomes `unknown`: it may have gone out
    processing   the platform has the video and is still working on it
    unknown      it may have been posted. The platform is asked (status and recent posts) before anything else
                 happens; it is never sent again until the platform has confirmed nothing went out
    posted / uploaded_private / scheduled / sent_to_drafts / posted_manual
                 out there (public; private on YouTube; YouTube will publish it at a set time; in the TikTok
                 inbox; posted by hand with the manual post helper)
    failed       the platform confirmed nothing was posted (or it was never sent): Retry is safe
    cancelled    stopped before anything was sent
"""

from __future__ import annotations

import secrets as pysecrets
from typing import Any, Optional

from backend import db

OUT_THERE = ("posted", "uploaded_private", "scheduled", "sent_to_drafts", "posted_manual")
IN_FLIGHT = ("queued", "publishing", "processing", "unknown")
# A clip can't be sent to a platform again while one of these exists for it (duplicate protection).
BLOCKING = OUT_THERE + IN_FLIGHT
EDITABLE = ("draft", "failed")
STATES = ("draft", "cancelled") + IN_FLIGHT + OUT_THERE + ("failed",)

JSON_FIELDS = ("options", "sent", "checks", "remote", "error")


def _out(row) -> Optional[dict]:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_FIELDS:
        d[k] = db.loads(d.get(k), None if k in ("sent", "checks", "error") else {})
    return d


def new_key() -> str:
    """The idempotency key: saved with the post before the platform is called, and sent where the platform takes
    one, so the same attempt is never made twice."""
    return "cm-" + pysecrets.token_hex(12)


def create(conn, clip: dict, platform: str, options: Optional[dict] = None) -> dict:
    now = db.now()
    cur = conn.execute(
        "INSERT INTO posts(clip_id, project_id, platform, state, idem_key, options, created_at, updated_at)"
        " VALUES(?,?,?,'draft',?,?,?,?)",
        (clip["id"], clip["project_id"], platform, new_key(), db.dumps(options or {}), now, now))
    return get(conn, int(cur.lastrowid))


def get(conn, post_id: int) -> Optional[dict]:
    return _out(conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone())


def latest(conn, clip_id: int, platform: str) -> Optional[dict]:
    """The clip's newest post to this platform that wasn't cancelled."""
    return _out(conn.execute(
        "SELECT * FROM posts WHERE clip_id=? AND platform=? AND state != 'cancelled' ORDER BY id DESC LIMIT 1",
        (clip_id, platform)).fetchone())


def for_clip(conn, clip_id: int) -> list[dict]:
    return [_out(r) for r in conn.execute(
        "SELECT * FROM posts WHERE clip_id=? AND state != 'cancelled' ORDER BY id", (clip_id,))]


def update(conn, post_id: int, **fields: Any) -> None:
    if not fields:
        return
    for k in JSON_FIELDS:
        if k in fields and not (fields[k] is None or isinstance(fields[k], str)):
            fields[k] = db.dumps(fields[k])
    fields["updated_at"] = db.now()
    cols = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE posts SET {cols} WHERE id=?", (*fields.values(), post_id))


def move(conn, post_id: int, to: str, allowed_from: tuple[str, ...], **fields: Any) -> bool:
    """Change the state only if it is still one of `allowed_from` (one statement, so two clicks or two processes
    can never both start the same post). Returns whether it changed."""
    for k in JSON_FIELDS:
        if k in fields and not (fields[k] is None or isinstance(fields[k], str)):
            fields[k] = db.dumps(fields[k])
    fields["updated_at"] = db.now()
    sets = ", ".join(["state=?"] + [f"{k}=?" for k in fields])
    marks = ",".join("?" for _ in allowed_from)
    cur = conn.execute(f"UPDATE posts SET {sets} WHERE id=? AND state IN ({marks})",
                       (to, *fields.values(), post_id, *allowed_from))
    return cur.rowcount == 1


def claim_queued() -> Optional[dict]:
    """The next post to send, moved to `publishing` and saved before the platform is called."""
    with db.db() as conn:
        row = conn.execute(
            "UPDATE posts SET state='publishing', started_at=?, attempts=attempts+1, updated_at=?, message=''"
            " WHERE id = (SELECT id FROM posts WHERE state='queued' ORDER BY id LIMIT 1) RETURNING *",
            (db.now(), db.now())).fetchone()
        return _out(row)


def due_checks(now: float) -> list[dict]:
    """Unclear posts whose platform should be asked again."""
    with db.db() as conn:
        return [_out(r) for r in conn.execute(
            "SELECT * FROM posts WHERE state IN ('unknown','processing') AND COALESCE(next_check_at, 0) <= ?"
            " ORDER BY id", (now,))]


def interrupted() -> int:
    """When the worker starts: a post that was being sent when ClipMaker stopped may have gone out. It becomes
    `unknown`, to be checked with the platform before anything else."""
    with db.db() as conn:
        cur = conn.execute(
            "UPDATE posts SET state='unknown', next_check_at=?, updated_at=?,"
            " message='ClipMaker stopped while sending this. Checking with the platform whether it went out.'"
            " WHERE state='publishing'", (db.now(), db.now()))
        return cur.rowcount
