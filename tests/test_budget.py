"""The monthly AI budget (third brief, section 17): every request to Claude is checked before it is sent and recorded
after; at 80% the app warns, at the cap AI pauses and free mode takes over with a clear message."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import db
from backend.pipeline import select_ai
from backend.pipeline.select_ai import Pick, Picks
from backend.services import budget, proc


def _answer(tokens=(10000, 2000)):
    return SimpleNamespace(stop_reason="end_turn", model="claude-sonnet-5-5",
                           usage=SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1],
                                                 cache_creation_input_tokens=0, cache_read_input_tokens=0),
                           parsed_output=Picks(picks=[Pick(first_sentence=0, last_sentence=1, title="t", reason="r",
                                                           category="insightful", score=70, hook=7, payoff=7,
                                                           stands_alone=7, weak_point="")]))


class Client:
    def __init__(self, tokens=(10000, 2000)):
        self.sent = 0
        self.tokens = tokens
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kw):
        self.sent += 1
        return _answer(self.tokens)


@pytest.fixture(autouse=True)
def nothing_spent(client):
    with db.db() as conn:
        conn.execute("DELETE FROM budget_usage")


def _spend(dollars: float, feature: str = "clips") -> None:
    with db.db() as conn:
        conn.execute("INSERT INTO budget_usage (month, feature, model, estimated, cost, created_at) VALUES (?,?,?,?,?,?)",
                     (budget.month_of(), feature, "m", dollars, dollars, db.now()))


def test_every_request_is_recorded_with_what_the_api_reported(client):
    c = Client(tokens=(10000, 2000))
    got, cost = select_ai._request(c, "claude-sonnet-5-5", "system", "user text", proc.CancelToken(), feature="translate")
    assert c.sent == 1 and cost > 0
    with db.db() as conn:
        row = dict(conn.execute("SELECT * FROM budget_usage").fetchone())
    assert row["feature"] == "translate" and row["input_tokens"] == 10000 and row["output_tokens"] == 2000
    assert row["cost"] == pytest.approx(cost) and row["estimated"] >= row["cost"]  # allowed for the worst case
    s = client.get("/api/budget").json()
    assert s["spent"] == pytest.approx(cost, abs=1e-4) and s["cap"] == 5.0 and not s["warn"] and not s["paused"]
    assert s["by_feature"][0]["label"] == "Translations" and s["by_feature"][0]["requests"] == 1


def test_warns_at_80_percent_and_pauses_at_the_cap(client):
    _spend(3.9)
    s = client.get("/api/budget").json()
    assert not s["warn"] and s["note"] == ""
    _spend(0.2)
    s = client.get("/api/budget").json()
    assert s["warn"] and not s["paused"] and "82% of this month's AI budget" in s["note"]
    _spend(1.0)
    s = client.get("/api/budget").json()
    assert s["paused"] and "paused" in s["note"] and "free mode" in s["note"] and "raise the budget" in s["note"]


def test_nothing_is_sent_when_the_request_might_pass_the_cap(client):
    # $4.95 of $5 spent: a request whose longest answer could cost more than 5 cents isn't sent.
    _spend(4.95)
    c = Client()
    with pytest.raises(select_ai.AIError) as e:
        select_ai._request(c, "claude-sonnet-5-5", "system", "user", proc.CancelToken(), feature="titles")
    assert c.sent == 0 and e.value.budget and "AI budget of $5.00 is used up" in e.value.user_message
    # Raising the cap in Settings lets it through.
    r = client.put("/api/settings", json={"ai_budget": 10})
    assert r.status_code == 200 and r.json()["ai_budget"] == 10.0
    select_ai._request(c, "claude-sonnet-5-5", "system", "user", proc.CancelToken(), feature="titles")
    assert c.sent == 1


def test_a_budget_of_zero_turns_ai_off(client):
    client.put("/api/settings", json={"ai_budget": 0})
    assert budget.paused() and "set to $0" in budget.pause_note()
    assert client.put("/api/settings", json={"ai_budget": -1}).status_code == 422


def test_ai_features_fall_back_to_free_at_the_cap(client, monkeypatch):
    """Post text in AI mode at the cap: the clear message, and nothing sent."""
    from tests.test_post_text import _clip

    clip = _clip()
    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: "sk-ant-test")
    sent = []
    monkeypatch.setattr(select_ai, "_make_client", lambda key: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=lambda **k: sent.append(k)))))
    db.set_setting("picking_mode", "ai")
    _spend(5.0)
    r = client.post(f"/api/clips/{clip}/post-text/youtube/suggest", json={"part": "caption", "tone": "plain"})
    assert r.status_code == 409 and "AI budget of $5.00 is used up" in r.json()["detail"]["message"]
    assert "free version" in r.json()["detail"]["message"] and sent == []
    r = client.post(f"/api/clips/{clip}/post-text/youtube/suggest", json={"part": "caption", "tone": "plain", "free": True})
    assert r.status_code == 200 and r.json()["source"] == "free"


def test_the_month_turns_over(client):
    with db.db() as conn:
        conn.execute("INSERT INTO budget_usage (month, feature, model, estimated, cost, created_at) VALUES ('2020-01','clips','m',9,9,0)")
    assert not budget.paused() and budget.spent() == 0
    import datetime as dt

    assert budget.next_month_start(dt.datetime(2027, 12, 15)) == dt.date(2028, 1, 1)
