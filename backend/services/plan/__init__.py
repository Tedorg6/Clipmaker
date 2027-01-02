"""The plan (brief section 9): posts on a calendar, the rules, and the scheduler that sends them at their time.

A planned post is a row of `posts` in the state `planned`, with `planned_at` (UTC seconds) and `plan_tz` (the
time zone it was planned in). Planning never sends anything. The starting Autopilot level is **Ask first** (brief
10.1, the user's choice): about 30 minutes before each post ClipMaker asks (a notification that opens
/approve/{id}), and a post is only ever sent once the user has said yes. If nobody answers, it waits.

The scheduler (`tick`, run by the worker's posting lane every few seconds with the wall clock in UTC):

1. asks about posts coming up in the next 30 minutes (once each);
2. reminds about TikTok posts at their time (TikTok is always posted by hand);
3. hands approved posts to YouTube or Facebook early, when they can publish by themselves at the planned time
   (YouTube publishAt for public posts, Facebook's scheduled publishing), so a sleeping computer doesn't matter;
4. sends approved posts whose time has come, one per platform at a time, through the same path as Post now
   (posting.queue: pre-flight again, then the worker lane with its idempotency rules).

The catch-up rule: a post less than 2 hours late when ClipMaker sees it is sent then; a later one moves to the next
free slot, and the user is told. Sending is also never allowed to break a rule (quiet hours, the gap, posts a day),
so a backlog can't go out in a burst: each late post gets its own slot. A post ClipMaker moves by itself has to be
approved again; one the user moves keeps its approval.

Posts sent from the plan need the project's rights set to "mine" or "licensed" (brief 10.2; the safer reading of
Ask first, which is an Autopilot level): pre-flight treats an unset rights switch as a failing check for them.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from backend import db
from backend.services import notify, platforms, posting
from backend.services.plan import clock, rules, slots
from backend.services.posting import store
from backend.services.posting import PostError

log = logging.getLogger(__name__)

CATCH_UP = 2 * 3600.0  # a post later than this when ClipMaker sees it moves to the next free slot
ASK_BEFORE = 30 * 60.0  # Ask first: the notification about 30 minutes before
# Handing a post to the platform early: at least this far ahead (the upload takes a few minutes, and Facebook wants
# the time at least 10 minutes away when the upload finishes), and for Facebook at most 29 days ahead.
HAND_OVER_LEAD = {"youtube": 20 * 60.0, "facebook": 30 * 60.0}
HAND_OVER_MAX = {"facebook": 29 * 86400.0 - 3600.0}
WAIT_FOR_FILE = 20 * 60.0  # at its time, how long a post waits for its file to be made before it fails
RETRY_HAND_OVER = 600.0

# Posts that count for the rules (gap, posts a day), with the time each counts at.
COUNTED = ("planned",) + store.IN_FLIGHT + store.OUT_THERE

_tried: dict[int, float] = {}  # post id -> when handing it over last failed its checks
_tick_lock = threading.Lock()


def name(pid: str) -> str:
    return platforms.name(pid)


def company(pid: str) -> str:
    """Who publishes it: "YouTube", not "YouTube Shorts"."""
    return {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook", "tiktok": "TikTok"}[pid]


def _counts_at(row, now: float) -> Optional[float]:
    if row["state"] in ("planned", "scheduled"):
        return row["planned_at"]
    if row["state"] in store.IN_FLIGHT and not (row["posted_at"] or row["started_at"]):
        return now  # waiting for the worker: it goes out about now
    return row["posted_at"] or row["started_at"] or row["planned_at"]


def others(conn, pid: str, exclude: Optional[int] = None, since: Optional[float] = None) -> list[float]:
    """When the platform's other posts go (or went) out: planned, on their way or out there."""
    marks = ",".join("?" for _ in COUNTED)
    rows = conn.execute(
        f"SELECT id, state, planned_at, started_at, posted_at FROM posts WHERE platform=? AND state IN ({marks})"
        " AND id != ?", (pid, *COUNTED, exclude or -1)).fetchall()
    now = since if since is not None else clock.now()
    times = [t for t in (_counts_at(r, now) for r in rows) if t is not None]
    return [t for t in times if t >= now - 3 * 86400]


