"""Posting (brief sections 8 and 16), against the fake platforms on this computer: pre-flight with its fixes, Post now
for YouTube, Instagram and a Facebook Page, the manual post helper for TikTok, export packs, and above all that
nothing is ever posted twice: not after an unclear answer, not after a crash, and not the same clip, file, picture
or words again."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import zipfile
from pathlib import Path

import pytest

from backend import db
from backend.pipeline import exports, probe
from backend.services import ffmpeg, posting, storage
from backend.services.posting import media, preflight, store
from tests import fake_platforms as fp
from tests.fixtures import make_transcript, make_video

STYLE = '{"preset": "bold", "text_color": "#FFFFFF", "highlight_color": "#FFD60A", "size": 1.0, "position": "low", "uppercase": false}'
YT_TOKEN = "ya29.fake-posting-test"
FB_PAGE_TOKEN = "EAAfakePage-posting-test"
UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
READ = "https://www.googleapis.com/auth/youtube.readonly"


@pytest.fixture()
def fake(monkeypatch):
    server = fp.FakePlatforms().start()
    monkeypatch.setenv("CLIPMAKER_TEST_PLATFORMS", server.url)
    fp.STATE.reset()
    monkeypatch.setattr("backend.services.posting.meta.POLL_EVERY", 0.05)
    yield server
    server.stop()


@pytest.fixture(autouse=True)
def clean():
    from backend.services.accounts import PLATFORMS, core

    db.migrate()

    def wipe():
        for pid in PLATFORMS:
            core.forget_tokens(pid)
        with db.db() as conn:
            conn.execute("DELETE FROM accounts")
            conn.execute("DELETE FROM posts")
            conn.execute("DELETE FROM post_texts")

    wipe()
    yield
    wipe()


@pytest.fixture(scope="module")
def project():
    """A finished project with a 6 s video, words, and three clips: two that overlap (the same words) and one
    somewhere else."""
    db.migrate()
    now = db.now()
    with db.db() as conn:
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, created_at, updated_at)"
                               " VALUES('file','talk','done','{}',6,?,?)", (now, now)).lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
        cids = []
        for rank, (a, b) in enumerate(((0.5, 4.5), (0.6, 4.6), (2.0, 5.5)), start=1):
            cids.append(int(conn.execute(
                "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
                " caption_words, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,'9:16','fit',?,'{}','done',?,?)",
                (pid, rank, f"Clip number {rank}", a, b, a, b, STYLE, now, now)).lastrowid))
    (pdir / "source").mkdir(parents=True, exist_ok=True)
    src = make_video(pdir / "source" / "talk.mp4", duration=6, size="640x360", fps=30)
    (pdir / "media.json").write_text(probe.probe(src).model_dump_json(), encoding="utf-8")
    (pdir / "transcript.json").write_text(make_transcript(6, start_at=0.2).model_dump_json(), encoding="utf-8")
    return pid, pdir, cids


def _connect(pid: str) -> None:
    from backend.services.accounts import core

    far = db.now() + 30 * 86400
    if pid == "youtube":
        fp.STATE.access[YT_TOKEN] = "youtube"
        core.put_secret("youtube", "access_token", YT_TOKEN)
        core.save("youtube", status="connected", account_id="UCfakechannel0001", account_name="Maker Studio",
                  scopes=[UPLOAD, READ], access_expires_at=far)
    elif pid == "instagram":
        core.put_secret("instagram", "access_token", fp.IG_TOKEN)
        core.save("instagram", status="connected", account_id=fp.IG_USER, account_name="@maker.studio", access_expires_at=far)
    elif pid == "facebook":
        fp.STATE.fb_page_tokens["5550001"] = FB_PAGE_TOKEN
        core.put_secret("facebook", "access_token", FB_PAGE_TOKEN)
        core.save("facebook", status="connected", account_id="5550001", account_name="Maker's Page")
    else:
        core.save("tiktok", status="connected", account_id="fake-open-id", account_name="maker")


def _rights(project_id: int, value: str) -> None:
    with db.db() as conn:
        conn.execute("UPDATE projects SET rights=? WHERE id=?", (value, project_id))


def _run_exports() -> None:
    while True:
        row = exports.claim(exports.EXPORT_KINDS + exports.QUICK_KINDS)
        if row is None:
            return
        exports.run(row)


def _ready(client, clip_id: int, pid: str, confirm: bool = True) -> dict:
    """Open the tab, make the file, wait for the measurements, and answer the disclosure questions."""
    panel = client.get(f"/api/clips/{clip_id}/post/{pid}").json()
    _run_exports()
    for _ in range(300):
        panel = client.get(f"/api/clips/{clip_id}/post/{pid}").json()
        if not panel["waiting"]:
            break
        import time

        time.sleep(0.1)
    assert not panel["waiting"], panel["checks"]
    if confirm:
        panel = client.put(f"/api/posts/{panel['post']['id']}/options", json={"disclosures_confirmed": True}).json()
    return panel


def _send_queued() -> None:
    """What the worker's posting lane does with one queued post."""
    post = store.claim_queued()
    assert post is not None and post["state"] == "publishing"
    posting.send_one(post)


