"""The plan (brief section 9) and Ask first (10.1): time zones and daylight saving, the rules (posts a day, the gap,
quiet hours, days off), the catch-up rule, approvals, handing posts to YouTube and Facebook to publish by
themselves, and that nothing goes out twice, without an OK, or from a video without the rights flag.

The clock is fixed in each test (the plan reads `plan.clock.now`), so every date and time zone can be tried."""

from __future__ import annotations

import subprocess
import time
from datetime import date

import pytest

from backend import db
from backend.models import Transcript, Word
from backend.pipeline import probe
from backend.pipeline.transcribe import group_sentences
from backend.services import ffmpeg, plan, posting, storage
from backend.services.plan import rules, slots
from backend.services.posting import store
from tests import fake_platforms as fp
from tests.fixtures import SCRIPT
from tests.test_posting import STYLE, _connect, _rights, _run_exports, _send_queued, clean, fake, project  # noqa: F401

NY = "America/New_York"


@pytest.fixture(autouse=True)
def plan_setup(monkeypatch):
    before = {k: db.get_setting(k) for k in ("time_zone", "clock_12h", "disclosures_confirmed")}
    with db.db() as conn:
        conn.execute("DELETE FROM plan_rules")
    db.set_setting("time_zone", NY)
    db.set_setting("clock_12h", True)
    db.set_setting("disclosures_confirmed", {"youtube": True, "instagram": True, "facebook": True, "tiktok": True})
    plan._tried.clear()
    told: list[tuple[str, str, str, str]] = []
    monkeypatch.setattr(plan.notify, "add", lambda kind, title, body="", link="/": told.append((kind, title, body, link)))
    yield told
    for k, v in before.items():  # the tests after these (posting ones) expect the questions unanswered
        db.set_setting(k, v)
    with db.db() as conn:
        conn.execute("DELETE FROM plan_rules")


