"""Insights (brief section 11): when each post's numbers are read, reading them from every platform's official
analytics (the fake platforms on this computer stand in), the fair comparison (views at an age against your median
at that age), the findings with their confidence labels, best times, and the honest "not enough data" messages."""

from __future__ import annotations

import math
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend import db
from backend.services import insights, posting
from backend.services.insights import maths
from backend.services.plan import rules
from backend.services.posting import store
from tests import fake_platforms as fp
from tests.test_posting import _connect, _ready, _rights, _send_queued, clean, fake, project  # noqa: F401

H = 3600.0
NY = "America/New_York"


@pytest.fixture(autouse=True)
def insights_setup(monkeypatch):
    with db.db() as conn:
        saved = {k: db.get_setting(k) for k in ("time_zone", "clock_12h", "disclosures_confirmed")}
        conn.execute("DELETE FROM post_stats")
    rules.set_zone(NY, True)
    insights._last_refresh["at"] = 0.0
    yield
    for k, v in saved.items():
        db.set_setting(k, v)
    with db.db() as conn:
        conn.execute("DELETE FROM post_stats")


@pytest.fixture(scope="module")
def many():
    """A project with 16 clip rows (no files: Insights only needs the rows), for seeding post histories."""
    db.migrate()
    now = db.now()
    with db.db() as conn:
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, created_at, updated_at)"
                               " VALUES('file','history','done','{}',600,?,?)", (now, now)).lastrowid)
        cids = [int(conn.execute(
            "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
            " caption_words, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,'9:16','fit','{}','{}','done',?,?)",
            (pid, i + 1, f"History clip {i + 1}", i * 30.0, i * 30.0 + 25, i * 30.0, i * 30.0 + 25, now, now)).lastrowid)
            for i in range(16)]
    return pid, cids


def _seed(clip_id: int, platform: str, posted_at: float, remote: dict, facts: dict | None = None, state: str = "posted",
          remote_url: str | None = None, project_id: int | None = None) -> int:
    with db.db() as conn:
        return int(conn.execute(
            "INSERT INTO posts(clip_id, project_id, platform, state, idem_key, sent, remote, remote_url, created_at,"
            " updated_at, posted_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (clip_id, project_id, platform, state, store.new_key(), db.dumps({"caption": "A caption", "facts": facts or {}}),
             db.dumps(remote), remote_url, posted_at, posted_at, posted_at)).lastrowid)


def _snap(post_id: int, age_h: float, posted_at: float, **metrics) -> None:
    with db.db() as conn:
        conn.execute("INSERT INTO post_stats(post_id, fetched_at, age_hours, metrics) VALUES(?,?,?,?)",
                     (post_id, posted_at + age_h * H, age_h, db.dumps(metrics)))


def _snaps(post_id: int) -> list[dict]:
    with db.db() as conn:
        return insights._snapshots(conn, [post_id])[post_id]


# --- the schedule --------------------------------------------------------------------------------------------------

def test_the_schedule_reads_at_each_age_and_one_late_read_covers_the_missed_ones():
    t0 = 1_000_000.0
    assert insights.next_age(t0, [], t0 + 0.5 * H) is None  # too early
    assert insights.next_age(t0, [], t0 + 1.01 * H) == 1
    one = [{"age_hours": 1.02}]
    assert insights.next_age(t0, one, t0 + 5 * H) is None
    assert insights.next_age(t0, one, t0 + 24 * H) == 24
    # ClipMaker was closed for 4 days: one read now, at its true age, covers 24 h and 48 h.
    assert insights.next_age(t0, one, t0 + 100 * H) == 48
    late = one + [{"age_hours": 100.0}]
    assert insights.next_age(t0, late, t0 + 120 * H) is None
    assert insights.next_age(t0, late, t0 + 168 * H) == 168
    assert insights.next_due_at(t0, late) == t0 + 168 * H
    # Weekly to 4 weeks, then no more.
    done = [{"age_hours": a} for a in insights.AGES]
    assert insights.next_age(t0, done, t0 + 700 * H) is None and insights.next_due_at(t0, done) is None
    assert insights.next_age(t0, [{"age_hours": 504.0}], t0 + insights.LAST * H + 1) is None  # too old to bother


