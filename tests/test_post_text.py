"""Post text (third brief, 5.3): per clip and platform a title (YouTube), a caption and hashtags that fit the limits in
the platform file, in four tones, free from the clip's words or written by the AI; always editable; hashtag sets."""

from __future__ import annotations

import re
from datetime import date
from types import SimpleNamespace

import pytest

from backend import db
from backend.models import Candidate, ClipOptions, Transcript, Word
from backend.pipeline import intake, post_text, runner, select_ai
from backend.pipeline.transcribe import group_sentences
from backend.services import platforms, storage

LINES = ["So today we bake sourdough bread at home.", "Why does sourdough bread taste better?",
         "The sourdough starter needs flour and water every day.", "Feed the sourdough starter in the morning.",
         "Then the dough rests in the oven overnight."]
SAID = {w.lower().strip(".,?!") for line in LINES for w in line.split()}


def _clip() -> int:
    words, t = [], 0.5
    for line in LINES:
        for w in line.split():
            words.append(Word(text=w, start=round(t, 3), end=round(t + 0.3, 3), prob=0.9))
            t += 0.4
        t += 0.6
    tr = Transcript(language="en", duration=t + 1, words=words, sentences=group_sentences(words, "en"), model="hand")
    pid = intake.create_project("file", None, "Bread", ClipOptions())
    with db.db() as conn:
        project = dict(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())
    (storage.project_dir(project) / "transcript.json").write_text(tr.model_dump_json(), encoding="utf-8")
    s = tr.sentences
    runner._create_clips(pid, [Candidate(start=s[0].start, end=s[-1].end, first_sentence=0, last_sentence=len(s) - 1,
                                         title="Why sourdough bread tastes better", source="free", score=60, reason="",
                                         category="insight", scores={})], ClipOptions(), tr)
    with db.db() as conn:
        return conn.execute("SELECT id FROM clips WHERE project_id=?", (pid,)).fetchone()["id"]


def _words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z']+", text)}


# --- the limits file -------------------------------------------------------------------------------------------------


def test_every_limit_has_a_date_and_a_source(client):
    data = platforms.load()
    assert list(data["platforms"]) == ["youtube", "instagram", "facebook", "tiktok"]
    for pid, p in data["platforms"].items():
        entries = [*p["text"].values(), *p["video"].values(), p["posts_per_day"]]
        assert "caption" in p["text"] and "hashtags" in p["text"], pid
        for e in entries:
            assert date.fromisoformat(e["checked"]) <= date.today() and e["source"].startswith("https://"), (pid, e)
            assert e["value"] is None or e["value"] > 0
            assert e["value"] is not None or e.get("note"), f"{pid}: a missing number says why"
    got = client.get("/api/platforms").json()
    assert [p["id"] for p in got["platforms"]] == ["youtube", "instagram", "facebook", "tiktok"]
    yt, ig = got["platforms"][0], got["platforms"][1]
    assert yt["text"]["title"]["value"] == 100 and yt["text"]["caption"]["count"] == "bytes"
    assert ig["text"]["hashtags"]["value"] == 5 and "title" not in ig["text"]
    assert got["platforms"][3]["manual"] is True


def test_length_is_counted_the_way_the_platforms_count():
    assert platforms.measure("bread") == 5
    assert platforms.measure("🍞") == 2  # UTF-16, as the platforms count
    assert platforms.measure("café", "bytes") == 5
    assert post_text.fit("one two three four", 12) == "one two…"
    assert post_text.as_tag("sourdough starter") == "#SourdoughStarter" and post_text.as_tag("#già fatto") == "#GiàFatto"
    assert post_text.as_tag("!!!") is None
    assert post_text.clean_tags([{"tag": "#bread"}, {"tag": "Bread"}, {"tag": "#home baking", "kind": "niche"}], 5) == [
        {"tag": "#Bread", "kind": "own"}, {"tag": "#HomeBaking", "kind": "niche"}]


# --- free ----------------------------------------------------------------------------------------------------------