def _when(ts: float) -> str:
    return slots.when_words(ts, rules.tz(), rules.clock_12h())


def _title(conn, post: dict) -> str:
    row = conn.execute("SELECT title, rank FROM clips WHERE id=?", (post["clip_id"],)).fetchone() if post["clip_id"] else None
    return (row["title"] or f"Clip {row['rank']}") if row else "A clip"


def _get(conn, post_id: int) -> dict:
    post = store.get(conn, post_id)
    if post is None:
        raise PostError("not_found", "That post doesn't exist.", 404)
    return post


def pick(conn, pid: str, post_id: Optional[int], day: Optional[str], at: Optional[str], now: float) -> tuple[float, Optional[str]]:
    """The time for a post: the local day and time asked for (checked against the rules), the next free time on
    that day, or the next free slot. Returns (UTC seconds, a note when the time had to change)."""
    tz = rules.tz()
    r = rules.get(pid, conn)
    taken = others(conn, pid, exclude=post_id, since=now)
    h12 = rules.clock_12h()
    if day:
        try:
            the_day = date.fromisoformat(day)
        except ValueError:
            raise PostError("plan_rule", "That isn't a date.", 422) from None
        if at:
            try:
                ts, note = slots.to_utc(the_day, at, tz)
            except ValueError:
                raise PostError("plan_rule", "That isn't a time.", 422) from None
            if ts < now + 60:
                raise PostError("plan_rule", "That time has already passed. Pick a time from now on.")
            problem = slots.problem(r, ts, tz, taken, name(pid), h12)
            if problem:
                raise PostError("plan_rule", problem)
            return ts, note
        ts = slots.next_free(r, tz, now, taken, name(pid), on_day=the_day)
        if ts is None:
            raise PostError("plan_rule", f"No time on {slots.day_words(the_day)} fits the rules for {name(pid)}. Pick another "
                            "day, or change the rules.")
        return ts, None
    ts = slots.next_free(r, tz, now, taken, name(pid))
    if ts is None:
        raise PostError("plan_rule", f"No time in the next {slots.HORIZON_DAYS} days fits the rules for {name(pid)}. Change the rules.")
    return ts, None


def next_slot(pid: str, post_id: Optional[int] = None) -> float:
    with db.db() as conn:
        return pick(conn, pid, post_id, None, None, clock.now())[0]


# --- planning, moving, approving -------------------------------------------------------------------------------------

def plan(clip_id: int, pid: str, day: Optional[str] = None, at: Optional[str] = None) -> tuple[dict, Optional[str]]:
    """Put a clip on the plan for a platform (the Ready tray, or Add to plan in the Post panel). Nothing is sent."""
    post = posting.open_post(clip_id, pid)  # the draft, with its file asked for
    if post["state"] == "planned":
        raise PostError("conflict", f"It's already planned for {_when(post['planned_at'])}. Move it on the plan instead.")
    if post["state"] not in ("draft", "failed"):
        raise PostError("already_posted", f"This clip is already out there (or on its way) on {name(pid)}.")
    now = clock.now()
    with db.db() as conn:
        ts, note = pick(conn, pid, post["id"], day, at, now)
        try:
            moved = store.move(conn, post["id"], "planned", ("draft", "failed"), planned_at=ts, plan_tz=rules.zone_name()[0],
                               approved_at=None, asked_at=None, plan_note=None, error=None, message="")
        except sqlite3.IntegrityError:
            raise PostError("already_posted", f"This clip, or the same video, is already planned or posted on {name(pid)}.") from None
        if not moved:
            raise PostError("conflict", "This post changed meanwhile. Try again.")
        return store.get(conn, post["id"]), note


def move(post_id: int, day: str, at: Optional[str] = None) -> tuple[dict, Optional[str]]:
    """The user moves a planned post (dragging it, or Move…). It keeps its approval: the user chose the time."""
    with db.db() as conn:
        post = _get(conn, post_id)
        if post["state"] == "scheduled":
            raise PostError("conflict", f"It's already with {name(post['platform'])}, which publishes it by itself. Change "
                            f"its time in {studio(post['platform'])}.")
        if post["state"] != "planned":
            raise PostError("conflict", "Only planned posts can be moved.")
        ts, note = pick(conn, post["platform"], post_id, day, at, clock.now())
        store.update(conn, post_id, planned_at=ts, plan_tz=rules.zone_name()[0], asked_at=None, plan_note=None)
        _tried.pop(post_id, None)
        return store.get(conn, post_id), note