def test_only_posts_out_there_are_read(many):
    _, cids = many
    t0 = db.now() - 2 * H
    a = _seed(cids[0], "youtube", t0, {"video_id": "vidA"})
    _seed(cids[1], "youtube", t0, {"video_id": "vidB"}, state="uploaded_private")
    _seed(cids[2], "facebook", t0, {"video_id": "fbC"}, state="scheduled")
    b = _seed(cids[3], "tiktok", t0, {}, state="posted_manual", remote_url="https://www.tiktok.com/@maker/video/7300000000000000042")
    assert sorted(p["id"] for p in insights.due(db.now())) == [a, b]
    with db.db() as conn:
        store.update(conn, a, stats_tried_at=db.now())
    assert [p["id"] for p in insights.due(db.now())] == [b]  # a failed read waits before it's tried again
    assert [p["id"] for p in insights.due(db.now() + insights.RETRY + 1)] == [a, b]


# --- reading the numbers -------------------------------------------------------------------------------------------

def test_youtube_numbers_come_from_the_data_api_and_analytics(fake, many):
    _, cids = many
    _connect("youtube")
    t0 = db.now() - 50 * H
    fp.STATE.yt_videos += [{"id": "ytv1", "title": "a", "description": "", "at": t0, "privacy": "public"},
                           {"id": "ytv2", "title": "b", "description": "", "at": t0, "privacy": "public"}]
    fp.STATE.stats = {"ytv1": {"views": 1200, "likes": 80, "comments": 9, "engaged_views": 900, "shares": 12,
                               "avg_watch_s": 14.5, "avg_view_pct": 61.2},
                      "ytv2": {"views": 40, "likes": 2, "comments": 0, "analytics": False}}  # Analytics not caught up yet
    a = _seed(cids[0], "youtube", t0, {"video_id": "ytv1"})
    b = _seed(cids[1], "youtube", t0, {"video_id": "ytv2"})
    gone = _seed(cids[2], "youtube", t0, {"video_id": "deleted1"})
    assert insights.tick(db.now()) == 2
    s = _snaps(a)[0]
    assert s["metrics"] == {"views": 1200, "likes": 80, "comments": 9, "engaged_views": 900, "shares": 12,
                            "avg_watch_s": 14.5, "avg_view_pct": 61.2}
    assert 49.9 < s["age_hours"] < 50.1
    assert _snaps(b)[0]["metrics"] == {"views": 40, "likes": 2, "comments": 0}
    with db.db() as conn:
        p = store.get(conn, gone)
    assert not _snaps(gone) and "doesn't show this video" in p["stats_problem"] and p["stats_tried_at"]
    # One call each: statistics for all ids together, one Analytics report filtered to them.
    calls = [c for c in fp.STATE.calls if "videos" in c or "reports" in c]
    assert sum("youtube/v3/videos" in c for c in calls) == 1 and sum("v2/reports" in c for c in calls) == 1
    assert not any(YT in c for c in fp.STATE.calls for YT in ("ya29.",))  # tokens never in addresses


def test_instagram_insights_and_the_fallback_when_a_metric_is_refused(fake, many):
    _, cids = many
    _connect("instagram")
    t0 = db.now() - 25 * H
    fp.STATE.ig_media += [{"id": "igm1", "caption": "x", "at": t0, "comments": True}]
    fp.STATE.stats = {"igm1": {"views": 5400, "reach": 3100, "likes": 210, "comments": 14, "shares": 30, "saves": 22,
                               "avg_watch_s": 7.25, "skip_rate": 41.5}}
    a = _seed(cids[0], "instagram", t0, {"media_id": "igm1", "container_id": "c1"})
    insights.tick(db.now())
    assert _snaps(a)[0]["metrics"] == {"views": 5400, "reach": 3100, "likes": 210, "comments": 14, "shares": 30,
                                       "saves": 22, "avg_watch_s": 7.25, "skip_rate": 41.5}
    # Instagram refuses a metric that's still "in development": ClipMaker asks again for the settled ones.
    b = _seed(cids[1], "instagram", t0, {"media_id": "igm1"})
    with db.db() as conn:
        conn.execute("DELETE FROM post_stats")
    fp.STATE.fail = "ig_metric"
    insights.read([p for p in insights.due(db.now()) if p["id"] == b])
    assert _snaps(b)[0]["metrics"] == {"reach": 3100, "likes": 210, "comments": 14, "shares": 30, "saves": 22}


