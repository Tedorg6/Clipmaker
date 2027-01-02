"""YouTube Shorts through the Data API's resumable upload (docs checked 2027-01-02):

- videos.insert with uploadType=resumable: a POST with the video's details starts a session (nothing exists yet),
  then the file goes up in pieces that are multiples of 256 KiB. The video exists only once the last piece is in,
  so an error on any other piece means nothing was posted; an error on the last piece is unclear until YouTube is
  asked (a PUT with "bytes */total" says how much it has).
- status.privacyStatus, selfDeclaredMadeForKids and containsSyntheticMedia, and
  paidProductPlacementDetails.hasPaidProductPlacement, are sent every time (no guessing; they start at No).
- Uploads from a Google project that YouTube hasn't audited are locked to private, whatever was asked. ClipMaker
  reads the answer back and says "uploaded as private" when that happens.
- Comments can't be switched off through the API, and Shorts covers chosen through thumbnails.set don't always show
  in the Shorts feed: the Post panel says so.
- A planned public post, once approved, can be uploaded early with status.publishAt and privacyStatus private:
  YouTube publishes it by itself at that time (backend/services/plan decides when). ClipMaker's upload permission
  can't change or delete the video afterwards, so the plan says to use YouTube Studio for that.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from backend.services.accounts.core import AccountError
from backend.services.posting.base import (Job, Network, NotPosted, Outcome, Publisher, Unclear, check_host, chunks, json_of,
                                           not_posted, send)

UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
VIDEOS = "https://www.googleapis.com/youtube/v3/videos"
CHANNELS = "https://www.googleapis.com/youtube/v3/channels"
PLAYLIST_ITEMS = "https://www.googleapis.com/youtube/v3/playlistItems"
PLAYLISTS = "https://www.googleapis.com/youtube/v3/playlists"
THUMBNAILS = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
HOSTS = ("googleapis.com",)
PIECE = 32 * 256 * 1024  # 8 MiB, a multiple of 256 KiB as YouTube asks
WRITE_SCOPES = ("https://www.googleapis.com/auth/youtube", "https://www.googleapis.com/auth/youtube.force-ssl")
LOOK_BACK = 3600.0  # how long a missing upload may take to show up before it counts as not posted
CATEGORY = "22"  # People & Blogs, YouTube's default


def _token() -> str:
    from backend.services import accounts

    try:
        return accounts.access_token("youtube")
    except AccountError as exc:
        raise not_posted(exc) from None


def _bad(resp, data) -> bool:
    return resp.status_code == 401


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/shorts/{video_id}"


def _outcome(item: dict, asked: str, publish_at: Optional[float] = None) -> Outcome:
    vid = str(item.get("id") or "")
    status = item.get("status") or {}
    got = status.get("privacyStatus") or asked
    remote = {"video_id": vid, "privacy": got, "upload_status": status.get("uploadStatus") or ""}
    if status.get("uploadStatus") in ("rejected", "failed"):
        reason = status.get("rejectionReason") or status.get("failureReason") or ""
        return Outcome("posted", remote, watch_url(vid), f"YouTube took the upload but then {'rejected' if status.get('uploadStatus') == 'rejected' else 'failed'} it"
                       + (f" ({reason})." if reason else ".") + " Look at it in YouTube Studio.")
    if got == "private" and (status.get("publishAt") or (publish_at and time.time() < publish_at + 600)):
        return Outcome("scheduled", remote, watch_url(vid), "With YouTube: it publishes it by itself at the planned "
                       "time, even if your computer is off.")
    # What was asked for is "posted" (unlisted and private too); uploaded_private means YouTube made it more
    # private than that, as it does for uploads from Google projects it hasn't audited.
    closed = {"public": 0, "unlisted": 1, "private": 2}
    if closed.get(got, 2) <= closed.get(asked, 0):
        said = {"public": "Posted as public.", "unlisted": "Posted as unlisted: only people with the link can see it.",
                "private": "Uploaded as private: only you can see it."}
        return Outcome("posted", remote, watch_url(vid), said.get(got, f"Posted as {got}."))
    return Outcome("uploaded_private", remote, watch_url(vid),
                   f"Uploaded, but YouTube made it {got}. YouTube keeps uploads from Google projects it hasn't "
                   "audited private; you can change that in YouTube Studio once your project passes its audit.")


class YouTubePublisher(Publisher):
    id = "youtube"
    name = "YouTube"

    def route(self, rec: dict) -> tuple[str, str]:
        return "auto", ("Uploads the Short to your channel. If YouTube keeps it private (it does for Google projects "
                        "it hasn't audited), ClipMaker says so.")

    def can_playlist(self, rec: dict) -> bool:
        return any(s in (rec.get("scopes") or []) for s in WRITE_SCOPES)

    def playlists(self) -> list[dict]:
        token = _token()
        try:
            data = json_of(send("GET", PLAYLISTS, params={"part": "snippet", "mine": "true", "maxResults": 50},
                                headers={"Authorization": f"Bearer {token}"}), "YouTube", _bad)
        except (AccountError, Network):
            return []
        return [{"id": str(p.get("id")), "name": str((p.get("snippet") or {}).get("title") or "")[:100]}
                for p in data.get("items") or [] if p.get("id")]

    def body(self, job: Job) -> dict:
        o = job.options
        d = o.get("disclosures") or {}
        privacy = o.get("privacy") if o.get("privacy") in ("public", "unlisted", "private") else "public"
        status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(d.get("made_for_kids")),
                  "containsSyntheticMedia": bool(d.get("synthetic")), "embeddable": True}
        if o.get("publish_at") and privacy == "public":  # publishAt makes it public, so only when public was asked
            status["privacyStatus"] = "private"
            status["publishAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(o["publish_at"])))
        return {"snippet": {"title": job.title, "description": job.caption, "categoryId": CATEGORY},
                "status": status, "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(d.get("paid"))}}

    def _start(self, token: str, size: int, body: dict) -> str:
        try:
            resp = send("POST", UPLOAD, params={"uploadType": "resumable", "part": "snippet,status,paidProductPlacementDetails"},
                        json=body, headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Length": str(size),
                                            "X-Upload-Content-Type": "video/mp4"})
        except Network:
            raise NotPosted("Couldn't reach YouTube. Nothing was posted; try again when you're online.") from None
        try:
            json_of(resp, "YouTube", _bad)
        except AccountError as exc:
            raise not_posted(exc) from None
        where = resp.headers.get("location")
        if not where:
            raise NotPosted("YouTube didn't start the upload. Nothing was posted.")
        return check_host(where, HOSTS)

    def _where(self, session: str, token: str, size: int) -> Optional[dict | int]:
        """Ask how much of the file YouTube has: the video (done), the next byte to send, or None (no answer)."""
        try:
            resp = send("PUT", session, headers={"Authorization": f"Bearer {token}", "Content-Range": f"bytes */{size}",
                                                 "Content-Length": "0"})
        except Network:
            return None
        if resp.status_code in (200, 201):
            try:
                return resp.json()
            except ValueError:
                return None
        if resp.status_code == 308:
            rng = resp.headers.get("range", "")
            return int(rng.rsplit("-", 1)[1]) + 1 if "-" in rng else 0
        if resp.status_code == 404:
            return -1  # the session is gone: nothing was made
        return None

    def _upload(self, session: str, token: str, path: Path, progress) -> dict:
        size = path.stat().st_size
        at = 0
        tries = 0
        while True:
            data = chunks(path, at, PIECE)
            last = at + len(data) >= size
            try:
                resp = send("PUT", session, content=data, timeout=300,
                            headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4",
                                     "Content-Range": f"bytes {at}-{at + len(data) - 1}/{size}"})
            except Network:
                resp = None
            if resp is not None and resp.status_code in (200, 201):
                progress(1.0)
                try:
                    return resp.json()
                except ValueError:
                    raise Unclear("YouTube took the whole file but its answer couldn't be read.") from None
            if resp is not None and resp.status_code == 308:
                rng = resp.headers.get("range", "")
                at = int(rng.rsplit("-", 1)[1]) + 1 if "-" in rng else 0
                progress(at / size)
                tries = 0
                continue
            if resp is not None and resp.status_code < 500 and resp.status_code != 429 and not last:
                try:
                    json_of(resp, "YouTube", _bad)
                except AccountError as exc:
                    raise not_posted(exc) from None
                raise NotPosted("YouTube stopped the upload. Nothing was posted.")
            # no answer, or the server had a problem: ask where things are before doing anything else
            tries += 1
            where = self._where(session, token, size)
            if isinstance(where, dict):
                progress(1.0)
                return where
            if where == -1:
                raise NotPosted("YouTube dropped the upload before it finished. Nothing was posted.")
            if where is None or tries > 4:
                if last:
                    raise Unclear("The connection dropped while the last part of the video went up.")
                raise NotPosted("Couldn't finish sending the video to YouTube. Nothing was posted (the last part was "
                                "never sent).")
            at = where
            time.sleep(min(30, 2 ** tries))

    def publish(self, job: Job) -> Outcome:
        token = _token()
        size = job.file.stat().st_size
        body = self.body(job)
        session = self._start(token, size, body)
        job.save_remote({"stage": "uploading"})
        item = self._upload(session, token, job.file, job.progress)
        vid = str(item.get("id") or "")
        if not vid:
            raise Unclear("YouTube finished the upload but didn't say which video it made.")
        job.save_remote({"stage": "uploaded", "video_id": vid})
        at = float(job.options["publish_at"]) if "publishAt" in body["status"] else None
        out = _outcome(item, "public" if at else body["status"]["privacyStatus"], at)
        notes = [out.message]
        if job.cover is not None and job.cover.exists():
            notes.append(self._cover(token, vid, job.cover))
        playlist = job.options.get("playlist")
        if playlist:
            notes.append(self._playlist(token, vid, str(playlist)))
        out.message = " ".join(n for n in notes if n)
        return out

    def _cover(self, token: str, vid: str, cover: Path) -> str:
        try:
            resp = send("POST", THUMBNAILS, params={"videoId": vid}, content=cover.read_bytes(),
                        headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"})
            json_of(resp, "YouTube", _bad)
            return "Cover set."
        except Network:
            return "The cover couldn't be set (no answer); set it in YouTube Studio."
        except AccountError as exc:
            return "YouTube didn't take the cover: " + exc.friendly.message.rstrip(".") + ". Custom covers need a verified channel."

    def _playlist(self, token: str, vid: str, playlist: str) -> str:
        try:
            resp = send("POST", PLAYLIST_ITEMS, params={"part": "snippet"},
                        json={"snippet": {"playlistId": playlist, "resourceId": {"kind": "youtube#video", "videoId": vid}}},
                        headers={"Authorization": f"Bearer {token}"})
            json_of(resp, "YouTube", _bad)
            return "Added to the playlist."
        except Network:
            return "It couldn't be added to the playlist (no answer)."
        except AccountError as exc:
            return "It couldn't be added to the playlist: " + exc.friendly.message

    def check(self, post: dict) -> Optional[Outcome]:
        """Find the upload: by its id if YouTube gave one, otherwise in the channel's uploads by title and time."""
        token = _token()
        auth = {"Authorization": f"Bearer {token}"}
        remote = post.get("remote") or {}
        asked = ((post.get("sent") or {}).get("options") or {}).get("privacy") or "public"
        at = ((post.get("sent") or {}).get("options") or {}).get("publish_at")
        at = float(at) if at and asked == "public" else None
        try:
            if remote.get("video_id"):
                data = json_of(send("GET", VIDEOS, params={"part": "status", "id": remote["video_id"]}, headers=auth), "YouTube", _bad)
                items = data.get("items") or []
                if items:
                    return _outcome(items[0], asked, at)
                return Outcome("posted", remote, watch_url(remote["video_id"]),
                               "YouTube made this video, but it isn't there any more (it may have been deleted).")
            ch = json_of(send("GET", CHANNELS, params={"part": "contentDetails", "mine": "true"}, headers=auth), "YouTube", _bad)
            uploads = (((ch.get("items") or [{}])[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if not uploads:
                return None
            data = json_of(send("GET", PLAYLIST_ITEMS, params={"part": "snippet,status", "playlistId": uploads,
                                                              "maxResults": 25}, headers=auth), "YouTube", _bad)
        except Network:
            return None
        except AccountError as exc:
            if exc.reconnect:
                raise not_posted(exc) from None
            return None
        title = ((post.get("sent") or {}).get("title") or "").strip()
        since = (post.get("started_at") or post.get("created_at") or 0) - 300
        for it in data.get("items") or []:
            sn = it.get("snippet") or {}
            when = _parse_time(sn.get("publishedAt"))
            if sn.get("title", "").strip() == title and when is not None and when >= since:
                vid = str((sn.get("resourceId") or {}).get("videoId") or "")
                privacy = (it.get("status") or {}).get("privacyStatus") or asked
                return _outcome({"id": vid, "status": {"privacyStatus": privacy}}, asked, at)
        if time.time() - (post.get("started_at") or 0) < LOOK_BACK:
            return None
        raise NotPosted("ClipMaker looked in your channel's uploads and this video isn't there, so it wasn't posted.")

    def test_upload(self, path: Path) -> str:
        job = Job(post={}, file=path, title="ClipMaker test upload (private)",
                  caption="A short private test from ClipMaker. You can delete it.",
                  options={"privacy": "private", "disclosures": {}}, cover=None, save_remote=lambda r: None)
        out = self.publish(job)
        return f"Uploaded a 3-second private test video to your channel: {out.url} . Delete it in YouTube Studio when you like."


def _parse_time(value) -> Optional[float]:
    if not value:
        return None
    import calendar

    try:
        return float(calendar.timegm(time.strptime(str(value)[:19], "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return None


PUBLISHER = YouTubePublisher()