@pytest.fixture(scope="module")
def three():
    """Three finished videos of 5 s with one clip each. Each looks and sounds different, so the duplicate check lets
    all three go to the same platform. All marked as the user's own. Returns the clip ids."""
    db.migrate()
    sources = ["smptehdbars=size=640x360:rate=30", "mandelbrot=size=640x360:rate=30", "testsrc2=size=640x360:rate=30"]
    out = []
    for n, source in enumerate(sources):
        now = db.now()
        with db.db() as conn:
            pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, rights, created_at,"
                                   " updated_at) VALUES('file',?,'done','{}',5,'mine',?,?)", (f"video {n + 1}", now, now)).lastrowid)
            pdir = storage.new_project_dir(pid)
            conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
            out.append(int(conn.execute(
                "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
                " caption_words, status, created_at, updated_at) VALUES(?,1,?,0.2,4.6,0.2,4.6,'9:16','fit',?,'{}','done',?,?)",
                (pid, f"Planned clip {n + 1}", STYLE, now, now)).lastrowid))
        (pdir / "source").mkdir(parents=True, exist_ok=True)
        src = pdir / "source" / "talk.mp4"
        subprocess.run([ffmpeg.tools().ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-t", "5", "-i", source,
                        "-f", "lavfi", "-i", f"sine=frequency={220 + 110 * n}:sample_rate=48000:duration=5", "-c:v", "libx264",
                        "-preset", "ultrafast", "-crf", "35", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                       check=True, stdin=subprocess.DEVNULL)
        (pdir / "media.json").write_text(probe.probe(src).model_dump_json(), encoding="utf-8")
        words, t = [], 0.2
        for sentence in SCRIPT[n * 7:n * 7 + 7]:
            for tok in sentence.split():
                if t < 4.4:
                    words.append(Word(text=tok, start=round(t, 3), end=round(t + 0.3, 3), prob=0.95))
                t += 0.38
            t += 0.4
        (pdir / "transcript.json").write_text(Transcript(language="en", duration=5, words=words, model="hand-written",
                                                         sentences=group_sentences(words, "en")).model_dump_json(), encoding="utf-8")
    return out


class Clock:
    def __init__(self, monkeypatch):
        self.t = 0.0
        monkeypatch.setattr(plan.clock, "now", lambda: self.t)

    def at(self, day: str, hhmm: str) -> float:
        self.t = T(day, hhmm)
        return self.t


@pytest.fixture()
def clock(monkeypatch):
    return Clock(monkeypatch)


def T(day: str, hhmm: str, zone: str = NY) -> float:
    return slots.to_utc(date.fromisoformat(day), hhmm, slots.zone(zone))[0]


def local(ts: float, zone: str = NY) -> str:
    return f"{slots.local(ts, slots.zone(zone)):%Y-%m-%d %H:%M}"


def _get(post_id: int) -> dict:
    with db.db() as conn:
        return store.get(conn, post_id)


def _files_ready(post_id: int) -> None:
    """Make the platform file and wait for its measurements (what happens in the background in the app)."""
    _run_exports()
    for _ in range(300):
        if not posting.run_checks(post_id)["waiting"]:
            return
        time.sleep(0.1)
    raise AssertionError(posting.run_checks(post_id)["checks"])


def _approve(client, post_id: int) -> dict:
    r = client.post(f"/api/posts/{post_id}/approve")
    assert r.status_code == 200, r.text
    return r.json()


def _plan(client, clip_id: int, pid: str, day: str | None = None, at: str | None = None, ok: int = 200) -> dict:
    body = {"clip_id": clip_id, "platform": pid, **({"day": day} if day else {}), **({"time": at} if at else {})}
    r = client.post("/api/plan", json=body)
    assert r.status_code == ok, r.text
    return r.json()


# --- time maths ---------------------------------------------------------------------------------------------------------

def test_local_times_and_daylight_saving():
    tz = slots.zone(NY)
    ts, note = slots.to_utc(date(2027, 3, 14), "02:30", tz)  # clocks go forward at 2:00
    assert note and "doesn't exist" in note and local(ts) == "2027-03-14 03:30"
    ts, note = slots.to_utc(date(2027, 11, 7), "01:30", tz)  # 1:30 happens twice: the first one
    assert note is None and ts == T("2027-11-07", "05:30", "UTC")
    # The same wall time either side of the change is 23 hours apart in UTC (the day was short).
    assert T("2027-03-14", "18:00") - T("2027-03-13", "18:00") == 23 * 3600
    assert T("2027-11-07", "18:00") - T("2027-11-06", "18:00") == 25 * 3600
    london = slots.zone("Europe/London")
    assert slots.to_utc(date(2027, 3, 28), "01:30", london)[1]  # London's skipped hour
    with pytest.raises(ValueError):
        slots.zone("Mars/Olympus_Mons")
    with pytest.raises(ValueError):
        slots.zone("../../etc/passwd")


def test_rules_quiet_hours_days_off_per_day_and_gap():
    tz = slots.zone(NY)
    r = slots.Rules("youtube", posts_per_day=2, gap_minutes=180, days_off=(6,), times=("12:00", "18:00"))
    assert slots.is_quiet(r, slots.local(T("2027-01-04", "23:30"), tz))
    assert slots.is_quiet(r, slots.local(T("2027-01-04", "07:59"), tz))
    assert not slots.is_quiet(r, slots.local(T("2027-01-04", "08:00"), tz))
    noon = T("2027-01-04", "12:00")
    assert "quiet hours for YouTube (11:00 pm to 8:00 am)" in slots.problem(r, T("2027-01-04", "23:15"), tz, [], "YouTube")
    assert "Sundays are a day off" in slots.problem(r, T("2027-01-10", "12:00"), tz, [], "YouTube")
    assert "less than 3 hours" in slots.problem(r, T("2027-01-04", "14:00"), tz, [noon], "YouTube")
    assert slots.problem(r, T("2027-01-04", "15:00"), tz, [noon], "YouTube") is None
    assert "the rules allow 2 a day" in slots.problem(r, T("2027-01-04", "21:00"), tz, [noon, T("2027-01-04", "16:00")], "YouTube")
    # The next free slot: a suggested time first, then the first free hour; a day off is skipped.
    after = T("2027-01-04", "09:00")
    assert local(slots.next_free(r, tz, after, [])) == "2027-01-04 12:00"
    assert local(slots.next_free(r, tz, after, [noon])) == "2027-01-04 18:00"
    assert local(slots.next_free(r, tz, after, [noon, T("2027-01-04", "18:00")])) == "2027-01-05 12:00"
    full_saturday = [T("2027-01-09", "12:00"), T("2027-01-09", "18:00")]
    assert local(slots.next_free(r, tz, T("2027-01-09", "09:00"), full_saturday)) == "2027-01-11 12:00"  # not Sunday
    busy = slots.Rules("youtube", posts_per_day=3, gap_minutes=180, times=("12:00", "18:00"))
    assert local(slots.next_free(busy, tz, after, [noon, T("2027-01-04", "18:00")])) == "2027-01-04 15:00"
    # A slot is found on the far side of the clocks going forward, at the same wall time.
    assert local(slots.next_free(busy, tz, T("2027-03-14", "00:30"), [])) == "2027-03-14 12:00"  # a Sunday


def test_limits_stay_below_the_platforms():
    assert rules.max_per_day("instagram") == 10 and rules.max_per_day("facebook") == 10
    assert rules.platform_limit("facebook") == 30 and rules.max_per_day("tiktok") == 10
    with pytest.raises(ValueError):
        rules.save("youtube", 11, 180, "23:00", "08:00", [])
    with pytest.raises(ValueError):
        rules.save("youtube", 1, 180, "23:00", "08:00", [0, 1, 2, 3, 4, 5, 6])
    with pytest.raises(ValueError):
        rules.save("youtube", 1, 45, "23:00", "08:00", [])
    with pytest.raises(ValueError):
        rules.save("youtube", 1, 180, "25:00", "08:00", [])
    assert rules.save("youtube", 2, 120, None, None, [5, 6]).days_off == (5, 6)


# --- planning ----------------------------------------------------------------------------------------------------------

def test_planning_follows_the_rules(client, fake, project, clock):
    _project_id, _pdir, cids = project
    _connect("youtube")
    clock.at("2027-01-04", "09:00")  # a Monday morning in New York
    first = _plan(client, cids[0], "youtube")
    assert local(first["post"]["planned_at"]) == "2027-01-04 12:00" and first["post"]["state"] == "planned"
    assert first["post"]["planned_words"] == "Mon 4 Jan, 12:00 pm"
    second = _plan(client, cids[2], "youtube")  # one a day: the next day's first suggested time
    assert local(second["post"]["planned_at"]) == "2027-01-05 12:00"
    again = _plan(client, cids[0], "youtube", ok=409)
    assert "already planned" in again["detail"]["message"]

    client.put("/api/plan/rules/youtube", json={"posts_per_day": 3, "gap_minutes": 180, "quiet_start": "23:00",
                                                 "quiet_end": "08:00", "days_off": [6]}).raise_for_status()
    quiet = client.put(f"/api/posts/{second['post']['id']}/plan", json={"day": "2027-01-04", "time": "23:30"})
    assert quiet.status_code == 409 and "quiet hours" in quiet.json()["detail"]["message"]
    close = client.put(f"/api/posts/{second['post']['id']}/plan", json={"day": "2027-01-04", "time": "13:30"})
    assert close.status_code == 409 and "less than 3 hours" in close.json()["detail"]["message"]
    sunday = client.put(f"/api/posts/{second['post']['id']}/plan", json={"day": "2027-01-10", "time": "12:00"})
    assert sunday.status_code == 409 and "Sundays are a day off" in sunday.json()["detail"]["message"]
    past = client.put(f"/api/posts/{second['post']['id']}/plan", json={"day": "2027-01-04", "time": "08:00"})
    assert past.status_code == 409 and "already passed" in past.json()["detail"]["message"]
    moved = client.put(f"/api/posts/{second['post']['id']}/plan", json={"day": "2027-01-04", "time": "16:00"}).json()
    assert local(moved["post"]["planned_at"]) == "2027-01-04 16:00"
    on_day = client.put(f"/api/posts/{second['post']['id']}/plan", json={"day": "2027-01-06"}).json()
    assert local(on_day["post"]["planned_at"]) == "2027-01-06 12:00"  # dropped on a day: its first free suggested time

    cal = client.get("/api/plan", params={"start": "2027-01-04", "days": 7}).json()
    assert cal["zone"] == NY and [d["label"] for d in cal["days"]][:2] == ["Mon 4 Jan", "Tue 5 Jan"]
    cards = {c["post"]["id"]: c for c in cal["cards"]}
    assert cards[first["post"]["id"]]["day"] == "2027-01-04" and cards[first["post"]["id"]]["time"] == "12:00"
    assert cards[first["post"]["id"]]["status"] == "planned" and cards[first["post"]["id"]]["can_approve"]
    taken = {(s["day"], s["time"]) for s in cal["suggestions"] if s["platform"] == "youtube"}
    assert ("2027-01-04", "18:00") in taken and ("2027-01-04", "12:00") not in taken  # the noon slot is used
    assert not any(s["day"] == "2027-01-10" for s in cal["suggestions"] if s["platform"] == "youtube")  # day off
    assert "not something ClipMaker measured" in cal["suggestions"][0]["why"]

    ready = client.get("/api/plan/ready", params={"platform": "youtube"}).json()
    assert cids[1] in [c["id"] for c in ready["clips"]] and cids[0] not in [c["id"] for c in ready["clips"]]
    back = client.delete(f"/api/posts/{first['post']['id']}/plan").json()
    assert back["post"]["state"] == "draft" and back["post"]["planned_at"] is None
    assert cids[0] in [c["id"] for c in client.get("/api/plan/ready", params={"platform": "youtube"}).json()["clips"]]


def test_a_time_zone_change_keeps_the_moment(client, fake, project, clock):
    _project_id, _pdir, cids = project
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "tiktok", "2027-01-04", "19:00")["post"]
    bad = client.put("/api/plan/zone", json={"zone": "Nowhere/Town"})
    assert bad.status_code == 422
    assert client.put("/api/plan/zone", json={"zone": "Europe/London", "clock_12h": False}).json()["zone"] == "Europe/London"
    cal = client.get("/api/plan", params={"start": "2027-01-05", "days": 1}).json()
    card = next(c for c in cal["cards"] if c["post"]["id"] == post["id"])
    assert card["day"] == "2027-01-05" and card["time"] == "00:00" and card["time_words"] == "00:00"  # 7 pm New York