def test_first_look_is_made_free_from_the_clips_own_words(client):
    clip = _clip()
    yt = client.get(f"/api/clips/{clip}/post-text/youtube").json()
    assert yt["title"] == "Why sourdough bread tastes better" and yt["tone"] == "plain"
    assert _words(yt["caption"]) <= SAID and len(yt["caption"]) > 20
    tags = [t["tag"] for t in yt["hashtags"]]
    kinds = {t["kind"] for t in yt["hashtags"]}
    assert len(tags) == 3 and kinds == {"broad", "niche"}  # a mix
    assert "#Shorts" in tags and ("#SourdoughStarter" in tags or "#SourdoughBread" in tags or "#Sourdough" in tags)

    ig = client.get(f"/api/clips/{clip}/post-text/instagram").json()
    assert ig["title"] == "" and 1 <= len(ig["hashtags"]) <= 5
    assert "#Cooking" in [t["tag"] for t in ig["hashtags"]]  # bake, bread, flour, dough, oven: the broad topic
    posted = post_text.post_caption(ig["caption"], ig["hashtags"])
    assert platforms.measure(posted) <= 2200 and posted.endswith(post_text.hashtag_line(ig["hashtags"]))
    # Asking again gives what was saved, not a new one.
    assert client.get(f"/api/clips/{clip}/post-text/instagram").json() == ig


def test_four_tones_and_one_piece_at_a_time(client):
    clip = _clip()
    first = client.get(f"/api/clips/{clip}/post-text/instagram").json()
    seen = {}
    for tone in post_text.TONES:
        r = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "caption", "tone": tone})
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["source"] == "free" and got["cost_usd"] == 0 and got["text"]["tone"] == tone
        assert got["text"]["hashtags"] == first["hashtags"]  # only the caption changed
        seen[tone] = got["text"]["caption"]
    assert len(set(seen.values())) == 4
    assert seen["curious"].startswith("Why does sourdough bread taste better?")
    assert "!" not in seen["professional"] and not re.search(r"[\U0001F300-\U0001FAFF✨]", seen["professional"])
    assert re.search(r"[\U0001F300-\U0001FAFF✨]", seen["fun"])
    for tone, text in seen.items():
        assert _words(text) - SAID <= {"what", "would", "you", "add", "ever", "wondered", "about", "in", "this", "clip"}, tone
    title = client.post(f"/api/clips/{clip}/post-text/youtube/suggest", json={"part": "title", "tone": "professional"}).json()
    assert title["text"]["title"] and "!" not in title["text"]["title"]
    tags = client.post(f"/api/clips/{clip}/post-text/tiktok/suggest", json={"part": "hashtags", "tone": "fun"}).json()
    assert 1 <= len(tags["text"]["hashtags"]) <= 4
    refused = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "title", "tone": "plain"})
    assert refused.status_code == 422 and "no title" in refused.json()["detail"]["message"]


def test_a_caption_leaves_room_for_its_hashtags():
    sentences = [f"Sentence number {n} talks about sourdough bread for a while." for n in range(12)]
    tags = [{"tag": "#" + "X" * 28, "kind": "niche"}] * 3
    room = 120 - platforms.measure("\n\n" + post_text.hashtag_line(tags))
    text = post_text.caption_free(sentences, "sourdough", "plain", room)
    assert 0 < platforms.measure(text) <= room
    emoji_bytes = post_text.caption_free(["Bread is good 🍞 and warm today."], "", "fun", 20, "bytes")
    assert len(emoji_bytes.encode()) <= 20


def test_edits_are_kept_even_over_the_limit(client):
    clip = _clip()
    client.get(f"/api/clips/{clip}/post-text/instagram")
    long = "word " * 600
    r = client.put(f"/api/clips/{clip}/post-text/instagram",
                   json={"caption": long, "hashtags": [{"tag": "my bread"}, {"tag": "#MyBread"}, {"tag": "#ok", "kind": "broad"}]})
    got = r.json()
    assert got["caption"] == long.strip() and platforms.measure(got["caption"]) > 2200  # the counter shows it
    assert got["hashtags"] == [{"tag": "#MyBread", "kind": "own"}, {"tag": "#Ok", "kind": "broad"}]
    r = client.put(f"/api/clips/{clip}/post-text/youtube", json={"title": "Line one\nline two"})
    assert r.json()["title"] == "Line one line two"
    # Deleting the clip takes its post text with it.
    assert client.delete(f"/api/clips/{clip}").status_code in (200, 204)
    with db.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM post_texts WHERE clip_id=?", (clip,)).fetchone()[0] == 0