def unplan(post_id: int) -> dict:
    """Take it off the plan: back to a draft in the Post panel."""
    with db.db() as conn:
        _get(conn, post_id)
        if not store.move(conn, post_id, "draft", ("planned",), planned_at=None, plan_tz=None, approved_at=None,
                          asked_at=None, plan_note=None, message=""):
            raise PostError("conflict", "Only planned posts can be taken off the plan.")
        return store.get(conn, post_id)


def approve(post_id: int) -> tuple[dict, Optional[str]]:
    """Ask first: the user says yes. The checks must pass (rights included). A post more than 2 hours late moves to
    the next free slot first (it keeps this approval, and the answer says where it went)."""
    with db.db() as conn:
        post = _get(conn, post_id)
    pid = post["platform"]
    if pid in posting.MANUAL:
        raise PostError("conflict", "TikTok posts need no OK: you post them yourself, and ClipMaker reminds you at the time.")
    if post["state"] != "planned":
        raise PostError("conflict", "Only planned posts can be approved.")
    posting.open_post(post["clip_id"], pid)  # the file made again if the clip changed since it was planned
    result = posting.run_checks(post_id)
    if any(c["state"] == "fail" for c in result["checks"]):  # still being made or measured is fine: checked again at its time
        raise PostError("post_blocked", "Some checks need attention first.", 409, result["checks"])
    now = clock.now()
    note = None
    with db.db() as conn:
        post = _get(conn, post_id)
        if post["planned_at"] < now - CATCH_UP:
            ts, _ = pick(conn, pid, post_id, None, None, now)
            note = f"It was more than 2 hours late, so it moved to {_when(ts)}."
            store.update(conn, post_id, planned_at=ts, plan_tz=rules.zone_name()[0])
        if not store.move(conn, post_id, "planned", ("planned",), approved_at=now, plan_note=None, message=""):
            raise PostError("conflict", "This post changed meanwhile. Try again.")
    _tried.pop(post_id, None)
    tick(now, only=post_id)
    with db.db() as conn:
        return store.get(conn, post_id), note


def skip(post_id: int) -> dict:
    with db.db() as conn:
        post = _get(conn, post_id)
        if not store.move(conn, post_id, "skipped", ("planned",), message="Skipped."):
            raise PostError("conflict", "Only planned posts can be skipped.")
    from backend.services import learning

    learning.record_safely(post["clip_id"], "skipped")
    with db.db() as conn:
        return store.get(conn, post_id)


def studio(pid: str) -> str:
    return {"youtube": "YouTube Studio", "facebook": "Meta Business Suite"}.get(pid, name(pid))


# --- the scheduler ----------------------------------------------------------------------------------------------------

def tick(now: float, only: Optional[int] = None) -> None:
    """One pass of the scheduler. Safe to run often; each step changes a post only from the state it expects."""
    if not _tick_lock.acquire(timeout=30):
        return
    try:
        for step in (_ask, _remind, _hand_over, _due):
            try:
                step(now, only)
            except Exception:
                log.exception("plan step %s failed", step.__name__)
    finally:
        _tick_lock.release()


def _planned(conn, where: str, args: tuple, only: Optional[int]) -> list[dict]:
    extra = " AND id=?" if only else ""
    return [store._out(r) for r in conn.execute(
        f"SELECT * FROM posts WHERE state='planned' AND {where}{extra} ORDER BY planned_at, id",
        (*args, *((only,) if only else ())))]


def _claim_ask(conn, post_id: int, now: float, message: Optional[str] = None) -> bool:
    """Mark a post as asked about (or reminded) once, even with the web server and the worker both running."""
    cur = conn.execute("UPDATE posts SET asked_at=?, message=COALESCE(?, message), updated_at=? WHERE id=? AND"
                       " state='planned' AND asked_at IS NULL", (now, message, db.now(), post_id))
    return cur.rowcount == 1