def _post(post_id: int) -> dict:
    with db.db() as conn:
        return store.get(conn, post_id)


def _check(post_id: int) -> dict:
    posting.check_one(_post(post_id))
    return _post(post_id)


def _by_id(checks: list[dict]) -> dict:
    return {c["id"]: c for c in checks}


# --- pre-flight ----------------------------------------------------------------------------------------------------

def test_pre_flight_passes_problems_and_fixes(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "unset")
    _connect("instagram")
    panel = client.get(f"/api/clips/{cids[0]}/post/instagram").json()
    first = _by_id(panel["checks"])
    assert first["file"]["state"] == "wait" and "Making the file for Instagram" in first["file"]["detail"]
    assert panel["ready"] is False and panel["route"]["how"] == "auto"
    assert "penalized or removed" in panel["reminder"]
    assert [q["id"] for q in panel["questions"]] == ["paid", "synthetic"]

    panel = _ready(client, cids[0], "instagram", confirm=False)
    checks = _by_id(panel["checks"])
    for key in ("length", "resolution", "fps", "file_size", "bitrate", "sdr", "audio", "first_frame", "safe_area",
                "caption", "hashtags", "rights", "duplicate", "disclosures", "limit"):
        assert key in checks, key
    assert checks["length"]["state"] == "ok" and checks["sdr"]["state"] == "ok" and checks["audio"]["state"] == "ok"
    assert checks["rights"]["state"] == "warn" and "penalized or removed" in checks["rights"]["detail"]
    assert checks["disclosures"]["state"] == "fail"  # never guessed: asked the first time
    assert checks["duplicate"]["state"] == "ok"
    assert panel["file"]["url"].startswith(f"/api/media/{project_id}/exports/")
    # Exports are evened out to -14 LUFS already (the quiet test tone included).
    assert checks["loudness"]["state"] == "ok", checks["loudness"]

    # Too many hashtags for Instagram (5): a problem with a Fix that keeps the first five.
    tags = [{"tag": f"#tag{i}", "kind": "own"} for i in range(8)]
    client.put(f"/api/clips/{cids[0]}/post-text/instagram", json={"caption": "Hello there", "hashtags": tags})
    panel = client.get(f"/api/clips/{cids[0]}/post/instagram").json()
    bad = _by_id(panel["checks"])["hashtags"]
    assert bad["state"] == "fail" and bad["fix"] == "hashtags"
    panel = client.post(f"/api/posts/{panel['post']['id']}/fix", json={"fix": "hashtags"}).json()
    assert _by_id(panel["checks"])["hashtags"]["state"] == "ok"
    saved = client.get(f"/api/clips/{cids[0]}/post-text/instagram").json()
    assert [t["tag"].lower() for t in saved["hashtags"]] == [f"#tag{i}" for i in range(5)]

    # A caption over the limit is shortened at a word.
    client.put(f"/api/clips/{cids[0]}/post-text/instagram", json={"caption": "word " * 600})
    panel = client.get(f"/api/clips/{cids[0]}/post/instagram").json()
    assert _by_id(panel["checks"])["caption"]["state"] == "fail"
    panel = client.post(f"/api/posts/{panel['post']['id']}/fix", json={"fix": "caption"}).json()
    assert _by_id(panel["checks"])["caption"]["state"] == "ok"

    # The rights switch on the video's page, and the disclosures answered: ready.
    detail = client.patch(f"/api/projects/{project_id}", json={"rights": "mine"}).json()
    assert detail["rights"] == "mine"
    panel = client.put(f"/api/posts/{panel['post']['id']}/options", json={"disclosures_confirmed": True}).json()
    checks = _by_id(panel["checks"])
    assert checks["rights"]["state"] == "ok" and checks["disclosures"]["state"] == "ok"
    assert panel["ready"] is True, [c for c in panel["checks"] if c["state"] == "fail"]


