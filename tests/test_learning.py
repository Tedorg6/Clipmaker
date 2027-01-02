"""Learning what I keep (brief section 6.4): feedback on every clip, a small explainable model, a ranking weight
that is zero until about 30 decisions, honest words about it, and a switch and a reset."""

import random

import pytest

from backend import config, db
from backend.models import Candidate, Why, WhyPart
from backend.pipeline import runner
from backend.services import learning
from tests.test_speakers import _make_project


def _rows(n, seed=1):
    """Someone who keeps short funny clips and drops the rest."""
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        funny, short = rnd.random() < 0.4, rnd.random() < 0.5
        f = learning.features({"opening": rnd.random(), "energy": rnd.random(), "reaction": rnd.random(),
                               "completeness": rnd.random()}, "funny" if funny else "insightful", 25 if short else 50)
        out.append((f, 1 if (funny and short) or rnd.random() < 0.15 else 0, 1.0))
    return out


def test_the_weight_is_zero_until_about_30_decisions_then_grows():
    assert learning.weight_for(0) == learning.weight_for(29) == 0
    assert 0 < learning.weight_for(30) < learning.weight_for(60) < learning.weight_for(110) == learning.MAX_WEIGHT
    assert learning.weight_for(500) == learning.MAX_WEIGHT


def test_it_learns_what_is_kept_and_says_so_plainly():
    m = learning.train(_rows(80))
    short_funny = learning.features({"opening": .5, "energy": .5, "reaction": .3, "completeness": .6}, "funny", 22)
    long_insight = learning.features({"opening": .5, "energy": .5, "reaction": .3, "completeness": .6}, "insightful", 55)
    assert m.keep_chance(short_funny) > 0.45 > 0.2 > m.keep_chance(long_insight)
    assert learning.phrase(m, short_funny) == "you usually keep short funny clips"
    assert "More often keeps funny clips" in learning.summary(m) and "More often keeps short clips" in learning.summary(m)
    assert learning.train([(f, 1, 1.0) for f, _, _ in _rows(40)]) is None  # nothing dropped: nothing to learn


def test_decisions_read_the_last_word_on_each_clip(client):
    db.migrate()
    f = learning.features({}, "funny", 20)
    with db.db() as conn:
        for clip_id, kinds in {1: ["downloaded"], 2: ["downloaded", "deleted"], 3: ["thumbs_down", "thumbs_up"],
                               4: ["edited"], 5: ["exported", "thumbs_down"], 6: ["skipped"]}.items():
            for n, k in enumerate(kinds):
                conn.execute("INSERT INTO feedback(clip_id, project_id, kind, amount, features, created_at) VALUES(?,?,?,?,?,?)",
                             (clip_id, 1, k, 0.0, db.dumps(f), 1000 + clip_id * 10 + n))
    got = {i: (kept, w) for i, (_, kept, w) in enumerate(learning.decisions(), start=1)}
    assert got == {1: (1, 1.0), 2: (0, 1.0), 3: (1, 1.0), 4: (1, 0.5), 5: (0, 1.0), 6: (0, 1.0)}


def _cand(score, category="funny", length=25.0):
    parts = [WhyPart(key="opening", label="Strong opening", points=score, max_points=30, kind="good")]
    return Candidate(start=10, end=10 + length, score=score, category=category, source="free",
                     scores={"opening": 0.5, "energy": 0.5, "reaction": 0.3, "completeness": 0.6},
                     why=Why(total=score, source="free", parts=parts))


def test_blending_moves_the_ranking_and_the_parts_still_add_up(client, monkeypatch):
    db.migrate()
    m = learning.train(_rows(200))
    monkeypatch.setattr(learning, "model", lambda: m)
    up, down = learning.blend([_cand(50, "funny", 22), _cand(50, "insightful", 55)])
    assert up.score > 50 > down.score
    for c in (up, down):
        assert sum(p.points for p in c.why.parts) == pytest.approx(c.score, abs=0.11)
    learned = next(p for p in up.why.parts if p.key == "learned")
    assert learned.label == "Picked for you" and up.why.learned == "Picked for you: you usually keep short funny clips."
    assert next(p for p in down.why.parts if p.key == "learned").kind == "weak"
    # What was learned only ranks: a weak moment isn't lifted over the bar by it.
    weak = _cand(config.MIN_GOOD_SCORE - 5, "funny", 22)
    assert runner._learned([weak], runner.Transcript(language="en", duration=60))[0].score < config.MIN_GOOD_SCORE
    # Off: nothing changes.
    db.set_setting("learn_from_me", False)
    same = learning.blend([_cand(50, "funny", 22)])[0]
    assert same.score == 50 and all(p.key != "learned" for p in same.why.parts)


def test_feedback_from_the_app_and_the_reset(client, tmp_path, fake_listening):
    pid = _make_project(client, tmp_path)
    clips = client.get(f"/api/projects/{pid}").json()["clips"]
    a, b = clips[0]["id"], clips[1]["id"]
    assert client.get(f"/api/clips/{a}/download").status_code == 200
    client.get(f"/api/clips/{a}/download")  # a second download adds nothing
    assert client.put(f"/api/clips/{b}/rating", json={"rating": -1}).status_code == 200
    assert client.get(f"/api/clips/{b}").json()["rating"] == -1
    client.put(f"/api/clips/{b}/rating", json={"rating": 1})
    with db.db() as conn:
        rows = [(r["clip_id"], r["kind"]) for r in conn.execute("SELECT clip_id, kind FROM feedback ORDER BY id")]
    assert rows == [(a, "downloaded"), (b, "thumbs_up")]
    # An edit that changes the clip counts, with how much; opening the editor and saving nothing new does not.
    t = client.get(f"/api/clips/{a}/timeline").json()
    doc, version = t["document"], t["version"]
    same = client.put(f"/api/clips/{a}/timeline", json={"document": doc, "version": version}).json()
    item = doc["tracks"][0]["items"][0]
    item["sourceOut"] = round(item["sourceOut"] - 4, 3)
    client.put(f"/api/clips/{a}/timeline", json={"document": doc, "version": same["version"]})
    with db.db() as conn:
        edited = conn.execute("SELECT amount FROM feedback WHERE clip_id=? AND kind='edited'", (a,)).fetchall()
    assert len(edited) == 1 and edited[0]["amount"] > 0.05
    # A deleted clip still counts: its record keeps what the clip was like.
    assert client.delete(f"/api/clips/{b}").status_code == 200
    with db.db() as conn:
        gone = conn.execute("SELECT features FROM feedback WHERE clip_id=? AND kind='deleted'", (b,)).fetchone()
    assert gone is not None and "funny" in db.loads(gone["features"])
    status = client.get("/api/learning").json()
    assert status == {"enabled": True, "decisions": 2, "needed": 30, "weight": 0.0, "summary": []}
    assert client.post("/api/learning/reset").json()["removed"] >= 4
    assert client.get("/api/learning").json()["decisions"] == 0
    assert client.get(f"/api/clips/{a}").json()["rating"] == 0
    s = client.put("/api/settings", json={"learn_from_me": False}).json()
    assert s["learn_from_me"] is False and client.get("/api/learning").json()["enabled"] is False
