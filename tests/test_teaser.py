"""Teaser opening (brief section 6.2): the app suggests a short, whole clause from the payoff; nothing changes
until the person adds it in the editor."""

import json

from backend.models import Sentence, Signals, Transcript, Word
from backend.pipeline import teaser, transcribe


def _transcript():
    lines = [
        "So I moved to the city last spring.",
        "I didn't know anyone there at all.",
        "Then one night my neighbour knocked on the door.",
        "She was holding my cat.",
        "And honestly, that was the best night of my life!",
        "We have been friends ever since.",
    ]
    words, t = [], 1.0
    for line in lines:
        for tok in line.split():
            words.append(Word(text=tok, start=round(t, 3), end=round(t + 0.3, 3), prob=0.95))
            t += 0.36
        t += 0.6
    return Transcript(language="en", duration=t + 1, words=words, sentences=transcribe.group_sentences(words, "en"))


def test_it_suggests_a_whole_clause_from_the_payoff():
    t = _transcript()
    start = t.words[0].start
    heard = [(i, w.start - start, w.end - start) for i, w in enumerate(t.words)]
    best_at = next(i for i, w in enumerate(t.words) if w.text == "best")
    sig = Signals(jumps=[t.words[best_at + 4].end + 0.3], loudness=[-30.0] * 80)
    s = teaser.suggest(t, sig, heard, duration=heard[-1][2])
    assert s is not None
    assert s.text == "that was the best night of my life!"
    assert teaser.MIN_SECONDS <= s.source_end - s.source_start <= teaser.MAX_SECONDS
    assert s.t >= teaser.FROM_SHARE * heard[-1][2]
    assert "a big reaction right after it" in s.reasons and "ends a sentence" in s.reasons
    # Never a piece of a clause: it starts at a sentence start or after a comma, and ends at one.
    first = t.words[s.words[0]]
    prev = t.words[s.words[0] - 1]
    assert prev.text.endswith((",", ".", "!", "?")) and first.text == "that"


def test_no_teaser_for_a_short_clip_or_one_without_a_whole_line():
    t = _transcript()
    heard = [(i, w.start, w.end) for i, w in enumerate(t.words[:12])]
    assert teaser.suggest(t, None, heard, duration=5.0) is None
    one = Transcript(language="en", duration=20, words=[Word(text=f"word{i}", start=i * 0.4, end=i * 0.4 + 0.3) for i in range(40)],
                     sentences=[Sentence(id=0, text="", start=0, end=16, first_word=0, last_word=39)])
    heard = [(i, w.start, w.end) for i, w in enumerate(one.words)]
    assert teaser.suggest(one, None, heard, duration=16.0) is None  # one long run-on: no clause that fits


def test_the_editor_asks_for_a_teaser(client, tmp_path, fake_listening):
    from tests.test_speakers import _make_project

    pid = _make_project(client, tmp_path)
    clip = client.get(f"/api/projects/{pid}").json()["clips"][0]
    doc = client.get(f"/api/clips/{clip['id']}/timeline").json()["document"]
    r = client.post(f"/api/clips/{clip['id']}/teaser", json={"document": doc})
    assert r.status_code == 200, r.text
    body = r.json()
    if body["found"]:
        assert body["text"] and body["source_end"] > body["source_start"] and body["words"]
        assert body["t"] >= teaser.FROM_SHARE * 30 * 0.9
    # Asking changes nothing.
    assert client.get(f"/api/clips/{clip['id']}/timeline").json()["document"] == json.loads(json.dumps(doc))
