"""Posting (brief sections 8 and 16): the Post panel's posts, pre-flight, fixes, Post now, the worker's posting lane
and the checks that find out whether an unclear post went out.

The safety rules, in the order they apply:
1. Pre-flight must pass (problems block; warnings don't), and the same clip, the same file, a video that looks the
   same or one with the same words is never sent to a platform it's already on (or on its way to). The database
   enforces the first two as well (unique indexes on live posts).
2. Post now saves the post as `queued` with everything that will be sent; the worker saves `publishing` before
   calling the platform.
3. An answer that might mean it went out makes the post `unknown`. The platform is then asked (status, recent posts)
   until it's clear. Only a confirmed "not posted" makes it `failed`, and only then can it be sent again, by hand.
4. An unexpected error pauses that platform's Autopilot and says so on its card.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from backend import db
from backend.errors import ClipMakerError
from backend.services import platforms
from backend.services.posting import media, preflight, store
from backend.services.posting.base import NotPosted, Outcome, Publisher, Unclear

log = logging.getLogger(__name__)

MANUAL = {"tiktok": "https://www.tiktok.com/tiktokstudio/upload"}
UPLOADS_COVER = {"youtube"}
CHECK_FIRST = 20.0  # seconds before an unclear post is first checked
SCHEDULED_LOOK = 300.0  # how long after a platform-scheduled time ClipMaker first checks that it went out
GIVE_UP_AFTER = 24 * 3600.0  # after this the panel asks you to look yourself


def publishers() -> dict[str, Publisher]:
    from backend.services.posting.meta import FACEBOOK, INSTAGRAM
    from backend.services.posting.youtube import PUBLISHER as YOUTUBE

    return {"youtube": YOUTUBE, "instagram": INSTAGRAM, "facebook": FACEBOOK}


class PostError(ClipMakerError):
    def __init__(self, code: str, message: str, status: int = 409, checks: Optional[list[dict]] = None):
        super().__init__(code, "", message)
        self.status = status
        self.checks = checks or []


# --- how posting works for a platform ------------------------------------------------------------------------------

def route(pid: str) -> dict:
    """{how: auto | manual | off, words, connected} for the Post panel's tab."""
    from backend.services.accounts import core

    rec = core.record(pid)
    connected = rec["status"] == "connected"
    if pid in MANUAL:
        return {"how": "manual", "connected": connected, "account": rec["account_name"],
                "words": "TikTok only lets audited apps post, so you finish this one: ClipMaker gets the video and "
                         "caption ready and opens TikTok's upload page."}
    if rec["status"] == "off":
        return {"how": "off", "connected": False, "account": "", "words": f"Connect {platforms.name(pid)} on the "
                "Accounts page to post from here. You can still export a pack and upload it yourself."}
    if rec["status"] == "reconnect":
        return {"how": "off", "connected": False, "account": rec["account_name"],
                "words": rec["problem"] or f"Reconnect {platforms.name(pid)} on the Accounts page first."}
    how, words = publishers()[pid].route(rec)
    return {"how": how, "connected": True, "account": rec["account_name"], "words": words}


def default_options(pid: str) -> dict:
    return {"privacy": "public", "disclosures": {k: False for k, _ in preflight.DISCLOSURES[pid]},
            "disclosures_confirmed": False, "share_to_feed": True, "comments": True, "cover_at": None,
            "cover_text": "", "playlist": None, "fixes": []}


# --- the post being set up ---------------------------------------------------------------------------------------

def open_post(clip_id: int, pid: str) -> dict:
    """The clip's post for this platform: the one out there or on its way, or the draft (made now if needed), with
    its file asked for."""
    from backend.api.common import get_clip_row
    from backend.timeline import store as timeline

    with db.db() as conn:
        clip = get_clip_row(conn, clip_id)
        post = store.latest(conn, clip_id, pid)
        if post is None:
            post = store.create(conn, clip, pid, default_options(pid))
        if post["state"] not in store.EDITABLE:
            return post
        doc, _v, _t = timeline.load(conn, clip_id)
        key, _ = media.recipe(doc, pid)
        row = conn.execute("SELECT * FROM exports WHERE id=?", (post["export_id"],)).fetchone() if post["export_id"] else None
        usable = row is not None and row["status"] in ("queued", "running", "done") and (
            row["status"] != "done" or (row["path"] and Path(row["path"]).exists()))
        same = row is not None and (db.loads(row["params"], {}).get("recipe") == key or
                                    (row["kind"] == "export" and media.recipe(doc, None)[0] == key and
                                     row["document"] == doc.model_dump_json(by_alias=True)))
        if not (usable and same):
            export_id = media.request_file(conn, clip_id, doc, pid)
            opts = dict(post["options"])
            opts["fixes"] = []
            store.update(conn, post["id"], export_id=export_id, file_path=None, file_hash=None, frame_hash=None,
                         checks=None, options=opts, words=media.words_of(conn, clip, doc))
            post = store.get(conn, post["id"])
        elif post["words"] is None:
            store.update(conn, post["id"], words=media.words_of(conn, clip, doc))
            post = store.get(conn, post["id"])
        return post