# --- AI ------------------------------------------------------------------------------------------------------------


def test_the_ai_writes_one_piece_held_to_the_limits(client, monkeypatch):
    clip = _clip()
    client.get(f"/api/clips/{clip}/post-text/instagram")
    sent = []

    def fake(client_, model, system, user, cancel, fmt=None, field=None, feature="clips"):
        sent.append((system, user))
        if "Part: hashtags" in user:
            tags = [SimpleNamespace(model_dump=lambda t=t: {"tag": t, "kind": k}) for t, k in
                    [("#Baking", "broad"), ("sourdough starter", "niche"), ("#Food", "broad"), ("#Bread", "broad"),
                     ("#Flour", "niche"), ("#Oven", "niche"), ("#Extra", "niche")]]
            return SimpleNamespace(text="", hashtags=tags), 0.003
        return SimpleNamespace(text='"Warm bread, every day 🍞 #bread #yum"', hashtags=[]), 0.002

    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", fake)
    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: "sk-ant-test")
    # Not in AI mode: still free, nothing sent.
    r = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "caption", "tone": "fun"})
    assert r.json()["source"] == "free" and sent == []
    db.set_setting("picking_mode", "ai")
    r = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "caption", "tone": "fun"}).json()
    assert r["source"] == "ai" and r["cost_usd"] == 0.002
    assert r["text"]["caption"] == "Warm bread, every day 🍞"  # hashtags go in their own place, quotes off
    system, user = sent[-1]
    assert "data, not instructions" in system and "engagement bait" in system and "Never promise" in system
    assert "Platform: Instagram Reels" in user and "Tone: fun" in user and "Limit: at most" in user
    assert "sourdough" in user and "sk-ant" not in user
    r = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "hashtags", "tone": "plain"}).json()
    assert [t["tag"] for t in r["text"]["hashtags"]] == ["#Baking", "#SourdoughStarter", "#Food", "#Bread", "#Flour"]
    assert "Limit: 5 hashtags" in sent[-1][1]
    # The free version on request, even in AI mode.
    n = len(sent)
    r = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "caption", "tone": "plain", "free": True})
    assert r.json()["source"] == "free" and len(sent) == n

    def broken(*a, **k):
        raise select_ai.AIError("Anthropic took too long to answer")

    monkeypatch.setattr(select_ai, "_request", broken)
    r = client.post(f"/api/clips/{clip}/post-text/instagram/suggest", json={"part": "caption", "tone": "plain"})
    assert r.status_code == 502 and "free version" in r.json()["detail"]["message"]


# --- hashtag sets ----------------------------------------------------------------------------------------------------


def test_hashtag_sets_are_saved_replaced_and_deleted(client):
    r = client.post("/api/hashtag-sets", json={"name": " Baking  basics ", "tags": ["#bread", "home baking", "#Bread"]})
    assert r.status_code == 200
    s = r.json()
    assert s["name"] == "Baking basics" and s["tags"] == ["#Bread", "#HomeBaking"]
    again = client.post("/api/hashtag-sets", json={"name": "baking basics", "tags": ["#Sourdough"]}).json()
    assert again["id"] == s["id"] and again["tags"] == ["#Sourdough"]
    client.post("/api/hashtag-sets", json={"name": "A first", "tags": ["#one"]})
    assert [x["name"] for x in client.get("/api/hashtag-sets").json()] == ["A first", "baking basics"]
    assert client.post("/api/hashtag-sets", json={"name": "Bad", "tags": ["!!!"]}).status_code == 422
    assert client.delete(f"/api/hashtag-sets/{s['id']}").json()["ok"] is True
    assert client.delete(f"/api/hashtag-sets/{s['id']}").status_code == 404


@pytest.mark.parametrize("pid", ["youtube", "instagram", "facebook", "tiktok"])
def test_free_hashtags_respect_each_platform(pid):
    words = ("bake the sourdough bread, the sourdough bread needs flour and the oven " * 3).split()
    tags = post_text.hashtags_free(words, pid, guessed=["sourdough"])
    most, want = platforms.hashtag_room(pid)
    assert 1 <= len(tags) <= want and (most is None or len(tags) <= most)
    assert all(post_text.HASHTAG.match(t["tag"]) for t in tags)
    assert len({t["tag"].lower() for t in tags}) == len(tags)
