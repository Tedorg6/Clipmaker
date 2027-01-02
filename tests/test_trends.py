"""Trends (brief section 13): the niche profile, refreshing from the YouTube Data API (the fake platforms stand in:
a made-up cooking niche where "stew", "air fryer potatoes" and "miso butter" are rising), the daily search cap, the
evidence on each card, matches in the library, formats, ideas, alerts, the weekly briefing (a fake Claude: no real
call is ever made), and "Make clips from this"."""

from __future__ import annotations

import datetime as dt
import time
from types import SimpleNamespace

import pytest

from backend import db
from backend.models import Transcript, Word
from backend.pipeline.transcribe import group_sentences
from backend.services import secrets, storage, trends
from backend.services.trends import analyse, briefing, library, youtube
from tests import fake_platforms as fp
from tests.test_posting import _connect, clean, fake  # noqa: F401

STEW_TALK = [
    "Tonight I'm making the dinner my family asks for every week.",
    "He hoped there would be stew for dinner, with turnips and carrots and potatoes.",
    "The trick with a stew is to brown the meat properly first.",
    "Then you let it sit on the lowest heat for two hours.",
    "Most people rush that part and it turns out watery.",
    "Give it time and it gets thick and rich all by itself.",
    "I serve it with bread and a little butter on the side.",
    "That's it, a proper winter dinner for about five dollars.",
]


def _transcript(sentences: list[str], repeat: int = 3) -> Transcript:
    words: list[Word] = []
    t = 0.5
    for s in sentences * repeat:
        for tok in s.split():
            words.append(Word(text=tok, start=round(t, 3), end=round(t + 0.3, 3), prob=0.95))
            t += 0.38
        t += 0.6
    return Transcript(language="en", duration=t + 1, words=words, sentences=group_sentences(words, "en"),
                      model="hand-written")


@pytest.fixture(autouse=True)
def trends_setup():
    keys = ("trends_keywords", "trends_language", "trends_region", "trends_channels", "trends_alerts",
            "trends_briefing_weekly", "ai_budget")

    def wipe():
        with db.db() as conn:
            for t in ("trend_videos", "trend_channels", "trend_runs", "trend_keyword_stats", "trend_briefings",
                      "trend_alerts"):
                conn.execute(f"DELETE FROM {t}")
            conn.execute("DELETE FROM budget_usage")
        trends.state.update(refreshing=False, briefing=False, ticking=False, briefing_problem="")

    saved = {k: db.get_setting(k) for k in keys}
    wipe()
    yield
    wipe()
    for k, v in saved.items():
        db.set_setting(k, v)


@pytest.fixture()
def world(fake):
    _connect("youtube")
    fp.trends_world()
    return fake


@pytest.fixture()
def stew_project():
    """A finished project whose talk mentions stew (no video file: matching only reads the transcript)."""
    now = db.now()
    with db.db() as conn:
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, created_at, updated_at)"
                               " VALUES('file','Sunday dinner','done','{}',120,?,?)", (now, now)).lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
    (pdir / "transcript.json").write_text(_transcript(STEW_TALK).model_dump_json(), encoding="utf-8")
    yield pid
    with db.db() as conn:
        conn.execute("DELETE FROM clips WHERE project_id=?", (pid,))
        conn.execute("DELETE FROM projects WHERE id=?", (pid,))


def _watch_two():
    db.set_setting("trends_channels", [{"id": "UCstewstreet000000000001", "title": "Stew Street Kitchen", "handle": "@stewstreet"},
                                       {"id": "UCweeknightpots000000002", "title": "Weeknight Pots", "handle": "@weeknightpots"}])


# --- reading titles and numbers --------------------------------------------------------------------------------------

def test_durations_titles_and_channel_links_are_read_carefully():
    assert youtube.parse_duration("PT45S") == 45
    assert youtube.parse_duration("PT1M5S") == 65
    assert youtube.parse_duration("PT2H3M") == 7380
    assert youtube.parse_duration("P1DT1S") == 86401
    assert youtube.parse_duration("P0D") == 0 or youtube.parse_duration("P0D") is None
    assert youtube.parse_duration("nonsense") is None and youtube.parse_duration(None) is None
    assert youtube.channel_query("@stewstreet") == {"forHandle": "@stewstreet"}
    assert youtube.channel_query("stewstreet") == {"forHandle": "@stewstreet"}
    assert youtube.channel_query("https://www.youtube.com/@stewstreet/videos") == {"forHandle": "@stewstreet"}
    assert youtube.channel_query("https://youtube.com/channel/UCstewstreet000000000001") == {"id": "UCstewstreet000000000001"}
    assert youtube.channel_query("UCstewstreet000000000001") == {"id": "UCstewstreet000000000001"}
    assert youtube.channel_query("https://evil.example/@x") is None
    assert youtube.channel_query("a b c") is None