def set_options(post_id: int, changes: dict) -> dict:
    with db.db() as conn:
        post = store.get(conn, post_id)
        if post is None:
            raise PostError("not_found", "That post doesn't exist.", 404)
        if post["state"] not in store.EDITABLE:
            raise PostError("conflict", "This post has already been sent; it can't be changed here.")
        opts = {**post["options"]}
        for k, v in changes.items():
            if k == "disclosures":
                opts["disclosures"] = {key: bool((v or {}).get(key, False)) for key, _ in preflight.DISCLOSURES[post["platform"]]}
            elif k in ("privacy", "share_to_feed", "comments", "cover_at", "cover_text", "playlist", "disclosures_confirmed"):
                opts[k] = v
        cover_changed = any(k in changes for k in ("cover_at", "cover_text"))
        store.update(conn, post_id, options=opts, **({"remote": {**post["remote"], "cover_export": None}} if cover_changed else {}))
        return store.get(conn, post_id)


def file_of(conn, post: dict) -> dict:
    """The platform file's state: {status: making | ready | failed | fixing, progress, path, error}."""
    if post.get("file_path") and Path(post["file_path"]).exists():
        fixing = _fixing.get(post["id"])
        if fixing:
            return {"status": "fixing", "progress": fixing["progress"], "path": None, "error": None}
        return {"status": "ready", "progress": 1.0, "path": post["file_path"], "error": None}
    fixing = _fixing.get(post["id"])
    if fixing:
        return {"status": "fixing", "progress": fixing["progress"], "path": None, "error": None}
    row = conn.execute("SELECT * FROM exports WHERE id=?", (post["export_id"],)).fetchone() if post["export_id"] else None
    if row is None:
        return {"status": "failed", "progress": 0.0, "path": None, "error": "The file wasn't made. Open the post again."}
    if row["status"] == "done" and row["path"] and Path(row["path"]).exists():
        store.update(conn, post["id"], file_path=row["path"])
        post["file_path"] = row["path"]
        return {"status": "ready", "progress": 1.0, "path": row["path"], "error": None}
    if row["status"] in ("failed", "cancelled") or row["status"] == "done":
        err = db.loads(row["error"], {}) or {}
        return {"status": "failed", "progress": 0.0, "path": None, "error": err.get("message") or "The file couldn't be made."}
    return {"status": "making", "progress": float(row["progress"] or 0), "path": None, "error": None}


# --- measuring and checks ------------------------------------------------------------------------------------------

_measuring: dict[int, threading.Thread] = {}
_fixing: dict[int, dict] = {}
_lock = threading.Lock()


def _measure(post_id: int, path: str) -> None:
    try:
        m = media.measure(Path(path))
        with db.db() as conn:
            post = store.get(conn, post_id)
            if post and post["file_path"] == path:
                store.update(conn, post_id, checks={"measured": asdict(m), "for": path,
                                                    "mtime": Path(path).stat().st_mtime},
                             file_hash=m.file_hash, frame_hash=m.frame_hash)
    except Exception:
        log.exception("couldn't measure the file for post %s", post_id)
        with db.db() as conn:
            store.update(conn, post_id, checks={"error": "The file couldn't be read.", "for": path})
    finally:
        with _lock:
            _measuring.pop(post_id, None)


def measured(post: dict) -> Optional[media.Measured]:
    c = post.get("checks") or {}
    path = post.get("file_path")
    if not path or c.get("for") != path or "measured" not in c:
        return None
    try:
        if abs(Path(path).stat().st_mtime - float(c.get("mtime") or 0)) > 0.01:
            return None
    except OSError:
        return None
    return media.Measured(**c["measured"])