# --- Ask first ----------------------------------------------------------------------------------------------------------

def test_ask_first_never_posts_without_an_answer(client, fake, project, clock, plan_setup):
    project_id, _pdir, cids = project
    _connect("instagram")
    _rights(project_id, "mine")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "instagram", "2027-01-04", "12:00")["post"]
    _files_ready(post["id"])
    plan.tick(clock.at("2027-01-04", "11:00"))
    assert not plan_setup and not _get(post["id"])["asked_at"]
    plan.tick(clock.at("2027-01-04", "11:35"))
    plan.tick(clock.at("2027-01-04", "11:40"))
    asked = [t for t in plan_setup if t[0] == "approval"]
    assert len(asked) == 1 and asked[0][1] == "Post to Instagram Reels at Mon 4 Jan, 12:00 pm?"
    assert asked[0][3] == f"/approve/{post['id']}" and "won't go out without your OK" in asked[0][2]
    for hhmm in ("12:00", "12:30", "13:59", "18:00"):
        plan.tick(clock.at("2027-01-04", hhmm))
    assert _get(post["id"])["state"] == "planned" and fp.STATE.published == []  # it waits
    card = next(c for c in client.get("/api/plan", params={"start": "2027-01-04", "days": 1}).json()["cards"]
                if c["post"]["id"] == post["id"])
    assert card["status"] == "needs_ok" and card["status_words"] == "Waiting for your OK"
    assert client.get("/api/plan/attention").json()["needs_you"] == 1