def test_facebook_reels_numbers_and_a_missing_permission_in_words(client, fake, many):
    _, cids = many
    _connect("facebook")
    t0 = db.now() - 2 * H
    fp.STATE.fb_videos["fbv1"] = {"page": "5550001", "uploaded": 1, "phase": "complete", "description": ""}
    fp.STATE.stats = {"fbv1": {"views": 700, "reach": 650, "likes": 31, "comments": 4, "shares": 6, "avg_watch_s": 5.5}}
    a = _seed(cids[0], "facebook", t0, {"video_id": "fbv1"})
    fp.STATE.fail = "fb_no_insights"
    insights.tick(db.now())
    with db.db() as conn:
        p = store.get(conn, a)
    assert not _snaps(a) and "read_insights" in p["stats_problem"]
    summary_problems = client.get("/api/insights/summary").json()["problems"]
    assert summary_problems and summary_problems[0]["platform"] == "facebook"
    insights.tick(db.now() + insights.RETRY + 1)
    assert _snaps(a)[0]["metrics"] == {"views": 700, "reach": 650, "likes": 31, "comments": 4, "shares": 6, "avg_watch_s": 5.5}
    with db.db() as conn:
        assert store.get(conn, a)["stats_problem"] is None


def test_tiktok_by_its_link_or_by_a_unique_caption_match(fake, many):
    _, cids = many
    _connect("tiktok")
    fp.STATE.access["tt-token"] = "tiktok"
    from backend.services.accounts import core

    core.put_secret("tiktok", "access_token", "tt-token")
    core.save("tiktok", access_expires_at=db.now() + 86400)
    t0 = db.now() - 30 * H
    fp.STATE.stats = {"7300000000000000042": {"views": 880, "likes": 60, "comments": 3, "shares": 5},
                      "7300000000000000077": {"views": 95, "likes": 4, "comments": 0, "shares": 0}}
    fp.STATE.tt_videos = [{"id": "7300000000000000077", "create_time": int(t0) + 60, "video_description": "A caption #clips"},
                          {"id": "7300000000000000099", "create_time": int(t0) - 9 * 86400, "video_description": "A caption"}]
    linked = _seed(cids[0], "tiktok", t0, {}, state="posted_manual", remote_url="https://www.tiktok.com/@maker/video/7300000000000000042")
    matched = _seed(cids[1], "tiktok", t0, {}, state="posted_manual")
    insights.tick(db.now())
    assert _snaps(linked)[0]["metrics"] == {"views": 880, "likes": 60, "comments": 3, "shares": 5}
    assert _snaps(matched)[0]["metrics"]["views"] == 95
    with db.db() as conn:
        assert store.get(conn, matched)["remote"] == {"video_id": "7300000000000000077"}  # remembered
    # Two videos with the same caption in the window: ClipMaker doesn't guess.
    fp.STATE.tt_videos.append({"id": "7300000000000000078", "create_time": int(t0) + 90, "video_description": "A caption"})
    unsure = _seed(cids[2], "tiktok", t0, {}, state="posted_manual")
    insights.tick(db.now())
    with db.db() as conn:
        p = store.get(conn, unsure)
    assert not _snaps(unsure) and "Add its link" in p["stats_problem"]
    # Giving the link afterwards fixes it.
    posting.set_link(unsure, "https://www.tiktok.com/@maker/video/7300000000000000042")
    insights.tick(db.now())
    assert _snaps(unsure)[0]["metrics"]["views"] == 880


def test_not_connected_is_said_plainly_and_nothing_is_read(fake, many):
    _, cids = many
    a = _seed(cids[0], "tiktok", db.now() - 2 * H, {}, state="posted_manual",
              remote_url="https://www.tiktok.com/@maker/video/7300000000000000042")
    insights.tick(db.now())
    with db.db() as conn:
        assert "Connect TikTok" in store.get(conn, a)["stats_problem"]
    assert not any("video/query" in c for c in fp.STATE.calls)


def test_a_sent_post_keeps_the_facts_insights_compares_by(client, fake, project):
    pid, _pdir, cids = project
    _connect("facebook")
    _rights(pid, "mine")
    panel = _ready(client, cids[2], "facebook")
    r = client.post(f"/api/posts/{panel['post']['id']}/publish")
    assert r.status_code == 200, r.text
    _send_queued()
    with db.db() as conn:
        post = store.get(conn, panel["post"]["id"])
    f = post["sent"]["facts"]
    assert f["privacy"] == "public" and f["caption_style"] == "bold" and f["hook_title"] is False
    assert f["hook"] in ("statement", "question") and f["voices"] in (1, 2) and 3.0 <= f["length_s"] <= 3.6
    assert "category" in f