def run_checks(post_id: int) -> dict:
    """Pre-flight for one post: {checks, ready, waiting, file}. Starts measuring the file if that's needed."""
    from backend.api.common import get_clip_row, get_project_row
    from backend.timeline import store as timeline

    with db.db() as conn:
        post = store.get(conn, post_id)
        if post is None:
            raise PostError("not_found", "That post doesn't exist.", 404)
        pid = post["platform"]
        f = file_of(conn, post)
        out: list[preflight.Check] = []
        clip = get_clip_row(conn, post["clip_id"]) if post["clip_id"] else None
        project = get_project_row(conn, post["project_id"]) if post["project_id"] else None
        name = platforms.name(pid)
        if f["status"] == "making":
            out.append(preflight.Check("file", "The file", "wait", f"Making the file for {name}… {round(f['progress'] * 100)}%"))
        elif f["status"] == "fixing":
            out.append(preflight.Check("file", "The file", "wait", f"Fixing the file… {round(f['progress'] * 100)}%"))
        elif f["status"] == "failed":
            out.append(preflight.Check("file", "The file", "fail", f["error"] or "The file couldn't be made."))
        else:
            m = measured(post)
            if m is None and (post.get("checks") or {}).get("error") and (post.get("checks") or {}).get("for") == post["file_path"]:
                out.append(preflight.Check("file", "The file", "fail", post["checks"]["error"]))
            elif m is None:
                with _lock:
                    if post_id not in _measuring:
                        t = threading.Thread(target=_measure, args=(post_id, post["file_path"]), name=f"measure-{post_id}",
                                             daemon=True)
                        _measuring[post_id] = t
                        t.start()
                out.append(preflight.Check("file", "The file", "wait", "Checking the file…"))
            else:
                out += preflight.file_checks(pid, m)
        if clip is not None:
            doc, _v, _t = timeline.load(conn, clip["id"])
            out += preflight.edit_checks(doc)
        out += preflight.text_checks(pid, preflight.text_of(conn, post["clip_id"], pid) if post["clip_id"] else None)
        out.append(preflight.rights_check(project["rights"] if project else "unset",
                                          required=post["state"] == "planned" and pid not in MANUAL))
        dup = preflight.duplicates(conn, post, post.get("file_hash"), post.get("frame_hash"), post.get("words") or "")
        out.append(dup or preflight.Check("duplicate", "Not posted before", "ok", f"Not on {name} yet."))
        out.append(preflight.disclosure_check(pid, post["options"]))
        if pid not in MANUAL:
            out.append(preflight.posts_left(conn, pid))
        checks = preflight.as_dicts(out)
        waiting = any(c["state"] == "wait" for c in checks)
        return {"checks": checks, "ready": not preflight.blocking(checks), "waiting": waiting, "file": f}


# --- fixes ---------------------------------------------------------------------------------------------------------

FILE_FIXES = set(media.FIXES)
TEXT_FIXES = {"title", "caption", "hashtags"}


def fix(post_id: int, what: str) -> dict:
    with db.db() as conn:
        post = store.get(conn, post_id)
        if post is None:
            raise PostError("not_found", "That post doesn't exist.", 404)
        if post["state"] not in store.EDITABLE:
            raise PostError("conflict", "This post has already been sent.")
    if what in TEXT_FIXES:
        _fix_text(post, what)
    elif what == "safe_area":
        _fix_safe_area(post)
    elif what in FILE_FIXES:
        _fix_file(post, what)
    else:
        raise PostError("unexpected", "ClipMaker can't fix that by itself.", 422)
    return run_checks(post_id)