def test_approving_needs_the_rights_flag_then_it_goes_once_at_its_time(client, fake, project, clock, plan_setup):
    project_id, _pdir, cids = project
    _connect("instagram")
    _rights(project_id, "unset")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "instagram", "2027-01-04", "12:00")["post"]
    _files_ready(post["id"])
    refused = client.post(f"/api/posts/{post['id']}/approve")
    assert refused.status_code == 409
    rights = next(c for c in refused.json()["detail"]["checks"] if c["id"] == "rights")
    assert rights["state"] == "fail" and "only posts from the plan" in rights["detail"]
    _rights(project_id, "not_mine")
    assert client.post(f"/api/posts/{post['id']}/approve").status_code == 409
    _rights(project_id, "mine")
    approval = client.get(f"/api/posts/{post['id']}/approval").json()
    assert approval["platform_name"] == "Instagram Reels" and approval["panel"]["post"]["id"] == post["id"]
    assert "Instagram can't schedule posts for apps" in approval["post"]["at_its_time"]
    ok = client.post(f"/api/posts/{post['id']}/approve").json()
    assert ok["post"]["approved"] and ok["post"]["state"] == "planned"  # Instagram can't publish by itself: it waits
    plan.tick(clock.at("2027-01-04", "11:59"))
    assert _get(post["id"])["state"] == "planned"
    plan.tick(clock.at("2027-01-04", "12:00"))
    assert _get(post["id"])["state"] == "queued"
    _send_queued()
    assert _get(post["id"])["state"] == "posted" and len(fp.STATE.published) == 1
    for hhmm in ("12:01", "12:30", "15:00"):
        plan.tick(clock.at("2027-01-04", hhmm))
    assert len(fp.STATE.published) == 1 and store.claim_queued() is None
    # The same clip can't be planned for Instagram again.
    assert _plan(client, cids[0], "instagram", ok=409)["detail"]["code"] == "already_posted"
    assert client.post(f"/api/posts/{post['id']}/skip").status_code == 409