def _ask(now: float, only: Optional[int]) -> None:
    with db.db() as conn:
        posts = _planned(conn, "platform != 'tiktok' AND approved_at IS NULL AND asked_at IS NULL AND planned_at <= ?",
                         (now + ASK_BEFORE,), only)
        for p in posts:
            if not _claim_ask(conn, p["id"], now):
                continue
            title = _title(conn, p)
            notify.add("approval", f"Post to {name(p['platform'])} at {_when(p['planned_at'])}?",
                       f"{notify.quote(title)}: approve it, change it or skip it. It won't go out without your OK.",
                       f"/approve/{p['id']}")


def _remind(now: float, only: Optional[int]) -> None:
    with db.db() as conn:
        posts = _planned(conn, "platform = 'tiktok' AND asked_at IS NULL AND planned_at <= ?", (now,), only)
    for p in posts:
        if now - p["planned_at"] > CATCH_UP:
            _move_late(p, now, "ClipMaker wasn't running at its time")
            continue
        with db.db() as conn:
            if not _claim_ask(conn, p["id"], now, "Your turn: post it on TikTok, then press \"I posted it\"."):
                continue
            title = _title(conn, p)
        notify.add("reminder", "Time to post on TikTok", f"{notify.quote(title)}: ClipMaker has the video and caption "
                   "ready. Post it on TikTok, then press \"I posted it\".", f"/clip/{p['clip_id']}/post/tiktok")


def _hand_over(now: float, only: Optional[int]) -> None:
    """Approved posts YouTube or Facebook can publish by themselves at the planned time: upload them now."""
    with db.db() as conn:
        posts = _planned(conn, "platform IN ('youtube','facebook') AND approved_at IS NOT NULL AND planned_at > ?",
                         (now,), only)
    for p in posts:
        pid = p["platform"]
        ahead = p["planned_at"] - now
        if ahead < HAND_OVER_LEAD[pid] or ahead > HAND_OVER_MAX.get(pid, float("inf")):
            continue
        if pid == "youtube" and (p["options"] or {}).get("privacy", "public") != "public":
            continue  # publishAt makes a video public, so it's only used for public posts
        if now - _tried.get(p["id"], -1e12) < RETRY_HAND_OVER:
            continue
        try:
            if posting.route(pid)["how"] != "auto":
                _tried[p["id"]] = now
                continue
            posting.open_post(p["clip_id"], pid)
            result = posting.run_checks(p["id"])
            if not result["ready"]:
                _tried[p["id"]] = now  # tried again later; at its time, a failing check is reported
                continue
            posting.queue(p["id"], publish_at=p["planned_at"], from_states=("planned",), result=result)
            log.info("handed post %s to %s to publish at its time", p["id"], pid)
        except PostError:
            _tried[p["id"]] = now
        except Exception:
            _tried[p["id"]] = now
            log.exception("handing post %s over failed", p["id"])


def _due(now: float, only: Optional[int]) -> None:
    with db.db() as conn:
        posts = _planned(conn, "platform != 'tiktok' AND approved_at IS NOT NULL AND planned_at <= ?", (now,), only)
    started: set[str] = set()
    # Posts less than 2 hours late go first; the later ones then move to free slots after them.
    too_late = [p for p in posts if now - p["planned_at"] > CATCH_UP]
    for p in [p for p in posts if p not in too_late]:
        pid = p["platform"]
        late = now - p["planned_at"]
        with db.db() as conn:
            r = rules.get(pid, conn)
            taken = others(conn, pid, exclude=p["id"], since=now)
            busy = conn.execute(f"SELECT COUNT(*) FROM posts WHERE platform=? AND state IN ({','.join('?' * len(store.IN_FLIGHT))})",
                                (pid, *store.IN_FLIGHT)).fetchone()[0]
        problem = slots.problem(r, now, rules.tz(), taken, name(pid)) if late > 90 else None
        if pid in started or busy or problem:
            _move_late(p, now, "sending it late would have broken the plan's rules" if problem or pid in started
                       else f"another post was still going to {name(pid)}")
            continue
        try:
            posting.open_post(p["clip_id"], pid)
            result = posting.run_checks(p["id"])
            if not result["ready"] and result["waiting"] and late < WAIT_FOR_FILE and not any(
                    c["state"] == "fail" for c in result["checks"]):
                continue  # the file is still being made: try again in a moment
            posting.queue(p["id"], from_states=("planned",), result=result)
            started.add(pid)
        except PostError as exc:
            failing = [c["title"] for c in exc.checks if c.get("state") == "fail"]
            said = exc.friendly.message + (f" ({', '.join(failing)})" if failing else "")
            with db.db() as conn:
                failed = store.move(conn, p["id"], "failed", ("planned",), message=f"At its time, it couldn't go out: {said}",
                                    error={"code": exc.code, "reconnect": exc.code == "account_setup"})
                title = _title(conn, p)
            if failed:
                notify.add("failed", f"A planned post to {name(pid)} didn't go out", f"{notify.quote(title)}: {said}",
                           f"/clip/{p['clip_id']}/post/{pid}")
        except Exception:
            log.exception("sending planned post %s failed", p["id"])
    for p in too_late:
        _move_late(p, now, "ClipMaker wasn't running at its time")