def _fix_text(post: dict, what: str) -> None:
    from backend.api.post_text import _save
    from backend.pipeline import post_text

    pid = post["platform"]
    with db.db() as conn:
        row = conn.execute("SELECT * FROM post_texts WHERE clip_id=? AND platform=?", (post["clip_id"], pid)).fetchone()
        if row is None:
            return
        tags = db.loads(row["hashtags"], [])
        if what == "title":
            lim = platforms.text_limit(pid, "title")
            title = row["title"].replace("<", "").replace(">", "")
            _save(conn, post["clip_id"], pid, title=post_text.fit(title, lim["value"], lim.get("count", "chars")))
        elif what == "hashtags":
            most, _ = platforms.hashtag_room(pid)
            _save(conn, post["clip_id"], pid, hashtags=tags[:most] if most is not None else tags)
        else:
            lim = platforms.text_limit(pid, "caption")
            caption = row["caption"]
            if pid == "youtube":
                caption = caption.replace("<", "").replace(">", "")
            room = post_text.caption_room(pid, tags)
            if room < 20 and tags:  # the hashtags alone nearly fill it: keep fewer
                most = max(0, len(tags) // 2)
                tags = tags[:most]
                _save(conn, post["clip_id"], pid, hashtags=tags)
                room = post_text.caption_room(pid, tags)
            _save(conn, post["clip_id"], pid, caption=post_text.fit(caption, max(0, room), lim.get("count", "chars")))


def _fix_safe_area(post: dict) -> None:
    from backend.timeline import store as timeline
    from backend.timeline.document import CaptionsTrack, OverlayTrack, TextItem

    safe = platforms.load()["safe_area"]
    top, bottom, left, right = safe["top"], 1 - safe["bottom"], safe["left"], 1 - safe["right"]
    with db.db() as conn:
        doc, version, _t = timeline.load(conn, post["clip_id"])
        out = doc.model_copy(deep=True)
        for t in out.tracks:
            if isinstance(t, CaptionsTrack) and t.style.y is not None and t.style.y > bottom:
                t.style.y = round(bottom, 4)
            if isinstance(t, OverlayTrack) and t.id != "watermark-track":
                for it in t.items:
                    if isinstance(it, TextItem):
                        it.transform.x = round(min(max(it.transform.x, left), right), 4)
                        it.transform.y = round(min(max(it.transform.y, top), bottom), 4)
        timeline.save(conn, post["clip_id"], out, version)
    open_post(post["clip_id"], post["platform"])  # the edit changed, so the file is made again


def _fix_file(post: dict, what: str) -> None:
    with _lock:
        if post["id"] in _fixing:
            return
        _fixing[post["id"]] = {"progress": 0.0}
    fixes = set(post["options"].get("fixes") or []) | {what}

    def work() -> None:
        try:
            with db.db() as conn:
                row = conn.execute("SELECT path FROM exports WHERE id=?", (post["export_id"],)).fetchone()
            src = Path(row["path"])
            m = media.measure(src)
            dst = src.with_name(f"post-{post['id']}-{post['platform']}-fixed.mp4")

            def on(f: float) -> None:
                _fixing[post["id"]]["progress"] = f

            media.fix_file(src, dst, fixes, platforms.platform(post["platform"]).get("video", {}), m, on_progress=on)
            with db.db() as conn:
                opts = {**store.get(conn, post["id"])["options"], "fixes": sorted(fixes)}
                store.update(conn, post["id"], file_path=str(dst), checks=None, file_hash=None, frame_hash=None, options=opts)
        except Exception:
            log.exception("couldn't fix the file for post %s", post["id"])
            with db.db() as conn:
                store.update(conn, post["id"], message="The file couldn't be fixed. Change it in the editor instead.")
        finally:
            with _lock:
                _fixing.pop(post["id"], None)

    threading.Thread(target=work, name=f"fix-{post['id']}", daemon=True).start()


# --- the cover -----------------------------------------------------------------------------------------------------

def cover_state(conn, post: dict) -> dict:
    """The cover picture: {status: none | making | ready | failed, path}. Only made when a frame or text is chosen."""
    o = post["options"]
    if o.get("cover_at") is None and not (o.get("cover_text") or "").strip():
        return {"status": "none", "path": None}
    eid = (post.get("remote") or {}).get("cover_export")
    row = conn.execute("SELECT * FROM exports WHERE id=?", (eid,)).fetchone() if eid else None
    if row is None or row["status"] in ("failed", "cancelled"):
        from backend.timeline import store as timeline

        doc, _v, _t = timeline.load(conn, post["clip_id"])
        from backend.pipeline import exports

        _key, params = media.recipe(doc, post["platform"])
        params.update({"t": float(o.get("cover_at") or 0.0)})
        if (o.get("cover_text") or "").strip():
            params["title"] = o["cover_text"].strip()[:120]
        eid = exports.request(conn, post["clip_id"], "post_cover", doc, params=params)
        store.update(conn, post["id"], remote={**(post.get("remote") or {}), "cover_export": eid})
        return {"status": "making", "path": None}
    if row["status"] == "done" and row["path"] and Path(row["path"]).exists():
        return {"status": "ready", "path": row["path"]}
    return {"status": "making", "path": None}


# --- Post now ------------------------------------------------------------------------------------------------------

def post_now(post_id: int) -> dict:
    """Check everything again and hand the post to the worker. Nothing is sent from here."""
    return queue(post_id)


def queue(post_id: int, *, publish_at: Optional[float] = None, from_states: tuple[str, ...] = store.EDITABLE,
          result: Optional[dict] = None) -> dict:
    """Post now, or the plan's scheduler at a post's time: run the checks again, save exactly what will be sent and
    move the post to `queued` for the worker. With `publish_at` the platform is asked to publish it by itself at
    that time (YouTube publishAt, Facebook's scheduled publishing)."""
    result = result or run_checks(post_id)
    with db.db() as conn:
        post = store.get(conn, post_id)
        pid = post["platform"]
        if pid in MANUAL:
            raise PostError("conflict", "TikTok posts are finished in TikTok: use Get it ready.", 422)
        r = route(pid)
        if r["how"] == "off":
            raise PostError("account_setup", r["words"], 409)
        if post["state"] not in from_states:
            if post["state"] in store.OUT_THERE + store.IN_FLIGHT:
                raise PostError("already_posted", "This post has already been sent.")
            raise PostError("conflict", "This post isn't waiting to be sent.")
        if not result["ready"]:
            raise PostError("post_blocked", "Some checks need attention first.", 409, result["checks"])
        # Only YouTube takes a cover picture; Instagram takes a frame of the video (cover_at), Facebook its own.
        cover = cover_state(conn, post) if pid in UPLOADS_COVER else {"status": "none", "path": None}
        if cover["status"] == "making":
            raise PostError("post_blocked", "The cover picture is still being made. Try again in a moment.", 409, result["checks"])
        text = preflight.text_of(conn, post["clip_id"], pid)
        options = dict(post["options"])
        if publish_at is not None:
            options["publish_at"] = float(publish_at)
        from backend.services import insights

        sent = {"title": text.title, "caption": text.caption, "options": options, "file": post["file_path"],
                "file_hash": post["file_hash"], "cover": cover["path"],
                "facts": insights.facts(conn, post["clip_id"], options.get("privacy") or "public")}
        try:
            moved = store.move(conn, post_id, "queued", from_states, sent=sent, message="Waiting to be sent…",
                               error=None, next_check_at=None)
        except sqlite3.IntegrityError:
            raise PostError("already_posted", "This clip, or the same video, is already out there (or on its way) on "
                            f"{platforms.name(pid)}.") from None
        if not moved:
            raise PostError("conflict", "This post was started already.")
        if post["options"].get("disclosures_confirmed"):
            confirmed = dict(db.get_setting("disclosures_confirmed") or {})
            confirmed[pid] = True
            db.set_setting("disclosures_confirmed", confirmed)
        return store.get(conn, post_id)


def stop(post_id: int) -> dict:
    """Take a post that's still waiting back to the panel. Once it's being sent, it can't be stopped."""
    with db.db() as conn:
        if not store.move(conn, post_id, "draft", ("queued",), message="", sent=None):
            raise PostError("conflict", "It's already being sent, so it can't be stopped now.")
        return store.get(conn, post_id)


def mark_manual(post_id: int, url: Optional[str]) -> dict:
    """The manual post helper's last step: "I posted it"."""
    link = (url or "").strip()
    if link and not (link.startswith("https://") and len(link) < 500):
        raise PostError("unexpected", "That doesn't look like a link to the post (it should start with https://).", 422)
    from backend.services import insights

    with db.db() as conn:
        post = store.get(conn, post_id)
        try:
            ok = store.move(conn, post_id, "posted_manual", store.EDITABLE, remote_url=link or None, posted_at=db.now(),
                            message="You posted this yourself.",
                            sent={"title": "", "caption": (preflight.text_of(conn, post["clip_id"], post["platform"]) or
                                                           preflight.Text("", "", "", [])).caption,
                                  "file": post["file_path"], "file_hash": post["file_hash"],
                                  "facts": insights.facts(conn, post["clip_id"])})
        except sqlite3.IntegrityError:
            raise PostError("already_posted", "This clip is already marked as posted there.") from None
        if not ok:
            raise PostError("conflict", "This post has already been sent.")
        out = store.get(conn, post_id)
    if out.get("clip_id"):
        from backend.services import learning

        learning.record_safely(out["clip_id"], "posted")
    return out


def set_link(post_id: int, url: str) -> dict:
    """The link to a post the user finished themselves (TikTok), given or corrected after "I posted it"."""
    link = (url or "").strip()
    if not (link.startswith("https://") and len(link) < 500):
        raise PostError("unexpected", "That doesn't look like a link to the post (it should start with https://).", 422)
    with db.db() as conn:
        post = store.get(conn, post_id)
        if post is None or post["state"] != "posted_manual":
            raise PostError("conflict", "Only posts you finished yourself take a link.")
        remote = {k: v for k, v in (post.get("remote") or {}).items() if k != "video_id"}
        store.update(conn, post_id, remote_url=link, remote=remote, stats_problem=None, stats_tried_at=None)
        return store.get(conn, post_id)


def not_there(post_id: int) -> dict:
    """After ClipMaker's own checks couldn't tell, you looked and the post isn't on the platform: it may be sent again."""
    with db.db() as conn:
        post = store.get(conn, post_id)
        if post is None or post["state"] != "unknown" or not (post.get("remote") or {}).get("checked"):
            raise PostError("conflict", "ClipMaker is still checking with the platform. Wait for its answer first.")
        store.move(conn, post_id, "failed", ("unknown",), message="You checked: it wasn't posted. You can post it again.")
        return store.get(conn, post_id)


def check_now(post_id: int) -> dict:
    with db.db() as conn:
        store.update(conn, post_id, next_check_at=0)
        return store.get(conn, post_id)


# --- the worker ----------------------------------------------------------------------------------------------------

def _pause_autopilot(pid: str, said: str) -> None:
    from backend.services.accounts import core

    try:
        core.save(pid, autopilot_paused=1, problem=f"ClipMaker paused automatic posting to {platforms.name(pid)} after "
                  f"an answer it didn't expect: {said[:200]}")
    except Exception:
        log.exception("couldn't pause autopilot for %s", pid)


def send_one(post: dict) -> None:
    """Send one post (already `publishing`, saved before this runs)."""
    pid = post["platform"]
    sent = post.get("sent") or {}
    pub = publishers()[pid]

    def save_remote(r: dict) -> None:
        with db.db() as conn:
            now = store.get(conn, post["id"])
            store.update(conn, post["id"], remote={**(now.get("remote") or {}), **r})

    def progress(f: float) -> None:
        with db.db() as conn:
            store.update(conn, post["id"], message=f"Sending… {round(f * 100)}%")

    from backend.services.posting.base import Job

    job = Job(post=post, file=Path(sent["file"]), title=sent.get("title") or "", caption=sent.get("caption") or "",
              options=sent.get("options") or {}, cover=Path(sent["cover"]) if sent.get("cover") else None,
              save_remote=save_remote, progress=_throttled(progress))
    try:
        if not job.file.exists():
            raise NotPosted("The file to post is missing. Open the post again to make it.")
        out = pub.publish(job)
        _finish(post["id"], out, ("publishing",))
    except NotPosted as exc:
        with db.db() as conn:
            store.move(conn, post["id"], "failed", ("publishing",), message=exc.message,
                       error={"code": exc.code, "reconnect": exc.reconnect})
        _tell(post, "failed", f"Couldn't post to {platforms.name(pid)}", exc.message)
        if exc.reconnect:
            from backend.services.accounts import core

            core.mark_reconnect(pid, exc.message, platforms.name(pid))
    except Unclear as exc:
        with db.db() as conn:
            store.move(conn, post["id"], "unknown", ("publishing",), next_check_at=db.now() + CHECK_FIRST,
                       message="Not sure it went out (" + exc.message.rstrip(".") + "). ClipMaker is asking "
                               f"{platforms.name(pid)} before doing anything else.")
    except Exception as exc:  # an answer nobody planned for: treat as maybe posted, and stop Autopilot here
        log.exception("unexpected error while posting %s to %s", post["id"], pid)
        with db.db() as conn:
            store.move(conn, post["id"], "unknown", ("publishing",), next_check_at=db.now() + CHECK_FIRST,
                       message="Something unexpected happened while sending. ClipMaker is asking "
                               f"{platforms.name(pid)} whether it went out.")
        _pause_autopilot(pid, type(exc).__name__)


def _throttled(fn, every: float = 1.0):
    last = [0.0]

    def call(f: float) -> None:
        if time.monotonic() - last[0] >= every or f >= 1.0:
            last[0] = time.monotonic()
            fn(f)

    return call


def _finish(post_id: int, out: Outcome, allowed: tuple[str, ...]) -> None:
    with db.db() as conn:
        post = store.get(conn, post_id)
        remote = {**(post.get("remote") or {}), **out.remote}
        fields = {"remote": remote, "remote_url": out.url, "message": out.message}
        if out.state == "processing":
            fields["next_check_at"] = db.now() + 60
        elif out.state == "scheduled":
            # The platform publishes it by itself; ClipMaker looks a few minutes after the time to confirm.
            at = float(((post.get("sent") or {}).get("options") or {}).get("publish_at") or db.now())
            fields["next_check_at"] = max(at, db.now()) + SCHEDULED_LOOK
        else:
            fields["posted_at"] = db.now()
            fields["next_check_at"] = None
        moved = store.move(conn, post_id, out.state, allowed, **fields)
    if moved and out.state in store.OUT_THERE and out.state != "scheduled":
        _tell(post, "posted", f"Posted to {platforms.name(post['platform'])}", out.message)
        if post.get("clip_id"):
            from backend.services import learning

            learning.record_safely(post["clip_id"], "posted")


def _tell(post: dict, kind: str, title: str, body: str) -> None:
    """A desktop notification about a post, opening its tab of the Post panel."""
    from backend.services import notify

    clip = f"{notify.quote(((post.get('sent') or {}).get('title')) or 'Your clip')}: " if post.get("sent") else ""
    link = f"/clip/{post['clip_id']}/post/{post['platform']}" if post.get("clip_id") else "/plan"
    notify.add(kind, title, (clip + body)[:500], link)


def check_scheduled(post: dict) -> None:
    """A post the platform was to publish by itself: confirm it went out. It never goes back to failed (it is with
    the platform, so posting it again could make a second copy); after a day ClipMaker stops asking and says where
    to look."""
    pid = post["platform"]
    try:
        out = publishers()[pid].check(post)
    except NotPosted:
        out = None
    except Exception:
        log.exception("checking scheduled post %s failed", post["id"])
        out = None
    if out is not None and out.state in store.OUT_THERE and out.state != "scheduled":
        _finish(post["id"], out, ("scheduled",))
        return
    at = float(((post.get("sent") or {}).get("options") or {}).get("publish_at") or post["updated_at"])
    with db.db() as conn:
        if db.now() - at > GIVE_UP_AFTER:
            store.update(conn, post["id"], next_check_at=None,
                         message=f"{platforms.name(pid)} hasn't confirmed that it published this at its time. Look on "
                                 f"{platforms.name(pid)}; ClipMaker won't send it again.")
        else:
            store.update(conn, post["id"], next_check_at=db.now() + 600)


def check_one(post: dict) -> None:
    """Ask the platform about an unclear (or still processing) post."""
    pid = post["platform"]
    pub = publishers()[pid]
    n = int((post.get("remote") or {}).get("checked") or 0) + 1
    try:
        out = pub.check(post)
    except NotPosted as exc:
        with db.db() as conn:
            store.move(conn, post["id"], "failed", ("unknown", "processing"),
                       message=f"ClipMaker checked with {platforms.name(pid)}: it wasn't posted. {exc.message} You can post it again.")
        return
    except Exception:
        log.exception("checking post %s failed", post["id"])
        out = None
    if out is not None:
        if out.state == "processing":
            with db.db() as conn:
                store.update(conn, post["id"], remote={**(post.get("remote") or {}), **out.remote, "checked": n},
                             next_check_at=db.now() + 60, message=out.message, remote_url=out.url)
            return
        _finish(post["id"], out, ("unknown", "processing"))
        return
    age = db.now() - (post.get("started_at") or post["created_at"])
    wait = min(900.0, CHECK_FIRST * 2 ** min(n, 6))
    msg = post["message"]
    if post["state"] == "unknown" and age > GIVE_UP_AFTER:
        msg = (f"{platforms.name(pid)} still hasn't said whether this went out. Look on {platforms.name(pid)}: if it "
               "isn't there, press \"It isn't there\" to be able to post it again.")
    with db.db() as conn:
        store.update(conn, post["id"], remote={**(post.get("remote") or {}), "checked": n},
                     next_check_at=db.now() + wait, message=msg)


def lane(stop_event) -> None:
    """The worker's posting lane: one post at a time, and the checks on unclear ones."""
    moved = store.interrupted()
    if moved:
        log.info("%s post(s) were being sent when ClipMaker stopped; they'll be checked first", moved)
    from backend.services import insights, plan, trends
    from backend.services.plan import clock as plan_clock

    next_check = next_plan = 0.0
    next_trends = time.monotonic() + 60.0
    next_stats = time.monotonic() + min(30.0, insights.EVERY * 2)  # after the first posts and checks
    while not stop_event.is_set():
        try:
            if time.monotonic() >= next_check:
                next_check = time.monotonic() + 5
                for post in store.due_checks(db.now()):
                    (check_scheduled if post["state"] == "scheduled" else check_one)(post)
            if time.monotonic() >= next_plan:
                next_plan = time.monotonic() + plan_clock.TICK
                plan.tick(plan_clock.now())
            if time.monotonic() >= next_stats:
                next_stats = time.monotonic() + insights.EVERY
                insights.tick(plan_clock.now())
            if time.monotonic() >= next_trends:
                next_trends = time.monotonic() + trends.TICK
                trends.start_tick(plan_clock.now())
            post = store.claim_queued()
            if post is None:
                stop_event.wait(0.5)
                continue
            log.info("sending post %s to %s", post["id"], post["platform"])
            send_one(post)
        except Exception:
            log.exception("posting lane error")
            stop_event.wait(2.0)


# --- export packs --------------------------------------------------------------------------------------------------

README = {
    "youtube": "Upload at https://studio.youtube.com (Create, Upload videos). A video under 3 minutes in a tall shape "
               "becomes a Short. Paste title.txt as the title and caption.txt as the description.",
    "instagram": "In the Instagram app, tap + then Reel, choose the video, and paste caption.txt as the caption. "
                 "Choose the cover in the app (Edit cover).",
    "facebook": "On your Page, choose Reel, upload the video, and paste caption.txt as the description.",
    "tiktok": "Upload at https://www.tiktok.com/tiktokstudio/upload or in the TikTok app, and paste caption.txt as "
              "the caption. Answer TikTok's own settings there (who can watch, comments, branded content, AI-made).",
}


def make_pack(post_id: int) -> Path:
    """A folder for the platform: the video, the cover, caption.txt, title.txt (where there's a title), the .srt
    captions and README.txt with upload tips. Also kept as a .zip next to it."""
    from backend.api.common import get_clip_row, get_project_row
    from backend.services import storage

    with db.db() as conn:
        post = store.get(conn, post_id)
        f = file_of(conn, post)
        if f["status"] != "ready":
            raise PostError("post_blocked", "The file isn't ready yet.", 409)
        clip = get_clip_row(conn, post["clip_id"])
        pdir = storage.project_dir(get_project_row(conn, clip["project_id"]))
        pid = post["platform"]
        text = preflight.text_of(conn, clip["id"], pid)
        cover = cover_state(conn, post)
        exp = conn.execute("SELECT * FROM exports WHERE id=?", (post["export_id"],)).fetchone()
    stem = Path(storage.clip_filename(clip["rank"], clip["title"] or f"Clip {clip['rank']}")).stem
    out = pdir / "exports" / "packs" / f"{stem} - {platforms.name(pid)}"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy2(f["path"], out / f"{stem}.mp4")
    pic = cover["path"] if cover["status"] == "ready" else (Path(exp["path"]).with_suffix(".jpg") if exp and exp["path"] else None)
    if pic and Path(pic).exists():
        shutil.copy2(pic, out / "cover.jpg")
    if text is not None:
        (out / "caption.txt").write_text(text.caption + "\n", encoding="utf-8")
        if platforms.has_title(pid):
            (out / "title.txt").write_text(text.title + "\n", encoding="utf-8")
    srt = exp["srt_path"] if exp and exp["srt_path"] else None
    if srt and Path(srt).exists():
        shift = _trimmed(post)
        (out / f"{stem}.srt").write_text(_shift_srt(Path(srt).read_text(encoding="utf-8"), -shift), encoding="utf-8")
    (out / "README.txt").write_text(
        f"{platforms.name(pid)} upload pack from ClipMaker\n\n{README[pid]}\n\nThe .srt file has the captions as "
        "plain subtitles, for platforms that take them. Only post videos you own or have permission to use.\n",
        encoding="utf-8")
    shutil.make_archive(str(out), "zip", root_dir=out.parent, base_dir=out.name)
    return out


def _trimmed(post: dict) -> float:
    if "first_frame" not in (post["options"].get("fixes") or []):
        return 0.0
    try:
        with db.db() as conn:
            row = conn.execute("SELECT path FROM exports WHERE id=?", (post["export_id"],)).fetchone()
        return media.first_visible(Path(row["path"]), media.measure(Path(row["path"])).duration)
    except Exception:
        return 0.0


def _shift_srt(text: str, by: float) -> str:
    import re

    def stamp(s: str) -> float:
        h, m, rest = s.split(":")
        sec, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000

    def fmt(t: float) -> str:
        t = max(0.0, t)
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    if abs(by) < 0.001:
        return text
    return re.sub(r"(\d\d:\d\d:\d\d,\d\d\d) --> (\d\d:\d\d:\d\d,\d\d\d)",
                  lambda m: f"{fmt(stamp(m.group(1)) + by)} --> {fmt(stamp(m.group(2)) + by)}", text)


# --- a private test upload (Test connection, only when you ask) ------------------------------------------------------

def test_upload(pid: str) -> str:
    """Make a 3-second test video and upload it without publishing it (private on YouTube)."""
    from backend import config
    from backend.services import ffmpeg

    if pid not in publishers():
        raise PostError("unexpected", f"{platforms.name(pid)} has no way to upload without posting.", 422)
    path = config.DATA_DIR / "tmp" / "clipmaker-test-upload.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", "color=c=0x1f2937:s=720x1280:r=30:d=3", "-f", "lavfi", "-i",
                       "sine=frequency=440:sample_rate=48000:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(path)])
    try:
        return publishers()[pid].test_upload(path)
    except NotPosted as exc:
        raise PostError("platform_refused", exc.message, 502) from None
    finally:
        path.unlink(missing_ok=True)