def test_catch_up_sends_a_little_late_and_moves_the_rest(client, fake, three, clock, plan_setup):
    cids = three
    _connect("instagram")
    client.put("/api/plan/rules/instagram", json={"posts_per_day": 2, "gap_minutes": 180, "quiet_start": "23:00",
                                                   "quiet_end": "08:00", "days_off": []}).raise_for_status()
    clock.at("2027-01-04", "09:00")
    a = _plan(client, cids[0], "instagram", "2027-01-04", "12:00")["post"]
    b = _plan(client, cids[1], "instagram", "2027-01-04", "15:00")["post"]
    for p in (a, b):
        _files_ready(p["id"])
        _approve(client, p["id"])
    # ClipMaker was closed until 4:30 pm: the 3 pm post (1.5 hours late) goes, the noon one (4.5 hours) moves.
    plan.tick(clock.at("2027-01-04", "16:30"))
    assert _get(b["id"])["state"] == "queued"
    moved = _get(a["id"])
    assert moved["state"] == "planned" and moved["approved_at"] is None  # asked again
    assert local(moved["planned_at"]) == "2027-01-04 20:00"  # 7 pm would be within 3 hours of the 4:30 post
    assert moved["plan_note"].startswith("Moved from Mon 4 Jan, 12:00 pm to Mon 4 Jan, 8:00 pm")
    told = [t for t in plan_setup if t[0] == "plan"]
    assert len(told) == 1 and "needs your OK again" in told[0][2]
    _send_queued()
    assert len(fp.STATE.published) == 1


def test_a_backlog_never_goes_out_in_a_burst(client, fake, three, clock):
    cids = three
    _connect("instagram")
    client.put("/api/plan/rules/instagram", json={"posts_per_day": 3, "gap_minutes": 60, "quiet_start": None,
                                                   "quiet_end": None, "days_off": []}).raise_for_status()
    clock.at("2027-01-04", "09:00")
    posts = [_plan(client, cid, "instagram", "2027-01-04", at)["post"] for cid, at in zip(cids, ("12:00", "13:00", "14:00"))]
    for p in posts:
        _files_ready(p["id"])
        _approve(client, p["id"])
    plan.tick(clock.at("2027-01-04", "14:30"))
    states = [_get(p["id"])["state"] for p in posts]
    assert states.count("queued") == 1 and states.count("planned") == 2, states
    times = sorted(_get(p["id"])["planned_at"] for p in posts if _get(p["id"])["state"] == "planned")
    assert times[0] >= clock.t + 3600 and times[1] - times[0] >= 3600  # each in its own slot, an hour apart


