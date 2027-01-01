"""Notifications for the desktop app: clips ready, failures and finished exports (later also posts waiting for
approval, published posts and trend alerts).

Anything can add one, the worker included; they're kept in the database so none is lost when the app restarts.
The desktop app takes the new ones (see services/desktop.py) and shows those that arrive while its window isn't
in front. The browser version has nothing to show them, so it doesn't keep any.
"""

from __future__ import annotations

import logging

from backend import config, db

log = logging.getLogger(__name__)

KEEP = 200  # the newest ones; older ones are removed as new ones arrive


def wanted() -> bool:
    """The "Show notifications" setting: on in the desktop app until switched off, off in the browser version
    until switched on (there the page shows them itself, with the browser's permission)."""
    value = db.get_setting("notify_when_done")
    return config.DESKTOP if value is None else bool(value)


def add(kind: str, title: str, body: str = "", link: str = "/") -> None:
    if not config.DESKTOP:
        return
    if not link.startswith("/") or link.startswith("//"):
        raise ValueError("a notification opens a screen of ClipMaker")
    try:
        if not wanted():
            return
        with db.db() as conn:
            conn.execute(
                "INSERT INTO notifications(kind, title, body, link, created_at) VALUES(?, ?, ?, ?, ?)",
                (kind, title[:200], body[:500], link[:200], db.now()),
            )
            conn.execute(
                "DELETE FROM notifications WHERE id <= (SELECT id FROM notifications ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (KEEP,),
            )
    except Exception:  # a notification must never break the work it reports on
        log.exception("couldn't save a notification")


def take_new(limit: int = 5) -> list[dict]:
    """The notifications not yet shown, oldest first, marked as shown."""
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, kind, title, body, link FROM notifications WHERE shown_at IS NULL ORDER BY id LIMIT ?", (limit,)
        )]
        if rows:
            conn.execute(
                f"UPDATE notifications SET shown_at=? WHERE id IN ({','.join('?' * len(rows))})",
                (db.now(), *(r["id"] for r in rows)),
            )
    return rows


def quote(title: str, limit: int = 60) -> str:
    title = " ".join((title or "").split())
    return f"“{title[: limit - 1]}…”" if len(title) > limit else f"“{title}”"