# --- the maths -----------------------------------------------------------------------------------------------------

def test_a_snapshot_stands_for_an_age_only_inside_its_window():
    snaps = [{"age_hours": 1.0, "metrics": {"views": 10}}, {"age_hours": 30.0, "metrics": {"views": 90}},
             {"age_hours": 80.0, "metrics": {"views": 200}}]
    assert maths.at_age(snaps, 1)["views"] == 10
    assert maths.at_age(snaps, 24)["views"] == 90  # 30 h is inside 24 to 36 h
    assert maths.at_age(snaps, 48) is None  # 80 h is a 3-day number, not a 48-hour one
    assert maths.at_age(snaps, 168) is None


def test_fair_comparison_against_your_median_at_the_same_age():
    posts = [{"id": i, "platform": "youtube", "sent": {"facts": {}}} for i in range(4)]
    snaps = {i: [{"age_hours": 48.5, "metrics": {"views": v}}] for i, v in enumerate((100, 200, 300, 900))}
    base = maths.baselines(posts, snaps)
    assert base[("youtube", 48)] == (250.0, 4)
    s = maths.score(posts[3], snaps[3], base)
    assert s.bucket == 48 and math.isclose(s.score, 3.6)
    assert maths.times_words(3.6) == "3.6× your usual" and maths.times_words(1.05) == "about your usual"
    # Two posts aren't a baseline, and a private post is never compared.
    assert maths.baselines(posts[:2], snaps) == {}
    private = {"id": 9, "platform": "youtube", "sent": {"facts": {"privacy": "unlisted"}}}
    assert maths.score(private, snaps[3], base) is None


def test_findings_need_posts_and_say_how_sure_they_are():
    def rows(n_short, n_long, short_score, long_score):
        out = []
        for i in range(n_short):
            out.append(({"sent": {"facts": {"length_s": 15}}}, short_score * (1 + 0.05 * (i % 3)), 18, 2))
        for i in range(n_long):
            out.append(({"sent": {"facts": {"length_s": 75}}}, long_score * (1 + 0.05 * (i % 3)), 9, 5))
        return out

    assert maths.findings(rows(2, 2, 2.0, 0.5)) == []  # fewer than 5 compared posts: nothing
    early = maths.findings(rows(3, 3, 2.0, 0.5))
    length = next(f for f in early if f["id"] == "length")
    assert [o["value"] for o in length["options"]] == ["under 20 s", "over 60 s"]
    assert length["options"][0]["confidence"] == "low" and length["summary"].startswith("Early signal")
    clear = maths.findings(rows(16, 16, 2.0, 0.5))
    length = next(f for f in clear if f["id"] == "length")
    best = length["options"][0]
    assert best["confidence"] == "high" and best["posts"] == 16 and best["effect"] > 0.9
    assert length["summary"].startswith("Clear: under 20 s did")
    noisy = [({"sent": {"facts": {"length_s": 15 if i % 2 else 75}}}, (3.0 if i % 4 < 2 else 0.4), 12, 1) for i in range(20)]
    assert next(f for f in maths.findings(noisy) if f["id"] == "length")["options"][0]["confidence"] == "low"


def test_best_times_are_cells_with_posts_in_them():
    cells = maths.best_times([("youtube", 2.0, 19, 4), ("youtube", 1.0, 17, 4), ("youtube", 0.5, 7, 0),
                              ("instagram", 1.2, 12, 6)])
    assert cells["youtube"] == [{"day": 0, "block": 1, "posts": 1, "score": 0.5},
                                {"day": 4, "block": 4, "posts": 2, "score": 1.5}]
    assert maths.block_words(4) == "4 pm to 8 pm" and maths.block_words(0) == "midnight to 4 am"


# --- the API -------------------------------------------------------------------------------------------------------