def test_captions_outside_the_safe_area_are_moved_in(client, fake, project):
    from backend.timeline import store as timeline
    from backend.timeline.document import CaptionsTrack

    _project_id, _pdir, cids = project
    _connect("youtube")
    with db.db() as conn:
        doc, version, _t = timeline.load(conn, cids[2])
        for t in doc.tracks:
            if isinstance(t, CaptionsTrack):
                t.style.y = 0.95
        timeline.save(conn, cids[2], doc, version)
    panel = client.get(f"/api/clips/{cids[2]}/post/youtube").json()
    safe = _by_id(panel["checks"])["safe_area"]
    assert safe["state"] == "warn" and safe["fix"] == "safe_area" and "buttons" in safe["detail"]
    panel = client.post(f"/api/posts/{panel['post']['id']}/fix", json={"fix": "safe_area"}).json()
    assert _by_id(panel["checks"])["safe_area"]["state"] == "ok"
    with db.db() as conn:
        doc, _v, _t = timeline.load(conn, cids[2])
    assert next(t for t in doc.tracks if isinstance(t, CaptionsTrack)).style.y == pytest.approx(0.8)
    assert _by_id(panel["checks"])["file"]["state"] == "wait"  # the edit changed, so the file is made again


# --- Post now ------------------------------------------------------------------------------------------------------