def _move_late(post: dict, now: float, why: str) -> None:
    """The catch-up rule: move a post to the next free slot, ask again, and say so."""
    pid = post["platform"]
    with db.db() as conn:
        try:
            ts, _ = pick(conn, pid, post["id"], None, None, now)
        except PostError as exc:
            store.move(conn, post["id"], "failed", ("planned",), message=exc.friendly.message)
            return
        note = f"Moved from {_when(post['planned_at'])} to {_when(ts)}: {why}."
        if not store.move(conn, post["id"], "planned", ("planned",), planned_at=ts, approved_at=None, asked_at=None,
                          plan_note=note, message=""):
            return
        title = _title(conn, post)
    _tried.pop(post["id"], None)
    again = "" if pid in posting.MANUAL else " It needs your OK again."
    notify.add("plan", f"A planned post to {name(pid)} moved", f"{notify.quote(title)}: {note}{again}", "/plan")


# --- export all planned ------------------------------------------------------------------------------------------------

def export_planned(start: date, days: int) -> dict:
    """Packs for everything planned in the days shown (brief 8.3, "Export all planned")."""
    tz = rules.tz()
    lo = slots.to_utc(start, "00:00", tz)[0]
    hi = slots.to_utc(start + timedelta(days=days), "00:00", tz)[0]
    with db.db() as conn:
        posts = [store._out(r) for r in conn.execute(
            "SELECT * FROM posts WHERE state='planned' AND planned_at >= ? AND planned_at < ? ORDER BY planned_at",
            (lo, hi))]
    made: list[dict] = []
    waiting: list[dict] = []
    for p in posts:
        posting.open_post(p["clip_id"], p["platform"])
        try:
            folder: Path = posting.make_pack(p["id"])
            made.append({"post_id": p["id"], "folder": str(folder), "zip": str(folder) + ".zip"})
        except PostError as exc:
            waiting.append({"post_id": p["id"], "why": exc.friendly.message})
    return {"made": made, "waiting": waiting}


# --- words for the page ----------------------------------------------------------------------------------------------

def needs_ok(post: dict) -> bool:
    """Ask first: a planned post that is waiting for the user's yes (it's within the asking window, or past)."""
    return (post["state"] == "planned" and post["platform"] not in posting.MANUAL and not post.get("approved_at")
            and bool(post.get("planned_at")) and post["planned_at"] - ASK_BEFORE <= clock.now())


def at_its_time(post: dict) -> str:
    pid = post["platform"]
    if pid in posting.MANUAL:
        return "At its time ClipMaker reminds you to post it on TikTok yourself."
    if post["state"] == "scheduled":
        return f"With {company(pid)}: it publishes it by itself at its time. To change or cancel it, use {studio(pid)}."
    native = pid in HAND_OVER_LEAD and (pid != "youtube" or (post.get("options") or {}).get("privacy", "public") == "public")
    if post.get("approved_at"):
        if native:
            return (f"Approved. ClipMaker hands it to {company(pid)} ahead of time, which then publishes it by itself at "
                    "its time, even if your computer is off.")
        return "Approved. ClipMaker sends it at its time; it needs to be running then."
    if native:
        return (f"It goes out only once you approve it. Then {company(pid)} can publish it by itself at its time, even if "
                "your computer is off.")
    return ("It goes out only once you approve it. Instagram can't schedule posts for apps, so ClipMaker needs to be "
            "running at its time." if pid == "instagram" else "It goes out only once you approve it, at its time.")