def test_topics_come_from_the_words_that_carry_meaning():
    assert analyse.terms_of("Crispy air fryer potatoes (no oil?)", set()) >= {"air fryer potatoes", "potatoes", "crispy"}
    terms = analyse.terms_of("I tried a 3-ingredient stew in 45 seconds", set())
    assert "stew" in terms and "ingredient stew" in terms
    assert not {"tried", "seconds", "45"} & terms  # noise and numbers say nothing about the topic
    assert "cooking" not in analyse.terms_of("Cooking stew", {"cooking"})  # the user's own keyword isn't news
    assert analyse.style_of("Why your stew is watery") == "question"
    assert analyse.style_of("5 mistakes everyone makes") == "list"
    assert analyse.style_of("I tested air fryer potatoes vs oven") == "versus"
    assert analyse.style_of("I tried a 3-ingredient stew") == "experience"
    assert analyse.style_of("Air fryer potatoes in 60 seconds") == "quick"
    assert analyse.style_of("Lemon drizzle cake") is None
    assert analyse.compact(12_300) == "12K" and analyse.compact(1_260_000) == "1.3M" and analyse.compact(1500) == "1.5K"


def _v(vid, ch, title, days, views, secs=45, now=1_000_000.0):
    return {"video_id": vid, "channel_id": ch, "channel_title": ch.upper(), "title": title,
            "published_at": now - days * 86400, "duration_s": secs, "views": views, "found_by": ["cooking"]}


def test_a_trend_needs_several_channels_well_above_their_usual_and_folds_to_one_phrase():
    now = 1_000_000.0
    chans = {c: {"avg_views": 1000, "median_recent": None} for c in "abcd"}
    vids = [_v("1", "a", "Air fryer potatoes 3 ways", 1, 4000), _v("2", "b", "Crispy air fryer potatoes", 2, 3000),
            _v("3", "c", "Air fryer potatoes in 60 seconds", 3, 2500),
            # one channel alone, however big, is not a trend
            _v("4", "d", "Sourdough starter", 1, 9000), _v("5", "d", "Sourdough loaf", 2, 9000),
            _v("6", "d", "Sourdough crust", 3, 9000),
            # several channels at their usual level are not rising
            _v("7", "a", "Tomato soup", 1, 1000), _v("8", "b", "Tomato salad", 2, 900), _v("9", "c", "Tomato pasta", 3, 1100),
            # older than a week doesn't count
            _v("10", "a", "Miso butter", 9, 9000), _v("11", "b", "Miso butter again", 10, 9000),
            _v("12", "c", "Miso butter pasta", 11, 9000)]
    found = analyse.find(vids, chans, ["cooking"], now)
    assert [t.term for t in found] == ["air fryer potatoes"]
    t = found[0]
    assert t.channels == 3 and t.median_ratio == 3.0 and t.keywords == ["cooking"]
    assert analyse.why_words(t) == ("3 videos from 3 channels in the last 7 days, typically 3.0× their channel's average "
                                    "views. The fastest is getting about 167 views an hour.")
    assert analyse.fresh_words(t) == "Newest video 24 hours ago."


def test_a_watched_channels_usual_is_the_median_of_its_settled_uploads():
    now = 1_000_000.0
    recent = [{"views": v, "published_at": now - d * 86400} for v, d in
              ((50_000, 0.5), (1000, 3), (1200, 5), (900, 9), (30_000, 12), (1100, 20))]
    usual, per_week = youtube.channel_usual(recent, now)
    assert usual == 1100  # the brand-new upload (still in its first rush) is left out
    assert per_week == 1.5  # six uploads in the last four weeks


# --- refreshing from YouTube ---------------------------------------------------------------------------------------