def test_youtube_publishes_by_itself_when_handed_over(client, fake, project, clock):
    project_id, _pdir, cids = project
    _connect("youtube")
    _rights(project_id, "licensed")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "youtube", "2027-01-05", "12:00")["post"]
    assert "YouTube can publish it by itself" in post["at_its_time"]
    _files_ready(post["id"])
    _approve(client, post["id"])
    assert _get(post["id"])["state"] == "queued"
    _send_queued()
    p = _get(post["id"])
    assert p["state"] == "scheduled" and "publishes it by itself" in p["message"]
    video = fp.STATE.yt_videos[-1]
    assert video["privacy"] == "private" and video["publish_at"] == "2027-01-05T17:00:00Z"
    assert fp.STATE.published == []
    refused = client.put(f"/api/posts/{post['id']}/plan", json={"day": "2027-01-06", "time": "12:00"})
    assert refused.status_code == 409 and "YouTube Studio" in refused.json()["detail"]["message"]
    posting.check_scheduled(p)  # before YouTube has published it: still with YouTube, asked again later
    assert _get(post["id"])["state"] == "scheduled"
    fp.publish_scheduled()
    posting.check_scheduled(_get(post["id"]))
    done = _get(post["id"])
    assert done["state"] == "posted" and done["posted_at"] and len(fp.STATE.published) == 1


def test_unlisted_youtube_posts_are_sent_at_their_time_instead(client, fake, project, clock):
    project_id, _pdir, cids = project
    _connect("youtube")
    _rights(project_id, "mine")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "youtube", "2027-01-04", "12:00")["post"]
    client.put(f"/api/posts/{post['id']}/options", json={"privacy": "unlisted"}).raise_for_status()
    _files_ready(post["id"])
    _approve(client, post["id"])
    assert _get(post["id"])["state"] == "planned"  # publishAt would make it public, so it isn't used
    plan.tick(clock.at("2027-01-04", "12:00"))
    _send_queued()
    assert _get(post["id"])["state"] == "posted" and fp.STATE.yt_videos[-1]["privacy"] == "unlisted"


def test_facebook_scheduled_publishing(client, fake, project, clock):
    project_id, _pdir, cids = project
    _connect("facebook")
    _rights(project_id, "mine")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "facebook", "2027-01-04", "13:00")["post"]
    _files_ready(post["id"])
    _approve(client, post["id"])
    _send_queued()
    p = _get(post["id"])
    assert p["state"] == "scheduled"
    assert next(iter(fp.STATE.fb_videos.values()))["scheduled"] == int(T("2027-01-04", "13:00"))
    posting.check_scheduled(p)
    assert _get(post["id"])["state"] == "scheduled"
    fp.publish_scheduled()
    posting.check_scheduled(_get(post["id"]))
    assert _get(post["id"])["state"] == "posted"


def test_a_check_failing_at_its_time_is_reported(client, fake, project, clock, plan_setup):
    from backend.services.accounts import core

    project_id, _pdir, cids = project
    _connect("instagram")
    _rights(project_id, "mine")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "instagram", "2027-01-04", "12:00")["post"]
    _files_ready(post["id"])
    _approve(client, post["id"])
    core.save("instagram", status="reconnect", problem="Instagram stopped accepting ClipMaker's sign-in.")
    plan.tick(clock.at("2027-01-04", "12:00"))
    p = _get(post["id"])
    assert p["state"] == "failed" and p["message"].startswith("At its time, it couldn't go out")
    assert [t[0] for t in plan_setup if t[0] == "failed"] == ["failed"]
    card = next(c for c in client.get("/api/plan", params={"start": "2027-01-04", "days": 1}).json()["cards"]
                if c["post"]["id"] == post["id"])
    assert card["status"] == "failed" and card["can_retry"]
    assert fp.STATE.published == []


