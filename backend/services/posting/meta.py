"""Instagram Reels and Facebook Page Reels (docs checked 2027-01-02, through web searches; see CLAUDE.md).

Instagram (Instagram API with Instagram Login):
  1. POST /{ig-user}/media with media_type=REELS and upload_type=resumable makes a container (not published).
  2. The file goes to rupload.facebook.com/ig-api-upload/{version}/{container} (headers offset and file_size).
  3. GET /{container}?fields=status_code until FINISHED (ERROR or EXPIRED: not posted; containers last 24 hours).
  4. POST /{ig-user}/media_publish?creation_id={container} publishes it. This is the only step that posts, so an
     unclear answer here is checked through the container's status_code (PUBLISHED) before anything else.
  The live posting limit (content_publishing_limit) is read just before step 1.

Facebook (a Page's video_reels edge):
  1. POST /{page}/video_reels?upload_phase=start gives a video id and an upload address (rupload.facebook.com).
  2. The file goes to that address.
  3. POST /{page}/video_reels?upload_phase=finish&video_state=PUBLISHED publishes it (the step that posts).
  The video's status (status.publishing_phase) says whether it went out.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from backend.services.accounts.core import AccountError
from backend.services.posting.base import (Job, Network, NotPosted, Outcome, Publisher, Unclear, check_host, json_of,
                                           not_posted, send)

IG_GRAPH = "https://graph.instagram.com/v25.0"
IG_UPLOAD = "https://rupload.facebook.com/ig-api-upload/v25.0"
FB_GRAPH = "https://graph.facebook.com/v25.0"
UPLOAD_HOSTS = ("rupload.facebook.com",)
POLL_EVERY = 5.0
POLL_FOR = 15 * 60.0  # Instagram processes most Reels in a minute or two


def _token(pid: str) -> str:
    from backend.services import accounts

    try:
        return accounts.access_token(pid)
    except AccountError as exc:
        raise not_posted(exc) from None


def _rec(pid: str) -> dict:
    from backend.services.accounts import core

    return core.record(pid)


def _meta_bad(resp, data) -> bool:
    err = data.get("error") if isinstance(data, dict) else None
    return isinstance(err, dict) and err.get("code") in (190, 102)


def _said(exc: AccountError) -> NotPosted:
    return not_posted(exc)


def _upload(url: str, token: str, path: Path, progress, auth_word: str) -> dict:
    size = path.stat().st_size
    from backend.services.posting.base import stream

    try:
        resp = send("POST", url, content=stream(path, progress), timeout=900,
                    headers={"Authorization": f"{auth_word} {token}", "offset": "0", "file_size": str(size),
                             "Content-Type": "application/octet-stream"})
    except Network:
        raise NotPosted("The connection dropped while the video went up. Nothing was posted.") from None
    try:
        data = json_of(resp, "The upload server", _meta_bad)
    except AccountError as exc:
        raise _said(exc) from None
    if data.get("success") is False:
        raise NotPosted("The upload server didn't take the video. Nothing was posted.")
    return data


class InstagramPublisher(Publisher):
    id = "instagram"
    name = "Instagram"

    def route(self, rec: dict) -> tuple[str, str]:
        return "auto", "Posts the Reel to your professional account."

    def _get(self, path: str, token: str, **params) -> dict:
        return json_of(send("GET", f"{IG_GRAPH}/{path}", params={**params, "access_token": token}), "Instagram", _meta_bad)

    def _post(self, path: str, token: str, **params) -> dict:
        return json_of(send("POST", f"{IG_GRAPH}/{path}", data={**params, "access_token": token}), "Instagram", _meta_bad)

    def quota(self, token: str, user: str) -> Optional[tuple[int, int]]:
        """(used, allowed) in the last 24 hours, as Instagram says now."""
        try:
            row = (self._get(f"{user}/content_publishing_limit", token, fields="quota_usage,config").get("data") or [{}])[0]
        except (AccountError, Network):
            return None
        total = int((row.get("config") or {}).get("quota_total") or 0)
        return (int(row.get("quota_usage") or 0), total) if total else None

    def publish(self, job: Job) -> Outcome:
        token = _token("instagram")
        user = _rec("instagram")["account_id"]
        q = self.quota(token, user)
        if q and q[0] >= q[1]:
            raise NotPosted(f"Instagram says this account has used all {q[1]} posts allowed in 24 hours. Try later.")
        o = job.options
        params = {"media_type": "REELS", "upload_type": "resumable", "caption": job.caption,
                  "share_to_feed": "true" if o.get("share_to_feed", True) else "false"}
        if o.get("cover_at") is not None:
            params["thumb_offset"] = str(int(float(o["cover_at"]) * 1000))
        try:
            made = self._post(f"{user}/media", token, **params)
        except Network:
            raise NotPosted("Couldn't reach Instagram. Nothing was posted.") from None
        except AccountError as exc:
            raise _said(exc) from None
        container = str(made.get("id") or "")
        if not container:
            raise NotPosted("Instagram didn't make the upload. Nothing was posted.")
        job.save_remote({"stage": "container", "container": container})
        _upload(check_host(f"{IG_UPLOAD}/{container}", UPLOAD_HOSTS), token, job.file, job.progress, "OAuth")
        job.save_remote({"stage": "uploaded", "container": container})
        self._wait(token, container)
        try:
            done = self._post(f"{user}/media_publish", token, creation_id=container)
        except Network:
            raise Unclear("The connection dropped as Instagram was asked to publish.") from None
        except AccountError as exc:
            # Instagram may still have published it; ask before saying it wasn't
            got = self._status(token, container)
            if got == "PUBLISHED":
                return self._done(token, container, None)
            if got in ("FINISHED", "ERROR", "EXPIRED"):
                raise _said(exc) from None
            raise Unclear("Instagram gave an error as it was asked to publish: " + exc.friendly.message) from None
        media = str(done.get("id") or "")
        return self._done(token, container, media or None, o)

    def _wait(self, token: str, container: str) -> None:
        start = time.monotonic()
        while time.monotonic() - start < POLL_FOR:
            got = self._status(token, container)
            if got == "FINISHED":
                return
            if got in ("ERROR", "EXPIRED"):
                raise NotPosted("Instagram couldn't process the video" + (" (the upload expired)." if got == "EXPIRED" else
                                ". Check it plays, then try again."))
            if got == "PUBLISHED":
                return
            time.sleep(POLL_EVERY)
        raise NotPosted("Instagram took too long to process the video. It wasn't published; try again later.")

    def _status(self, token: str, container: str) -> Optional[str]:
        try:
            return str(self._get(container, token, fields="status_code").get("status_code") or "") or None
        except (AccountError, Network):
            return None

    def _done(self, token: str, container: str, media: Optional[str], options: Optional[dict] = None) -> Outcome:
        remote = {"container": container, "media_id": media or ""}
        url = None
        if media:
            try:
                url = self._get(media, token, fields="permalink").get("permalink")
            except (AccountError, Network):
                url = None
        note = "Posted."
        if options is not None and options.get("comments") is False and media:
            try:
                self._post(media, token, comment_enabled="false")
                note = "Posted, with comments off."
            except (AccountError, Network) as exc:
                msg = exc.friendly.message if isinstance(exc, AccountError) else "no answer"
                note = f"Posted, but comments couldn't be turned off ({msg.rstrip('.')}); turn them off in Instagram."
        return Outcome("posted", remote, url if isinstance(url, str) and url.startswith("https://") else None, note)

    def check(self, post: dict) -> Optional[Outcome]:
        token = _token("instagram")
        remote = post.get("remote") or {}
        container = remote.get("container")
        if not container:
            raise NotPosted("Instagram never made the upload, so nothing was posted.")
        got = self._status(token, container)
        if got == "PUBLISHED":
            media = remote.get("media_id") or self._find(token, post)
            return self._done(token, container, media)
        if got in ("ERROR", "EXPIRED", "FINISHED", "IN_PROGRESS"):
            if got == "IN_PROGRESS":
                return None
            raise NotPosted("Instagram has the upload but it wasn't published.")
        return None

    def _find(self, token: str, post: dict) -> Optional[str]:
        user = _rec("instagram")["account_id"]
        try:
            items = self._get(f"{user}/media", token, fields="id,caption,timestamp", limit="10").get("data") or []
        except (AccountError, Network):
            return None
        caption = ((post.get("sent") or {}).get("caption") or "").strip()
        for it in items:
            if (it.get("caption") or "").strip() == caption:
                return str(it.get("id"))
        return None

    def test_upload(self, path: Path) -> str:
        token = _token("instagram")
        user = _rec("instagram")["account_id"]
        try:
            made = self._post(f"{user}/media", token, media_type="REELS", upload_type="resumable",
                              caption="ClipMaker test (never published)")
        except (AccountError, Network) as exc:
            raise NotPosted("Instagram didn't make the test upload: " +
                            (exc.friendly.message if isinstance(exc, AccountError) else "no answer.")) from None
        container = str(made.get("id") or "")
        _upload(check_host(f"{IG_UPLOAD}/{container}", UPLOAD_HOSTS), token, path, lambda f: None, "OAuth")
        self._wait(token, container)
        return ("Uploaded a 3-second test video to Instagram without publishing it. Instagram deletes unpublished "
                "uploads after 24 hours by itself.")


class FacebookPublisher(Publisher):
    id = "facebook"
    name = "Facebook Page"

    def route(self, rec: dict) -> tuple[str, str]:
        return "auto", f"Posts the Reel to your Page, {rec.get('account_name') or 'the one you chose'}."

    def _post(self, path: str, token: str, **params) -> dict:
        return json_of(send("POST", f"{FB_GRAPH}/{path}", data={**params, "access_token": token}), "Facebook", _meta_bad)

    def _get(self, path: str, token: str, **params) -> dict:
        return json_of(send("GET", f"{FB_GRAPH}/{path}", params={**params, "access_token": token}), "Facebook", _meta_bad)

    def _start(self, token: str, page: str) -> tuple[str, str]:
        try:
            got = self._post(f"{page}/video_reels", token, upload_phase="start")
        except Network:
            raise NotPosted("Couldn't reach Facebook. Nothing was posted.") from None
        except AccountError as exc:
            raise _said(exc) from None
        vid, url = str(got.get("video_id") or ""), str(got.get("upload_url") or "")
        if not vid or not url:
            raise NotPosted("Facebook didn't start the upload. Nothing was posted.")
        return vid, check_host(url, UPLOAD_HOSTS)

    def publish(self, job: Job) -> Outcome:
        token = _token("facebook")
        page = _rec("facebook")["account_id"]
        vid, url = self._start(token, page)
        job.save_remote({"stage": "started", "video_id": vid})
        _upload(url, token, job.file, job.progress, "OAuth")
        job.save_remote({"stage": "uploaded", "video_id": vid})
        params = {"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": job.caption}
        at = job.options.get("publish_at")
        if at:  # Facebook publishes it by itself at that time (10 minutes to 29 days ahead)
            params["video_state"] = "SCHEDULED"
            params["scheduled_publish_time"] = str(int(float(at)))
        if job.title:
            params["title"] = job.title
        try:
            got = self._post(f"{page}/video_reels", token, **params)
        except Network:
            raise Unclear("The connection dropped as Facebook was asked to publish.") from None
        except AccountError as exc:
            seen = self._phase(token, vid)
            if seen in ("not_started", "error"):
                raise _said(exc) from None
            raise Unclear("Facebook gave an error as it was asked to publish: " + exc.friendly.message) from None
        if got.get("success") is False:
            raise Unclear("Facebook didn't confirm the post.")
        if at:
            return Outcome("scheduled", {"video_id": vid}, None, "With Facebook: it publishes it by itself at the "
                           "planned time, even if your computer is off.")
        return self._outcome(token, vid)

    def _phase(self, token: str, vid: str) -> Optional[str]:
        try:
            st = self._get(vid, token, fields="status").get("status") or {}
        except (AccountError, Network):
            return None
        pub = st.get("publishing_phase") or {}
        if st.get("video_status") == "error" or pub.get("status") == "error":
            return "error"
        return str(pub.get("status") or "") or None

    def _outcome(self, token: str, vid: str) -> Outcome:
        url = None
        try:
            link = self._get(vid, token, fields="permalink_url").get("permalink_url")
            if isinstance(link, str) and link:
                url = link if link.startswith("https://") else f"https://www.facebook.com{link}"
        except (AccountError, Network):
            pass
        phase = self._phase(token, vid)
        if phase == "complete" or phase is None:
            return Outcome("posted", {"video_id": vid}, url, "Posted to your Page.")
        return Outcome("processing", {"video_id": vid}, url, "Facebook is still processing the Reel; it goes out when that's done.")

    def check(self, post: dict) -> Optional[Outcome]:
        token = _token("facebook")
        vid = (post.get("remote") or {}).get("video_id")
        if not vid:
            raise NotPosted("Facebook never started the upload, so nothing was posted.")
        phase = self._phase(token, vid)
        if phase == "complete":
            return self._outcome(token, vid)
        if phase in ("not_started", "error"):
            raise NotPosted("Facebook has the upload but it wasn't published.")
        return None if phase is None or phase == "in_progress" else self._outcome(token, vid)

    def test_upload(self, path: Path) -> str:
        token = _token("facebook")
        page = _rec("facebook")["account_id"]
        vid, url = self._start(token, page)
        _upload(url, token, path, lambda f: None, "OAuth")
        # Never published (the finish step is skipped); then deleted, which pages_manage_posts allows.
        try:
            gone = json_of(send("DELETE", f"{FB_GRAPH}/{vid}", params={"access_token": token}), "Facebook", _meta_bad)
        except (Network, AccountError):
            gone = {}
        if gone.get("success"):
            return "Uploaded a 3-second test video to your Page without publishing it, then deleted it. Nobody saw it."
        return ("Uploaded a 3-second test video to your Page without publishing it, so nobody can see it. Facebook "
                "didn't let ClipMaker delete it; it may stay in your Page's unpublished videos.")


INSTAGRAM = InstagramPublisher()
FACEBOOK = FacebookPublisher()