def test_refresh_finds_the_rising_topics_with_evidence(world, stew_project):
    trends.save_profile(keywords=["cooking", "dinner"], region="US")
    _watch_two()
    now = time.time()
    out = trends.refresh(now, manual=True)
    assert out["problem"] == "" and out["searches"] == 2 and out["videos"] >= 24
    assert len(fp.STATE.yt_searches) == 2
    q = fp.STATE.yt_searches[0]
    assert q["order"] == "viewCount" and q["type"] == "video" and q["regionCode"] == "US"
    assert q["relevanceLanguage"] == "en"  # from the user's own videos, as no language was chosen
    after = dt.datetime.strptime(q["publishedAfter"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    assert abs(after - (now - 7 * 86400)) < 5
    assert not any(c.startswith("POST") for c in fp.STATE.calls)  # only reading: nothing uploaded or changed
    with db.db() as conn:
        run = dict(conn.execute("SELECT * FROM trend_runs").fetchone())
        usual = conn.execute("SELECT median_recent, uploads_per_week FROM trend_channels WHERE channel_id=?",
                             ("UCstewstreet000000000001",)).fetchone()
    assert run["ok"] == 1 and run["searches"] == 2 and run["units"] >= 200 and run["manual"] == 1
    assert usual["median_recent"] == pytest.approx(40_000, rel=0.35) and usual["uploads_per_week"] > 0

    v = trends.view(now)
    assert v["profile_set"] and v["youtube_connected"] and v["fetched_at"] == pytest.approx(now)
    topics = [c["topic"] for c in v["trends"]]
    assert topics == ["Stew", "Air fryer potatoes", "Miso butter"]
    stew = v["trends"][0]
    assert stew["fit"] == "strong" and stew["fit_words"] == "You talk about it in 1 of your videos."
    assert v["trends"][1]["fit"] == "good" and "“cooking”" in v["trends"][1]["fit_words"]
    assert stew["why"].startswith("5 videos from 4 channels in the last 7 days, typically ")
    assert len(stew["evidence"]) == 3
    ev = stew["evidence"][0]
    assert ev["url"].startswith("https://www.youtube.com/watch?v=pub") and ev["views_words"].endswith(" views")
    assert "× the channel's" in ev["ratio_words"] and ev["published_words"].endswith("ago")
    assert stew["angle"].startswith("Answer the question") and stew["length"] == "About 45 s, typical for these videos."
    assert stew["matches"] and stew["matches"][0]["project_id"] == stew_project
    assert "stew" in stew["matches"][0]["quote"].lower() and stew["matches"][0]["clip_id"] is None
    assert [f["title"] for f in v["formats"]][:1] == ["Length"]
    assert any(f["title"] == "How often they post" and "2 channels you watch post about" in f["words"] for f in v["formats"])
    assert len(v["ideas"]) == 3 and v["ideas"][0]["title"] == "Is stew really worth it?"
    assert v["ideas"][0]["why"][0].startswith("Rising: 5 videos this week")


def test_searches_are_capped_each_day_and_rotate_through_the_keywords(world):
    kws = ["cooking", "dinner", "stew", "potatoes", "miso", "butter", "soup"]
    trends.save_profile(keywords=kws)
    now = time.time()
    assert trends.next_keywords(trends.profile(), now) == kws[:5]
    trends.refresh(now)
    assert trends.searches_left(now) == youtube.DAILY_SEARCHES - 5
    assert trends.next_keywords(trends.profile(), now + 60) == ["butter", "soup", "cooking", "dinner", "stew"]
    trends.refresh(now + 60)
    assert trends.searches_left(now + 60) == 0
    cost = trends.cost(now + 120)
    assert cost["keywords"] == [] and "used up" in cost["words"]
    before = len(fp.STATE.yt_searches)
    out = trends.refresh(now + 120)
    assert out["searches"] == 0 and len(fp.STATE.yt_searches) == before
    tomorrow = trends._day_start(now) + 86400 + 3600
    assert trends.searches_left(tomorrow) == youtube.DAILY_SEARCHES


def test_the_refresh_cost_is_shown_before_spending(world):
    trends.save_profile(keywords=["cooking"])
    _watch_two()
    c = trends.cost(time.time())
    assert c["possible"] and c["keywords"] == ["cooking"]
    assert c["words"] == ("Uses 1 of today's 10 remaining YouTube searches (“cooking”) and a look at the 2 channels you "
                          "watch. Free: it counts against YouTube's daily allowance for your account, not money. "
                          "Nothing is sent to AI.")


def test_a_used_up_allowance_is_said_plainly_and_nothing_is_invented(world):
    trends.save_profile(keywords=["cooking"])
    fp.STATE.fail = "yt_search_quota"
    out = trends.refresh(time.time())
    assert out["problem"] == "YouTube's daily allowance for searches is used up. ClipMaker tries again tomorrow."
    v = trends.view(time.time())
    assert v["trends"] == [] and v["fetched_at"] is None and v["problem"] == out["problem"]


def test_without_youtube_or_a_niche_it_says_what_to_do(fake):
    with pytest.raises(trends.TrendsError) as e:
        trends.refresh(time.time())
    assert e.value.code == "no_niche"
    trends.save_profile(keywords=["cooking"])
    with pytest.raises(trends.TrendsError) as e:
        trends.refresh(time.time())
    assert e.value.code == "youtube_off"
    assert trends.cost(time.time())["words"] == "Connect YouTube in Accounts first."


def test_the_daily_refresh_runs_by_itself(world):
    trends.save_profile(keywords=["cooking"])
    now = time.time()
    trends.tick(now)
    trends.tick(now + 3600)  # not again within the day
    with db.db() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM trend_runs").fetchone()["n"] == 1
    trends.tick(now + trends.AUTO_EVERY + 1)
    with db.db() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM trend_runs").fetchone()["n"] == 2


def test_videos_older_than_five_weeks_are_forgotten(world):
    trends.save_profile(keywords=["cooking"])
    now = time.time()
    trends.refresh(now)
    with db.db() as conn:
        conn.execute("UPDATE trend_videos SET published_at=? WHERE video_id IN (SELECT video_id FROM trend_videos LIMIT 3)",
                     (now - 40 * 86400,))
    trends.refresh(now + 60)
    with db.db() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM trend_videos WHERE published_at<?",
                            (now - trends.KEEP,)).fetchone()["n"] == 0


# --- alerts --------------------------------------------------------------------------------------------------------

def test_alerts_for_a_sharp_rise_and_a_new_library_match_once_each(world, stew_project, monkeypatch):
    sent = []
    monkeypatch.setattr("backend.services.notify.add", lambda kind, title, body="", link="/": sent.append((title, body, link)))
    trends.save_profile(keywords=["cooking"], alerts=True)
    now = time.time()
    with db.db() as conn:  # a day ago, videos about "cooking" were much slower
        conn.execute("INSERT INTO trend_keyword_stats(keyword, at, videos, median_speed) VALUES('cooking', ?, 10, 50)",
                     (now - 86400,))
    trends.refresh(now)
    titles = [s[0] for s in sent]
    assert "“cooking” is rising sharply" in titles
    assert "A library match for “stew”" in titles
    match = next(s for s in sent if s[0].startswith("A library match"))
    assert match[1] == "You talk about it in “Sunday dinner”. Make clips from it in Trends." and match[2] == "/trends"
    n = len(sent)
    trends.refresh(now + 60)
    assert len(sent) == n  # never the same alert twice


def test_no_alerts_unless_switched_on(world, stew_project, monkeypatch):
    sent = []
    monkeypatch.setattr("backend.services.notify.add", lambda *a, **k: sent.append(a))
    trends.save_profile(keywords=["cooking"])
    trends.refresh(time.time())
    assert sent == []


# --- the niche profile ---------------------------------------------------------------------------------------------

def test_the_profile_keeps_clean_keywords_and_checks_channels(world):
    p = trends.save_profile(keywords=["  Cooking ", "cooking", "air-fryer <b>", "", "stew"], language="en", region="GB")
    assert p.keywords == ["Cooking", "air-fryer b", "stew"] and p.language == "en" and p.region == "GB"
    with pytest.raises(trends.TrendsError):
        trends.save_profile(keywords=[f"k{i}" for i in range(trends.MAX_KEYWORDS + 1)])
    with pytest.raises(trends.TrendsError):
        trends.save_profile(region="gb")
    p = trends.add_channel("https://www.youtube.com/@crumbandco")
    assert p.channels == [{"id": "UCcrumbandco000000000003", "title": "Crumb & Co", "handle": "@crumbandco"}]
    assert len(trends.add_channel("@crumbandco").channels) == 1  # not twice
    with pytest.raises(trends.TrendsError) as e:
        trends.add_channel("@nobodyhere")
    assert e.value.message == "YouTube doesn't know that channel. Check the @handle."
    assert trends.remove_channel("UCcrumbandco000000000003").channels == []


def test_keyword_suggestions_come_from_the_users_own_videos(stew_project):
    trends.save_profile(keywords=["dinner"])
    got = trends.suggest_keywords()
    assert "stew" in got and "dinner" not in [g.lower() for g in got]
    assert library._verb_like("hoped") and not library._verb_like("seed") and not library._verb_like("bread")


def test_library_matching_uses_whole_words():
    assert library._pattern("stew").search("a beef stew tonight")
    assert library._pattern("stew").search("Stews are great")
    assert not library._pattern("stew").search("the steward said")
    assert library._pattern("air fryer potatoes").search("my air-fryer potato... no: air fryer potatoes")


# --- the weekly briefing -------------------------------------------------------------------------------------------

def _resp(content, stop="end_turn", searches=0, tin=20_000, tout=600):
    usage = SimpleNamespace(input_tokens=tin, output_tokens=tout, cache_creation_input_tokens=0,
                            cache_read_input_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=searches))
    return SimpleNamespace(content=content, stop_reason=stop, usage=usage, model=briefing.model_id(), container=None)


