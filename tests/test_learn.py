"""Learning from the posts' numbers (brief section 12): the Bayesian estimates, choosing with Try new things, where
what was learned is used (Plan's times, the suggested next clip, the ranking of new clips), switching rules off,
the weekly snapshot and "What changed this week"."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend import db
from backend.models import Candidate, Why, WhyPart
from backend.pipeline import post_text
from backend.services.insights import learn
from backend.services.plan import rules, slots
from tests.test_insights import NY, _seed, _snap, insights_setup, many  # noqa: F401
from tests.test_posting import clean  # noqa: F401


@pytest.fixture(autouse=True)
def learn_setup():
    saved = {k: db.get_setting(k) for k in ("learn_off", "learn_explore")}
    with db.db() as conn:
        conn.execute("DELETE FROM learn_snapshots")
    learn.forget()
    yield
    for k, v in saved.items():
        db.set_setting(k, v)
    with db.db() as conn:
        conn.execute("DELETE FROM learn_snapshots")
    learn.forget()


def history(many, n: int = 14) -> list[int]:  # noqa: F811
    """n YouTube posts over the last weeks: evenings (5 pm New York) with short funny teasers did about 4× as well as
    mornings (9 am) with long plain stories."""
    pid, cids = many
    tz = ZoneInfo(NY)
    now = db.now()
    ids = []
    for i in range(n):
        evening = i % 2 == 0
        day = datetime.fromtimestamp(now - (3 + i) * 86400, tz)
        at = day.replace(hour=17 if evening else 9, minute=0, second=0, microsecond=0).timestamp()
        facts = ({"length_s": 15, "category": "funny", "hook": "teaser", "topics": ["money"]} if evening else
                 {"length_s": 70, "category": "story", "hook": "statement", "topics": ["sleep"]})
        p = _seed(cids[i], "youtube", at, {"video_id": f"l{i}"}, project_id=pid,
                  facts={**facts, "voices": 1, "caption_style": "bold", "hook_title": False, "privacy": "public"})
        views = (2000 if evening else 500) * (1 + 0.05 * (i % 3))
        _snap(p, 1.02, at, views=views / 20)
        _snap(p, 48.3, at, views=views, avg_view_pct=70 if evening else 40)
        ids.append(p)
    learn.forget()
    return ids


# --- the maths -----------------------------------------------------------------------------------------------------

def test_a_few_lucky_posts_are_pulled_back_toward_your_usual():
    assert learn.posterior([], 0.6) == (0.0, learn.PRIOR_SD)
    one, sd_one = learn.posterior([1.0], 0.6)
    many_, sd_many = learn.posterior([1.0] * 20, 0.6)
    assert 0 < one < 0.5 < many_ < 1.0  # one post barely moves it; twenty nearly get there
    assert sd_many < sd_one < learn.PRIOR_SD


def test_the_outcome_adds_how_much_was_watched():
    from backend.services.insights.maths import Scored

    posts = [{"id": i, "platform": "youtube", "sent": {"facts": {"length_s": 30}}} for i in (1, 2, 3)]
    snaps = {i: [{"metrics": {"views": 100, "avg_view_pct": pct}}] for i, pct in ((1, 30), (2, 50), (3, 70))}
    scores = {i: Scored(i, 48, 100, 100, 1.0) for i in (1, 2, 3)}
    y = learn.outcomes(posts, snaps, scores)
    assert y[1] < y[2] < y[3] and abs(sum(y.values())) < 1e-9  # same views: the better-watched one did better
    assert y[3] - y[2] == pytest.approx(learn.WATCH_SHARE * math.log(0.7 / 0.5))


def test_the_model_learns_the_best_time_and_style(many):  # noqa: F811
    history(many)
    m = learn.model()
    t = m.rule("time:youtube")
    assert t.enough and t.best.value == "4" and t.best.label == "4 pm to 8 pm" and t.best.n == 7
    assert t.best.effect > 0.3 and t.best.p_best > 0.9
    assert t.sure() == "Early signal"  # 7 posts: under the 8 a finding needs
    assert m.rule("length").best.value == "under 20 s"
    assert m.rule("hook").best.value == "teaser"
    assert m.rule("category").best.value == "funny"
    assert m.rule("topic").best.value == "money"
    assert not m.rule("time:instagram").enough
    words = learn.best_words(t, t.best)
    assert words.startswith("4 pm to 8 pm has done best: about ") and "an estimate from 7 posts; early signal" in words


def test_choosing_mostly_uses_the_best_and_tries_others_at_the_share(many):  # noqa: F811
    history(many)
    m = learn.model()
    blocks = ["2", "3", "4", "5"]
    assert all(learn.choose("time:youtube", blocks, f"s{i}", m, explore=0).value == "4" for i in range(100))
    picks = [learn.choose("time:youtube", blocks, f"s{i}", m, explore=0.2) for i in range(400)]
    trying = [c for c in picks if c.kind == "trying"]
    assert 50 <= len(trying) <= 115  # about 20% of 400
    assert all(c.value != "4" for c in trying) and all(c.value == "4" for c in picks if c.kind == "best")
    assert "Trying something new" in trying[0].why and "About 20% of suggestions" in trying[0].why
    assert learn.choose("time:youtube", blocks, "same", m).value == learn.choose("time:youtube", blocks, "same", m).value
    assert learn.choose("time:instagram", blocks, "x", m) is None  # not enough posts there
    learn.set_rule("time:youtube", False)
    assert learn.choose("time:youtube", blocks, "x") is None
    learn.set_explore(0.9)
    assert learn.explore_share() == learn.EXPLORE_MAX


def test_suggested_times_keep_out_of_the_quiet_hours():
    r = slots.Rules(platform="youtube", quiet_start="17:00", quiet_end="19:00")
    hours = learn._block_hours(r)
    assert hours[4] == 19  # 6 pm and 5 pm are quiet; 7 pm isn't (the quiet hours end at 7)
    r = slots.Rules(platform="youtube", quiet_start="16:00", quiet_end="20:00")
    assert 4 not in learn._block_hours(r)
    assert 0 not in learn._block_hours(slots.Rules(platform="youtube"))  # midnight to 4 am is all quiet by default


# --- where it's used -----------------------------------------------------------------------------------------------

def _week_suggestions(client, platform="youtube"):
    start = (date.today() + timedelta(days=7)).isoformat()
    plan = client.get(f"/api/plan?view=week&start={start}").json()
    return [s for s in plan["suggestions"] if s["platform"] == platform]


def test_plan_keeps_the_common_times_until_there_are_enough_posts(client, many):  # noqa: F811
    history(many, n=3)
    sug = _week_suggestions(client)
    assert sug and all(s["kind"] == "common" and s["why"] == rules.TIMES_WHY for s in sug)
    assert rules.get("youtube").times == rules.DEFAULT_TIMES["youtube"]


def test_plan_suggests_the_learned_times_and_says_why(client, many):  # noqa: F811
    history(many)
    sug = _week_suggestions(client)
    assert sug and {s["kind"] for s in sug} <= {"best", "trying"}
    best = [s for s in sug if s["kind"] == "best"]
    assert best and all(s["time"] == "18:00" and "4 pm to 8 pm has done best" in s["why"] for s in best)
    assert all(not slots.is_quiet(rules.get("youtube"), datetime(2000, 1, 3, int(s["time"][:2]))) for s in sug)
    assert rules.get("youtube").times[0] == "18:00"
    yt = next(p for p in client.get("/api/plan/rules").json()["platforms"] if p["platform"] == "youtube")
    assert yt["times_why"].startswith("Learned from your posts. 4 pm to 8 pm has done best")
    # Other platforms have nothing to learn from yet: their common times stay.
    assert all(s["kind"] == "common" for s in _week_suggestions(client, "instagram"))


def test_turning_a_rule_off_brings_back_the_common_times(client, many):  # noqa: F811
    history(many)
    out = client.put("/api/insights/learning", json={"rule": "time:youtube", "on": False}).json()
    assert next(r for r in out["rules"] if r["id"] == "time:youtube")["on"] is False
    assert all(s["kind"] == "common" for s in _week_suggestions(client))
    assert rules.get("youtube").times == rules.DEFAULT_TIMES["youtube"]
    client.put("/api/insights/learning", json={"rule": "time:youtube", "on": True})
    assert any(s["kind"] != "common" for s in _week_suggestions(client))


def test_the_suggested_next_clip_follows_length_and_opening(client, many):  # noqa: F811
    history(many)
    m = learn.model()
    clips = [{"id": 1, "duration": 70, "score": 90}, {"id": 2, "duration": 15, "score": 60},
             {"id": 3, "duration": 18, "score": 70}, {"id": 4, "duration": 45, "score": 80}]
    hooks = {1: "teaser", 2: "teaser", 3: "statement", 4: "teaser"}
    db.set_setting("learn_explore", 0.0)
    nxt = learn.next_clip(clips, "youtube", "2027-01-05", m, hook_of=hooks.get)
    assert nxt.clip_id == 2 and nxt.kind == "best"  # short, then a teaser among the short ones, over the higher score
    assert nxt.why.startswith("Length: Under 20 s has done best") and "Opening: A teaser opening has done best" in nxt.why
    only_plain = learn.next_clip([c for c in clips if c["id"] in (3, 1)], "youtube", "2027-01-05", m,
                                 hook_of={1: "statement", 3: "statement"}.get)
    assert "A plain opening is the best of what's on offer here" in only_plain.why
    assert "The best so far, a teaser opening, isn't." in only_plain.why
    learn.set_rule("length", False)
    learn.set_rule("hook", False)
    assert learn.next_clip(clips, "youtube", "2027-01-05", hook_of=hooks.get) is None
    learn.set_rule("length", True)
    # Through the Ready tray: two new clips, the short one is suggested first.
    pid, _ = many
    now = db.now()
    with db.db() as conn:
        long_id, short_id = (int(conn.execute(
            "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode,"
            " caption_style, caption_words, status, score, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,'9:16','fit','{}','{}','done',?,?,?)",
            (pid, 50 + k, t, 500.0, 500.0 + d, 500.0, 500.0 + d, s, now, now)).lastrowid)
            for k, (t, d, s) in enumerate((("Long one", 70, 95), ("Short one", 15, 40))))
    ready = client.get("/api/plan/ready?platform=youtube").json()
    # Other tests may have left clips in the library too: the suggestion is a short one, never the long one with the
    # higher score, and it comes first.
    suggested = ready["clips"][0]
    assert ready["next_id"] == suggested["id"] != long_id and suggested["duration"] < 20
    assert ready["next_id"] == short_id or suggested["project_id"] != pid
    assert ready["next_kind"] == "best" and "Under 20 s has done best" in ready["next_why"]
    assert any(c["id"] == long_id for c in ready["clips"]) and any(c["id"] == short_id for c in ready["clips"])


def test_new_clips_are_ranked_by_how_posted_clips_like_them_did(many):  # noqa: F811
    history(many)

    def cand(start, end, category):
        return Candidate(start=start, end=end, category=category, score=50.0,
                         why=Why(total=50.0, parts=[WhyPart(key="opening", label="Strong opening", points=50.0)]))

    short, long_ = learn.blend([cand(0, 15, "funny"), cand(0, 70, "story")])
    assert 50 < short.score <= 50 + learn.MAX_POINTS and 50 - learn.MAX_POINTS <= long_.score < 50
    part = short.why.parts[-1]
    assert part.key == "performed" and part.label == "Did well when posted" and part.kind == "good"
    assert "clips under 20 s did about" in part.detail and "estimates from your posts' numbers" in part.detail
    assert long_.why.parts[-1].label == "Hasn't done well when posted"
    for c in (short, long_):
        assert sum(p.points for p in c.why.parts) == pytest.approx(c.why.total) and c.why.total == c.score
    learn.set_rule("length", False)
    learn.set_rule("category", False)
    assert learn.blend([cand(0, 15, "funny")])[0].score == 50.0


def test_nothing_is_learned_without_numbers():
    m = learn.model()
    assert m.scored == 0
    c = Candidate(start=0, end=15, score=50.0)
    assert learn.blend([c])[0].score == 50.0
    assert learn.next_clip([{"id": 1, "duration": 15, "score": 1}], "youtube", "x") is None


# --- the weekly snapshot and what changed --------------------------------------------------------------------------

def test_a_snapshot_is_saved_once_a_week_and_what_changed_is_said_plainly(many):  # noqa: F811
    history(many, n=16)
    now = db.now()
    assert learn.snapshot_if_due(now) is True
    assert learn.snapshot_if_due(now) is False
    changes, since = learn.changes(now)
    assert since is None and any("from next week it says here what changed" in c for c in changes)
    # Last week the mornings were ahead, with fewer posts.
    last_week = (date.fromisoformat(learn.week_of(now)) - timedelta(days=7)).isoformat()
    old = {"time:youtube": {"posts": 6, "best": "2", "options": {"2": {"n": 3}, "4": {"n": 3}}},
           "length": {"posts": 4, "best": None, "options": {"under 20 s": {"n": 2}}}}
    with db.db() as conn:
        conn.execute("INSERT INTO learn_snapshots(week, taken_at, model) VALUES(?,?,?)",
                     (last_week, now - 7 * 86400, db.dumps({"scored": 6, "rules": old})))
    changes, since = learn.changes(now)
    assert since == last_week
    assert "Best times on YouTube Shorts: 4 pm to 8 pm took over from 8 am to noon." in changes
    assert "Clip length: enough posts now to suggest under 20 s." in changes
    assert "Best times on YouTube Shorts: 4 pm to 8 pm has 8 posts behind it now, so it's more than an early signal." \
        in changes
    # Saved in another time zone: its times can't be compared, the rest still can.
    with db.db() as conn:
        conn.execute("UPDATE learn_snapshots SET model=? WHERE week=?",
                     (db.dumps({"scored": 6, "zone": "Europe/London", "rules": old}), last_week))
    changes, _ = learn.changes(now)
    assert not any(c.startswith("Best times") for c in changes)
    assert "Clip length: enough posts now to suggest under 20 s." in changes


def test_a_bad_week_is_said_calmly_with_a_next_step():
    m = learn.Model(rules={}, scored=10, recent=[0.5, 0.6, 0.7])
    changes, _ = learn.changes(db.now(), m)
    assert changes[0].startswith("This week's 3 posts did about 41% below your usual.")
    assert "noisy" in changes[0] and "try a shorter clip or a stronger opening" in changes[0]
    assert not any("viral" in c.lower() for c in changes)


# --- the API -------------------------------------------------------------------------------------------------------

def test_the_learning_api_explains_itself_and_takes_switches(client, many):  # noqa: F811
    empty = client.get("/api/insights/learning").json()
    assert empty["scored"] == 0 and empty["message"] == "ClipMaker starts learning once your posts have numbers."
    assert empty["explore"] == 0.2 and empty["explore_words"].startswith("About 20% of suggestions")
    history(many)
    out = client.get("/api/insights/learning").json()
    ids = [r["id"] for r in out["rules"]]
    assert "time:youtube" in ids and "time:instagram" not in ids  # only platforms with posts
    t = next(r for r in out["rules"] if r["id"] == "time:youtube")
    assert t["enough"] and t["used_for"] == "Plan suggests these times." and t["sure"] == "Early signal"
    assert t["options"][0]["label"] == "4 pm to 8 pm" and t["options"][0]["posts"] == 7
    assert 0 < t["options"][0]["best_chance"] <= 1
    assert client.put("/api/insights/learning", json={"explore": 0.3}).json()["explore"] == 0.3
    assert client.put("/api/insights/learning", json={"explore": 0.9}).status_code == 422
    assert client.put("/api/insights/learning", json={"rule": "nonsense", "on": False}).status_code == 422
    off = client.put("/api/insights/learning", json={"explore": 0}).json()
    assert off["explore_words"].startswith("Always the best so far")


def test_a_phone_may_read_what_was_learned_but_not_change_it():
    from backend.services import phone

    assert phone.allowed("GET", "/api/insights/learning")
    assert not phone.allowed("PUT", "/api/insights/learning")


def test_topics_come_from_the_words_said():
    words = "I save money every month with a budget and my savings account grows savings".split()
    assert post_text.topics(words)[0] == "money"
    assert post_text.topics("the the a".split()) == []
    assert post_text.topics("sourdough starter needs flour and water and more sourdough".split())[:2] == ["cooking", "sourdough"]