def test_empty_insights_say_when_stats_appear(client):
    c = client
    s = c.get("/api/insights/summary").json()
    assert s["message"] == "Stats appear about an hour after your first post."
    assert s["top_week"] == [] and not s["anything_posted"]
    f = c.get("/api/insights/findings").json()
    assert not f["enough"] and "Not enough to compare yet" in f["message"]
    assert c.get("/api/insights/best-times").json()["platforms"] == []
    assert c.get("/api/insights/posts").json() == []


def test_the_api_compares_fairly_and_explains_itself(client, many):
    """Twelve YouTube posts over three weeks, at 7 pm or 9 am New York time, short or long."""
    pid, cids = many
    c = client
    tz = ZoneInfo(NY)
    now = db.now()
    ids = []
    for i in range(12):
        day = datetime.fromtimestamp(now - (20 - i) * 86400, tz)
        evening = i % 2 == 0
        at = day.replace(hour=19 if evening else 9, minute=0, second=0, microsecond=0).timestamp()
        short = i % 3 != 0
        views48 = (1000 if evening else 300) * (1.5 if short else 1.0)
        p = _seed(cids[i], "youtube", at, {"video_id": f"h{i}"}, project_id=pid,
                  facts={"length_s": 15 if short else 70, "category": "funny" if short else "story", "hook": "question",
                         "voices": 1, "caption_style": "bold", "hook_title": short, "privacy": "public"})
        _snap(p, 1.02, at, views=views48 / 20)
        _snap(p, 24.1, at, views=views48 * 0.7, likes=10)
        _snap(p, 48.3, at, views=views48, likes=20, comments=3)
        _snap(p, 168.4, at, views=views48 * 1.4, likes=25, comments=4)
        ids.append(p)
    s = c.get("/api/insights/summary").json()
    assert s["message"] == "" and s["tracked"] == 12 and s["scored"] == 12
    top = s["top_month"][0]
    assert top["platform"] == "youtube" and top["score"] > 1 and top["score_words"].endswith("at 1 week")
    assert top["views"] == top["change"]["views"] + top["views"] / 1.4  # the change since the last read
    assert top["change"]["since_words"].startswith("since ")
    assert len(s["top_week"]) <= 5
    posts = c.get("/api/insights/posts").json()
    assert [p["post_id"] for p in posts] == list(reversed(ids))  # newest first
    f = c.get("/api/insights/findings").json()
    assert f["enough"] and f["scored"] == 12 and "12 posts" in f["message"]
    time_f = next(x for x in f["findings"] if x["id"] == "time")
    assert time_f["options"][0]["value"] == "evening (6 to 10 pm)" and time_f["options"][0]["posts"] == 6
    assert time_f["options"][0]["effect_words"].endswith("above your usual")
    assert time_f["options"][0]["confidence"] in ("low", "medium", "high")
    assert "Early signal" in time_f["summary"]  # 6 posts: under the 8 a finding needs
    bt = c.get("/api/insights/best-times").json()
    yt = bt["platforms"][0]
    assert yt["platform"] == "youtube" and yt["posts"] == 12 and bt["zone"] == NY
    assert all(cell["block"] in (2, 4) for cell in yt["cells"])  # 8 am to noon and 4 pm to 8 pm
    assert bt["blocks"][4] == "4 pm to 8 pm"
    # A reading minutes after the last one (Check now) shows no change against it; the change stays against the
    # reading a week before.
    first, at0 = ids[0], datetime.fromtimestamp(now - 20 * 86400, tz).replace(hour=19, minute=0, second=0,
                                                                          microsecond=0).timestamp()
    _snap(first, 168.45, at0, views=1403, likes=25)  # 3 minutes after the week's reading of 1400 views
    row = next(p for p in c.get("/api/insights/posts").json() if p["post_id"] == first)
    assert row["views"] == 1403 and row["change"]["views"] == 403  # against the 2-day reading of 1000


def test_check_now_is_throttled(client, fake, many):
    c = client
    r = c.post("/api/insights/refresh").json()
    assert r["wait_seconds"] == 0
    again = c.post("/api/insights/refresh").json()
    assert again["wait_seconds"] > 0 and "Try again in" in again["message"]


def test_a_phone_may_read_insights_but_not_make_it_read():
    from backend.services import phone

    for path in ("/api/insights/summary", "/api/insights/posts", "/api/insights/findings", "/api/insights/best-times"):
        assert phone.allowed("GET", path), path
    assert not phone.allowed("POST", "/api/insights/refresh")
