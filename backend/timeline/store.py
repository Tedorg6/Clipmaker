"""Where timeline documents live: the timelines table (one per clip, with a version number that goes up by
one on every save) and the snapshots table (restore points).

A clip from before the editor gets its document the first time anything asks for it. After that the
document is the truth: saving one also writes the old clip fields it implies (start, end, shape,
framing, captions), and the old editor's edits are applied onto the document, so both stay in step
until the new editor replaces the old one.
"""

from __future__ import annotations

import sqlite3
from typing import Optional

from backend import config, db
from backend.timeline import migrate, upgrade
from backend.timeline.document import TimelineDoc

SNAPSHOT_EVERY = 300.0  # seconds: a restore point at most this often while editing
SNAPSHOTS_KEPT = 50  # per clip; the oldest automatic ones go first


class Conflict(Exception):
    """The document was saved somewhere else since this edit started."""

    def __init__(self, current: int):
        super().__init__(f"the clip is at version {current}")
        self.current = current


def _row(conn: sqlite3.Connection, clip_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM timelines WHERE clip_id=?", (clip_id,)).fetchone()


def _media_for(conn: sqlite3.Connection, clip: dict):
    from backend.pipeline import runner
    from backend.services import storage

    project = dict(conn.execute("SELECT * FROM projects WHERE id=?", (clip["project_id"],)).fetchone())
    media = runner.load_media(storage.project_dir(project))
    if media is None:
        from backend.models import MediaInfo

        # The video was never read (it failed early): a stand-in that keeps the clip's own numbers.
        media = MediaInfo(duration=float(clip["end"]), width=1920, height=1080, coded_width=1920, coded_height=1080, fps=30.0)
    return media


def load(conn: sqlite3.Connection, clip_id: int) -> tuple[TimelineDoc, int, float]:
    """The clip's document, its version and when it was saved. Makes it from the old fields if needed."""
    row = _row(conn, clip_id)
    if row is not None:
        return upgrade.load(db.loads(row["document"])), int(row["version"]), float(row["updated_at"])
    clip = dict(conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone())
    doc = migrate.from_clip(clip, _media_for(conn, clip))
    now = db.now()
    conn.execute("INSERT OR IGNORE INTO timelines (clip_id, schema_version, document, version, updated_at) VALUES (?, ?, ?, 1, ?)",
                 (clip_id, doc.schema_version, db.dumps(upgrade.dump(doc)), now))
    row = _row(conn, clip_id)  # another request may have made it first
    return upgrade.load(db.loads(row["document"])), int(row["version"]), float(row["updated_at"])


def save(conn: sqlite3.Connection, clip_id: int, doc: TimelineDoc, base_version: Optional[int]) -> int:
    """Store a new version and mirror it into the old clip fields. Returns the new version number.

    `base_version` is the version the edit started from; None skips the check (the app's own changes)."""
    old, version, _ = load(conn, clip_id)
    if base_version is not None and base_version != version:
        raise Conflict(version)
    now = db.now()
    last = conn.execute("SELECT MAX(created_at) FROM snapshots WHERE clip_id=?", (clip_id,)).fetchone()[0]
    if (last is None or now - last >= SNAPSHOT_EVERY) and upgrade.dump(old) != upgrade.dump(doc):
        snapshot(conn, clip_id, old, "autosave")
    new_version = version + 1
    cur = conn.execute("UPDATE timelines SET document=?, schema_version=?, version=?, updated_at=? WHERE clip_id=? AND version=?",
                       (db.dumps(upgrade.dump(doc)), doc.schema_version, new_version, now, clip_id, version))
    if cur.rowcount != 1:
        raise Conflict(load(conn, clip_id)[1])
    fields = migrate.clip_fields(doc)
    cols = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE clips SET {cols}, updated_at=? WHERE id=?", (*fields.values(), now, clip_id))
    return new_version


def mark(conn: sqlite3.Connection, clip_id: int, doc: TimelineDoc, reason: str) -> Optional[int]:
    """A restore point, unless the newest one already holds exactly this document."""
    last = conn.execute("SELECT document FROM snapshots WHERE clip_id=? ORDER BY created_at DESC, id DESC LIMIT 1", (clip_id,)).fetchone()
    if last and db.loads(last[0], None) == upgrade.dump(doc):
        return None
    return snapshot(conn, clip_id, doc, reason)


def snapshot(conn: sqlite3.Connection, clip_id: int, doc: TimelineDoc, reason: str) -> int:
    cur = conn.execute("INSERT INTO snapshots (clip_id, document, reason, created_at) VALUES (?, ?, ?, ?)",
                       (clip_id, db.dumps(upgrade.dump(doc)), reason, db.now()))
    extra = conn.execute("SELECT id FROM snapshots WHERE clip_id=? ORDER BY (reason='autosave') DESC, created_at ASC",
                         (clip_id,)).fetchall()
    for (sid,) in extra[: max(0, len(extra) - SNAPSHOTS_KEPT)]:
        conn.execute("DELETE FROM snapshots WHERE id=?", (sid,))
    return int(cur.lastrowid)


def restore(conn: sqlite3.Connection, clip_id: int, snapshot_id: int) -> int:
    row = conn.execute("SELECT document FROM snapshots WHERE id=? AND clip_id=?", (snapshot_id, clip_id)).fetchone()
    if row is None:
        raise KeyError(snapshot_id)
    doc = upgrade.load(db.loads(row["document"]))
    current, _, _ = load(conn, clip_id)
    snapshot(conn, clip_id, current, "before restore")
    return save(conn, clip_id, doc, None)


def apply_clip_edit(conn: sqlite3.Connection, clip_id: int) -> None:
    """The old editor changed the clip's fields: carry the change into the document."""
    if _row(conn, clip_id) is None:
        return  # made from the fields the first time it's needed
    clip = dict(conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone())
    doc, version, _ = load(conn, clip_id)
    fresh = migrate.from_clip(clip, _media_for(conn, clip))
    w, h = config.SHAPES[clip["shape"]]
    doc.canvas.width, doc.canvas.height = w, h
    layout = fresh.main().items[0].layout
    items = doc.main().items
    for it in items:
        it.layout = layout.model_copy(deep=True)
    if len(items) == 1:
        items[0].source_in, items[0].source_out = fresh.main().items[0].source_in, fresh.main().items[0].source_out
    capt, new_capt = doc.captions(), fresh.captions()
    if capt is None:
        doc.tracks.append(new_capt)
    else:
        capt.style, capt.word_edits = new_capt.style, new_capt.word_edits
        capt.hidden = False
    save(conn, clip_id, upgrade.load(upgrade.dump(doc)), version)