RESULTS = {"type": "web_search_tool_result", "tool_use_id": "srv_1", "content": [
    {"type": "web_search_result", "url": "https://food.example/stew-season", "title": "Stew season is here",
     "page_age": "December 30, 2026"},
    {"type": "web_search_result", "url": "https://news.example/miso", "title": "Miso butter everywhere",
     "page_age": None},
]}
ANSWER = """TREND: One-pot stews
WHY: Several food sites covered cheap one-pot stews this week (Dec 30).
ANGLE: Show your cheapest stew in under a minute.
SOURCE: https://food.example/stew-season | 2026-12-30
SOURCE: https://made-up.example/fake | 2026-12-31

TREND: Miso butter
WHY: A recipe roundup featured miso butter.
ANGLE: Try miso butter on one thing you cook every week.
SOURCE: https://news.example/miso | 2026-12-29

TREND: Something invented
WHY: No source for this.
ANGLE: None.
SOURCE: https://invented.example/x | 2026-12-28
"""


class FakeClient:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        return self.replies.pop(0)


@pytest.fixture()
def key():
    secrets.set_api_key("sk-ant-test-key-1234567890")
    yield
    secrets.delete_api_key()


def test_the_briefing_keeps_only_dated_sources_the_search_returned(key, monkeypatch):
    db.set_setting("ai_budget", 5.0)
    fake_client = FakeClient([
        _resp([{"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "stew"}}, RESULTS],
              stop="pause_turn", searches=3),
        _resp([{"type": "text", "text": ANSWER, "citations": None}], searches=2),
    ])
    monkeypatch.setattr(briefing, "_client", lambda api_key: fake_client)
    out = briefing.run(["cooking", "dinner"], "en", "US", dt.date(2027, 1, 2))
    assert [i["topic"] for i in out["items"]] == ["One-pot stews", "Miso butter"]
    stew = out["items"][0]
    assert stew["sources"] == [{"url": "https://food.example/stew-season", "title": "Stew season is here",
                                "date": "2026-12-30"}]  # the made-up link is dropped
    assert out["items"][1]["sources"][0]["date"] == "2026-12-29"  # the date the answer gave, as the page had none
    assert out["searches"] == 5
    first, second = fake_client.calls
    assert first["tools"] == [{"type": "web_search_20260318", "name": "web_search", "max_uses": 10}]
    assert second["messages"][-1]["role"] == "assistant"  # the paused turn was resumed
    sent = first["messages"][0]["content"]
    assert "cooking, dinner" in sent and "Today is 2027-01-02." in sent
    assert "sk-ant" not in str(first)  # no key or token in what's sent
    with db.db() as conn:
        rows = conn.execute("SELECT feature, cost FROM budget_usage").fetchall()
    assert [r["feature"] for r in rows] == ["trends", "trends"]
    assert sum(r["cost"] for r in rows) == pytest.approx(out["cost"]) and out["cost"] > 0.05  # 5 searches at $0.01
    assert briefing.latest()["items"] == out["items"]


def test_the_briefing_never_starts_past_the_budget(key, monkeypatch):
    db.set_setting("ai_budget", 0.05)
    monkeypatch.setattr(briefing, "_client", lambda api_key: pytest.fail("nothing may be sent"))
    offer = trends.briefing_offer()
    assert not offer["available"] and "more than the" in offer["reason"]
    with pytest.raises(briefing.BriefingError) as e:
        briefing.run(["cooking"], "", "", dt.date(2027, 1, 2))
    assert e.value.budget


def test_the_briefing_needs_a_key():
    offer = trends.briefing_offer()
    assert not offer["available"] and offer["reason"] == "Add your Anthropic key in Settings to get a weekly Trend briefing."


def test_a_briefing_with_nothing_reliable_is_empty(key, monkeypatch):
    db.set_setting("ai_budget", 5.0)
    monkeypatch.setattr(briefing, "_client", lambda api_key: FakeClient([_resp([{"type": "text", "text": "NOTHING FOUND"}])]))
    assert briefing.run(["cooking"], "", "", dt.date(2027, 1, 2))["items"] == []


def test_the_worst_case_covers_ten_searches():
    assert briefing.worst_cost() >= briefing.MAX_SEARCHES * briefing.SEARCH_PRICE


# --- the API and "Make clips from this" ----------------------------------------------------------------------------

def test_the_screen_before_anything_is_set(client):
    r = client.get("/api/trends").json()
    assert r["profile_set"] is False and r["trends"] == [] and r["ideas"] == [] and r["fetched_at"] is None
    assert r["briefing_offer"]["available"] is False


def test_profile_and_refresh_through_the_api(client, world):
    r = client.put("/api/trends/profile", json={"keywords": ["cooking"], "region": "US"})
    assert r.status_code == 200 and r.json()["keywords"] == ["cooking"]
    assert client.put("/api/trends/profile", json={"language": "english"}).status_code == 422
    r = client.post("/api/trends/channels", json={"text": "@weeknightpots"})
    assert r.status_code == 200 and r.json()["channels"][0]["title"] == "Weeknight Pots"
    assert client.post("/api/trends/channels", json={"text": "@nobodyhere"}).status_code == 400
    assert client.get("/api/trends/refresh-cost").json()["possible"] is True
    assert client.post("/api/trends/refresh").json() == {"started": True}
    for _ in range(100):
        if not trends.state["refreshing"]:
            break
        time.sleep(0.05)
    r = client.get("/api/trends").json()
    assert [t["topic"] for t in r["trends"]][:1] == ["Stew"] and r["fetched_at"]
    assert client.post("/api/trends/briefing").status_code == 409  # no key


def test_make_clips_from_a_library_match(client, stew_project, monkeypatch):
    from backend.pipeline import runner

    queued = []
    monkeypatch.setattr(runner, "enqueue", lambda pid, kind, params=None: queued.append((pid, kind, params)))
    monkeypatch.setattr(storage, "source_file", lambda pdir: pdir / "source" / "talk.mp4")
    r = client.post(f"/api/projects/{stew_project}/moment", json={"start": 4.6, "term": "stew"})
    assert r.status_code == 200
    assert queued == [(stew_project, "more", {"count": 1, "near": {"start": 4.6, "term": "stew"}})]


def test_the_chosen_moment_becomes_a_clip_on_whole_sentences(stew_project):
    from backend.models import Candidate, ClipOptions
    from backend.pipeline import runner

    t = _transcript(STEW_TALK)
    at = t.sentences[1].start
    got = runner._moment(stew_project, t, ClipOptions(), t.duration, {"start": at + 0.2, "term": "stew"}, [])
    assert len(got) == 1
    c = got[0]
    assert c.start <= at and c.first_sentence == 1 and c.reason == "Talks about “stew”, rising in your niche this week."
    assert c.end == pytest.approx(t.sentences[c.last_sentence].end, abs=0.5)
    assert c.title and c.score > 0
    # already a clip there: nothing new
    assert runner._moment(stew_project, t, ClipOptions(), t.duration, {"start": at, "term": "stew"},
                          [Candidate(start=c.start, end=c.end)]) == []


def test_phones_can_read_trends_but_not_change_them():
    from backend.services import phone

    assert phone.allowed("GET", "/api/trends")
    assert not phone.allowed("PUT", "/api/trends/profile")
    assert not phone.allowed("POST", "/api/trends/refresh")
    assert not phone.allowed("POST", "/api/trends/briefing")


def test_niche_keywords_the_clip_talks_about_become_tags():
    from backend.api import post_text as api

    db.set_setting("trends_keywords", ["stew", "knife skills"])
    assert api._niche(["We", "made", "a", "stew", "tonight"]) == ["stew"]
    assert api._niche() == ["stew", "knife skills"]