def test_tiktok_reminds_and_skipped_posts_can_be_planned_again(client, fake, project, clock, plan_setup):
    _project_id, _pdir, cids = project
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "tiktok", "2027-01-04", "19:00")["post"]
    assert client.post(f"/api/posts/{post['id']}/approve").status_code == 409  # nothing automatic to approve
    plan.tick(clock.at("2027-01-04", "18:45"))
    assert not [t for t in plan_setup if t[0] == "approval"]
    plan.tick(clock.at("2027-01-04", "19:00"))
    plan.tick(clock.at("2027-01-04", "19:05"))
    reminders = [t for t in plan_setup if t[0] == "reminder"]
    assert len(reminders) == 1 and reminders[0][3] == f"/clip/{cids[0]}/post/tiktok"
    assert _get(post["id"])["message"].startswith("Your turn")
    done = client.post(f"/api/posts/{post['id']}/manual-done", json={"url": "https://www.tiktok.com/@maker/video/1"}).json()
    assert done["post"]["state"] == "posted_manual"

    other = _plan(client, cids[2], "instagram", "2027-01-05", "11:00")["post"]
    skipped = client.post(f"/api/posts/{other['id']}/skip").json()
    assert skipped["post"]["state"] == "skipped"
    assert cids[2] in [c["id"] for c in client.get("/api/plan/ready", params={"platform": "instagram"}).json()["clips"]]
    again = _plan(client, cids[2], "instagram", "2027-01-05", "11:00")["post"]
    assert again["id"] != other["id"] and again["state"] == "planned"
    cal = client.get("/api/plan", params={"start": "2027-01-05", "days": 1}).json()
    assert {c["status"] for c in cal["cards"]} == {"skipped", "planned"}


def test_a_crash_while_sending_a_planned_post_is_never_resent_by_the_plan(client, fake, project, clock):
    project_id, _pdir, cids = project
    _connect("instagram")
    _rights(project_id, "mine")
    clock.at("2027-01-04", "09:00")
    post = _plan(client, cids[0], "instagram", "2027-01-04", "12:00")["post"]
    _files_ready(post["id"])
    _approve(client, post["id"])
    plan.tick(clock.at("2027-01-04", "12:00"))
    claimed = store.claim_queued()  # ...and ClipMaker stops before the platform answers
    assert claimed["state"] == "publishing"
    assert store.interrupted() == 1
    for hhmm in ("12:01", "12:30", "13:00"):
        plan.tick(clock.at("2027-01-04", hhmm))
    assert _get(post["id"])["state"] == "unknown" and store.claim_queued() is None


def test_export_all_planned(client, fake, project, clock):
    _project_id, _pdir, cids = project
    clock.at("2027-01-04", "09:00")
    a = _plan(client, cids[0], "tiktok", "2027-01-04", "19:00")["post"]
    b = _plan(client, cids[2], "youtube", "2027-01-05", "12:00")["post"]
    _files_ready(a["id"])
    _files_ready(b["id"])
    out = client.post("/api/plan/export", json={"start": "2027-01-04", "days": 7}).json()
    assert sorted(m["post_id"] for m in out["made"]) == sorted([a["id"], b["id"]]) and out["waiting"] == []
    assert all(m["zip_url"].endswith("/pack.zip") for m in out["made"])


def test_the_phone_may_read_the_plan_and_answer_but_not_plan():
    from backend.services import phone

    assert phone.allowed("GET", "/api/plan") and phone.allowed("GET", "/api/posts/4/approval")
    assert phone.allowed("POST", "/api/posts/4/approve") and phone.allowed("POST", "/api/posts/4/skip")
    assert not phone.allowed("POST", "/api/plan") and not phone.allowed("PUT", "/api/posts/4/plan")
    assert not phone.allowed("PUT", "/api/plan/rules/youtube") and not phone.allowed("DELETE", "/api/posts/4/plan")