def test_youtube_post_now_sends_once_and_reads_back_what_youtube_chose(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    client.put(f"/api/clips/{cids[0]}/post-text/youtube", json={"title": "A clip about things", "caption": "Watch this"})
    panel = _ready(client, cids[0], "youtube")
    post_id = panel["post"]["id"]
    client.put(f"/api/posts/{post_id}/options", json={"privacy": "unlisted", "disclosures": {"synthetic": True},
                                                       "disclosures_confirmed": True, "cover_at": 1.0, "cover_text": "Big news"})
    _run_exports()  # the cover
    panel = client.post(f"/api/posts/{post_id}/publish").json()
    assert panel["post"]["state"] == "queued" and panel["post"]["can_stop"] is True
    # Nothing has been sent yet: only the worker talks to the platform.
    assert fp.STATE.published == []
    _send_queued()
    post = _post(post_id)
    assert post["state"] == "posted", post["message"]
    assert "Posted as unlisted" in post["message"] and "Cover set" in post["message"]
    assert post["remote_url"].startswith("https://www.youtube.com/shorts/")
    assert fp.STATE.published == [("youtube", post["remote"]["video_id"])]
    video = fp.STATE.yt_videos[0]
    assert video["title"] == "A clip about things" and video["status"]["containsSyntheticMedia"] is True
    assert video["status"]["selfDeclaredMadeForKids"] is False and video["paid"] is False
    assert fp.STATE.yt_thumbnails == [post["remote"]["video_id"]]
    # Disclosures confirmed once for YouTube: not asked again.
    assert (db.get_setting("disclosures_confirmed") or {}).get("youtube") is True

    # Post now again: refused, and the fake saw exactly one upload.
    again = client.post(f"/api/posts/{post_id}/publish")
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_posted"
    assert client.get(f"/api/clips/{cids[0]}/post/youtube").json()["post"]["id"] == post_id
    # The overlapping clip says the same words: blocked too.
    other = _ready(client, cids[1], "youtube")
    dup = _by_id(other["checks"])["duplicate"]
    assert dup["state"] == "fail" and "same" in dup["detail"]
    refused = client.post(f"/api/posts/{other['post']['id']}/publish")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "post_blocked"
    assert len(fp.STATE.published) == 1
    # Where it's been posted, for the clip cards.
    listed = client.get(f"/api/clips/{cids[0]}/posts").json()["posts"]
    assert [(p["platform"], p["state"]) for p in listed] == [("youtube", "posted")]


def test_youtube_keeping_uploads_private_is_reported(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    fp.STATE.yt_force_private = True
    client.put(f"/api/clips/{cids[2]}/post-text/youtube", json={"title": "Another one", "caption": "Hi"})
    panel = _ready(client, cids[2], "youtube")
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    post = _post(panel["post"]["id"])
    assert post["state"] == "uploaded_private" and "hasn't audited" in post["message"]


def test_an_answer_lost_after_youtube_posted_is_checked_not_retried(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    client.put(f"/api/clips/{cids[0]}/post-text/youtube", json={"title": "Lost answer", "caption": "x"})
    panel = _ready(client, cids[0], "youtube")
    post_id = panel["post"]["id"]
    fp.STATE.fail = "yt_drop_last_quiet"  # the answer is lost, and so are the questions about the upload session
    client.post(f"/api/posts/{post_id}/publish")
    _send_queued()
    post = _post(post_id)
    assert post["state"] == "unknown" and "asking YouTube" in post["message"]
    assert len(fp.STATE.published) == 1
    # While it's unclear it can't be sent again, not even by the same panel.
    assert client.post(f"/api/posts/{post_id}/publish").status_code == 409
    assert store.claim_queued() is None
    # The check finds it in the channel's uploads by title and time.
    post = _check(post_id)
    assert post["state"] == "posted" and post["remote"]["video_id"] == fp.STATE.published[0][1]
    starts = [c for c in fp.STATE.calls if c.startswith("POST www.googleapis.com/upload/youtube/v3/videos")]
    assert len(starts) == 1 and len(fp.STATE.published) == 1


def test_a_lost_answer_is_first_checked_with_the_upload_session(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    client.put(f"/api/clips/{cids[2]}/post-text/youtube", json={"title": "Asked the session", "caption": "x"})
    panel = _ready(client, cids[2], "youtube")
    fp.STATE.fail = "yt_drop_last"
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    post = _post(panel["post"]["id"])
    assert post["state"] == "posted" and len(fp.STATE.published) == 1
    assert any(c.startswith("PUT www.googleapis.com/upload") for c in fp.STATE.calls)


def test_a_dropped_middle_piece_resumes_without_a_second_upload(client, fake, project, monkeypatch):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    monkeypatch.setattr("backend.services.posting.youtube.PIECE", 64 * 1024)
    monkeypatch.setattr("backend.services.posting.youtube.time.sleep", lambda s: None)
    client.put(f"/api/clips/{cids[2]}/post-text/youtube", json={"title": "In pieces", "caption": "x"})
    panel = _ready(client, cids[2], "youtube")
    size = Path(_post(panel["post"]["id"])["file_path"]).stat().st_size
    assert size > 3 * 64 * 1024
    fp.STATE.fail = "yt_drop_middle"
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    post = _post(panel["post"]["id"])
    assert post["state"] == "posted", post["message"]
    assert len(fp.STATE.published) == 1
    assert any(c.startswith("PUT www.googleapis.com/upload") for c in fp.STATE.calls)


def test_a_crash_while_sending_is_checked_and_only_then_can_be_retried(client, fake, project, monkeypatch):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    client.put(f"/api/clips/{cids[2]}/post-text/youtube", json={"title": "Crashed", "caption": "x"})
    panel = _ready(client, cids[2], "youtube")
    post_id = panel["post"]["id"]
    client.post(f"/api/posts/{post_id}/publish")
    # The worker claimed it (state publishing, saved) and then ClipMaker stopped before anything was sent.
    assert store.claim_queued()["id"] == post_id
    assert store.interrupted() == 1
    post = _post(post_id)
    assert post["state"] == "unknown" and "stopped while sending" in post["message"]
    # YouTube has nothing yet, but it may still show up: keep checking, don't retry.
    post = _check(post_id)
    assert post["state"] == "unknown" and post["remote"]["checked"] == 1
    assert client.post(f"/api/posts/{post_id}/publish").status_code == 409
    # An hour on, still nothing in the uploads: confirmed not posted, so it may be sent again (by you).
    with db.db() as conn:
        store.update(conn, post_id, started_at=db.now() - 2 * 3600)
    post = _check(post_id)
    assert post["state"] == "failed" and "wasn't posted" in post["message"]
    assert fp.STATE.published == []
    panel = client.post(f"/api/posts/{post_id}/publish").json()
    assert panel["post"]["state"] == "queued"
    _send_queued()
    assert _post(post_id)["state"] == "posted" and len(fp.STATE.published) == 1


def test_instagram_reel_checks_the_live_limit_and_an_unclear_publish(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "licensed")
    _connect("instagram")
    client.put(f"/api/clips/{cids[1]}/post-text/instagram", json={"caption": "A reel", "hashtags": []})
    panel = _ready(client, cids[1], "instagram")
    post_id = panel["post"]["id"]
    client.put(f"/api/posts/{post_id}/options", json={"share_to_feed": False, "comments": False, "cover_at": 1.5})

    # The live limit says there's nothing left: not sent, and safe to try later.
    fp.STATE.ig_quota = (100, 100)
    client.post(f"/api/posts/{post_id}/publish")
    _send_queued()
    post = _post(post_id)
    assert post["state"] == "failed" and "all 100 posts" in post["message"]
    assert fp.STATE.ig_containers == {}

    # Now with room, and the answer to media_publish lost: it's checked through the container.
    fp.STATE.ig_quota = (3, 100)
    fp.STATE.fail = "ig_drop_publish"
    client.post(f"/api/posts/{post_id}/publish")
    _send_queued()
    post = _post(post_id)
    assert post["state"] == "unknown"
    post = _check(post_id)
    assert post["state"] == "posted", post["message"]
    assert post["remote_url"].startswith("https://www.instagram.com/reel/")
    assert len(fp.STATE.published) == 1 and len(fp.STATE.ig_containers) == 1
    container = next(iter(fp.STATE.ig_containers.values()))
    assert container["share_to_feed"] == "false" and container["thumb_offset"] == "1500"
    assert container["caption"] == "A reel"


def test_instagram_comments_off(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("instagram")
    client.put(f"/api/clips/{cids[2]}/post-text/instagram", json={"caption": "Quiet please", "hashtags": []})
    panel = _ready(client, cids[2], "instagram")
    client.put(f"/api/posts/{panel['post']['id']}/options", json={"comments": False})
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    post = _post(panel["post"]["id"])
    assert post["state"] == "posted" and "comments off" in post["message"]
    assert fp.STATE.ig_media[0]["comments"] is False


def test_facebook_reel_and_a_lost_finish(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("facebook")
    client.put(f"/api/clips/{cids[0]}/post-text/facebook", json={"caption": "On the Page", "hashtags": []})
    panel = _ready(client, cids[0], "facebook")
    assert "Maker's Page" in panel["route"]["words"]
    fp.STATE.fail = "fb_drop_finish"
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    post = _post(panel["post"]["id"])
    assert post["state"] == "unknown"
    post = _check(panel["post"]["id"])
    assert post["state"] == "posted" and post["remote_url"].startswith("https://www.facebook.com/reel/")
    assert len(fp.STATE.published) == 1
    assert next(iter(fp.STATE.fb_videos.values()))["description"] == "On the Page"


def test_a_refused_sign_in_fails_cleanly_and_asks_to_reconnect(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("youtube")
    client.put(f"/api/clips/{cids[2]}/post-text/youtube", json={"title": "Refused", "caption": "x"})
    panel = _ready(client, cids[2], "youtube")
    fp.STATE.access.clear()  # the sign-in was revoked on Google's side
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    post = _post(panel["post"]["id"])
    assert post["state"] == "failed" and post["error"]["reconnect"] is True
    assert client.get("/api/accounts/youtube").json()["status"] == "reconnect"
    assert fp.STATE.published == []


def test_tiktok_manual_helper_and_export_pack(client, fake, project):
    project_id, pdir, cids = project
    _rights(project_id, "mine")
    _connect("tiktok")
    client.put(f"/api/clips/{cids[0]}/post-text/tiktok", json={"caption": "Made by hand", "hashtags": [{"tag": "#fyp"}]})
    panel = _ready(client, cids[0], "tiktok")
    assert panel["route"]["how"] == "manual" and panel["upload_page"] == "https://www.tiktok.com/tiktokstudio/upload"
    assert "limit" not in _by_id(panel["checks"])
    refused = client.post(f"/api/posts/{panel['post']['id']}/publish")
    assert refused.status_code == 422

    pack = client.post(f"/api/posts/{panel['post']['id']}/pack").json()
    folder = Path(pack["folder"])
    assert folder.is_dir() and folder.parent == pdir / "exports" / "packs"
    names = sorted(p.name for p in folder.iterdir())
    assert "caption.txt" in names and "README.txt" in names and "cover.jpg" in names and "title.txt" not in names
    assert any(n.endswith(".mp4") for n in names) and any(n.endswith(".srt") for n in names)
    assert (folder / "caption.txt").read_text(encoding="utf-8").strip().lower() == "made by hand\n\n#fyp"
    z = client.get(pack["zip_url"])
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(folder.parent / f"{folder.name}.zip") as zf:
        assert any(n.endswith("caption.txt") for n in zf.namelist())

    bad = client.post(f"/api/posts/{panel['post']['id']}/manual-done", json={"url": "javascript:alert(1)"})
    assert bad.status_code == 422
    done = client.post(f"/api/posts/{panel['post']['id']}/manual-done",
                       json={"url": "https://www.tiktok.com/@maker/video/1"}).json()
    assert done["post"]["state"] == "posted_manual" and done["post"]["remote_url"].endswith("/video/1")
    assert client.post(f"/api/posts/{panel['post']['id']}/manual-done", json={}).status_code == 409


def test_youtube_pack_has_a_title(client, fake, project):
    _project_id, _pdir, cids = project
    client.put(f"/api/clips/{cids[2]}/post-text/youtube", json={"title": "Packed", "caption": "Words"})
    panel = _ready(client, cids[2], "youtube")
    assert panel["route"]["how"] == "off"  # not connected: packs still work
    folder = Path(client.post(f"/api/posts/{panel['post']['id']}/pack").json()["folder"])
    assert (folder / "title.txt").read_text(encoding="utf-8").strip() == "Packed"


def test_the_database_itself_refuses_a_second_live_post(client, fake, project):
    _project_id, _pdir, cids = project
    with db.db() as conn:
        clip = dict(conn.execute("SELECT * FROM clips WHERE id=?", (cids[0],)).fetchone())
        a = store.create(conn, clip, "youtube")
        b = store.create(conn, clip, "youtube")
        store.update(conn, a["id"], file_hash="abc")
        store.update(conn, b["id"], file_hash="abc")
        assert store.move(conn, a["id"], "posted", ("draft",))
        with pytest.raises(sqlite3.IntegrityError):
            store.move(conn, b["id"], "queued", ("draft",))
        other = dict(conn.execute("SELECT * FROM clips WHERE id=?", (cids[2],)).fetchone())
        c = store.create(conn, other, "youtube")
        store.update(conn, c["id"], file_hash="abc")  # a different clip, but the same file
        with pytest.raises(sqlite3.IntegrityError):
            store.move(conn, c["id"], "queued", ("draft",))
        # Another platform is fine.
        d = store.create(conn, clip, "instagram")
        store.update(conn, d["id"], file_hash="abc")
        assert store.move(conn, d["id"], "queued", ("draft",))


def test_the_same_video_encoded_again_is_recognised(tmp_path, project):
    _project_id, pdir, _cids = project
    src = pdir / "source" / "talk.mp4"
    again = tmp_path / "again.mp4"
    subprocess.run([ffmpeg.tools().ffmpeg, "-loglevel", "error", "-y", "-i", str(src), "-vf", "scale=320:180",
                    "-c:v", "libx264", "-crf", "30", str(again)], check=True)
    other = tmp_path / "other.mp4"
    subprocess.run([ffmpeg.tools().ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=s=640x360:r=30",
                    "-t", "6", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(other)], check=True)
    a, b, c = (media.frame_hash(p, 6.0) for p in (src, again, other))
    near = sum(media.hamming(x, y) for x, y in zip(a.split(), b.split())) / 5
    far = sum(media.hamming(x, y) for x, y in zip(a.split(), c.split())) / 5
    assert near <= preflight.FRAME_MATCH_BITS < far
    assert media.sha256_file(src) != media.sha256_file(again)
    assert media.similarity("one two three four five six seven eight nine", "One two three four five six seven eight nine!") == 1.0
    assert media.similarity("one two three four five six seven eight nine", "a b c d e f g h i j") == 0.0


def test_file_fixes(tmp_path):
    src = make_video(tmp_path / "in.mp4", duration=4, size="360x640", fps=15,
                     extra=["-vf", "drawbox=c=black:t=fill:enable='lt(t,0.5)'"])
    m = media.measure(src)
    assert m.first_frame_luma is not None and m.first_frame_luma < media.BLANK_LUMA
    limits = {"min_fps": {"value": 23}, "max_fps": {"value": 60}, "max_bitrate": {"value": 1_000_000}}
    checks = _by_id(preflight.as_dicts(preflight.file_checks("instagram", m)))
    assert checks["fps"]["state"] == "fail" and checks["fps"]["fix"] == "fps"
    assert checks["first_frame"]["state"] == "warn"
    out = tmp_path / "fixed.mp4"
    media.fix_file(src, out, {"fps", "first_frame", "loudness", "bitrate"}, limits, m)
    fixed = media.measure(out)
    assert round(fixed.fps) == 30 and fixed.first_frame_luma > media.BLANK_LUMA
    assert fixed.duration == pytest.approx(m.duration - 0.5, abs=0.15)
    assert fixed.loudness is not None and abs(fixed.loudness - media.LOUDNESS_TARGET) <= media.LOUDNESS_RANGE
    assert fixed.bitrate < 1_000_000


def test_no_token_is_kept_with_posts(client, fake, project):
    project_id, _pdir, cids = project
    _rights(project_id, "mine")
    _connect("instagram")
    client.put(f"/api/clips/{cids[2]}/post-text/instagram", json={"caption": "Token check", "hashtags": []})
    panel = _ready(client, cids[2], "instagram")
    client.post(f"/api/posts/{panel['post']['id']}/publish")
    _send_queued()
    with db.db() as conn:
        rows = json.dumps([dict(r) for r in conn.execute("SELECT * FROM posts")])
    assert fp.IG_TOKEN not in rows and "access_token" not in rows
    assert fp.IG_TOKEN not in json.dumps(client.get(f"/api/clips/{cids[2]}/post/instagram").json())


def test_test_upload_needs_confirming_and_never_publishes(client, fake):
    _connect("instagram")
    assert client.post("/api/accounts/instagram/test-upload", json={}).status_code == 422
    out = client.post("/api/accounts/instagram/test-upload", json={"confirm": True}).json()
    assert "without publishing" in out["message"]
    assert fp.STATE.published == [] and len(fp.STATE.ig_containers) == 1
    _connect("facebook")
    out = client.post("/api/accounts/facebook/test-upload", json={"confirm": True}).json()
    # Never finished (so never published), then deleted.
    assert fp.STATE.published == [] and fp.STATE.fb_videos == {} and len(fp.STATE.fb_deleted) == 1
    assert "then deleted it" in out["message"]
    _connect("youtube")
    out = client.post("/api/accounts/youtube/test-upload", json={"confirm": True}).json()
    assert "private test video" in out["message"] and fp.STATE.yt_videos[0]["privacy"] == "private"
    assert client.post("/api/accounts/tiktok/test-upload", json={"confirm": True}).status_code == 422


def test_upload_addresses_on_other_hosts_are_refused():
    from backend.services.posting.base import NotPosted, check_host

    assert check_host("https://rupload.facebook.com/x", ("rupload.facebook.com",))
    for bad in ("http://rupload.facebook.com/x", "https://rupload.facebook.com.evil.test/x", "https://evil.test/x"):
        with pytest.raises(NotPosted):
            check_host(bad, ("rupload.facebook.com",))
