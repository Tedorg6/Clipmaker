"""Milestone 11: the smart tools. Filler words and stumbles, pauses measured on the sound, fit to length (free
scoring and the AI's choice, checked), key words for the captions, title ideas, and the jump-cut zoom."""

from __future__ import annotations

import subprocess

import numpy as np
import pytest

from backend import db
from backend.models import MediaInfo, Transcript, Word
from backend.pipeline import captions, select_ai, smart
from backend.pipeline.transcribe import group_sentences
from backend.services import ffmpeg, storage
from tests.test_timeline_api import clip_id  # noqa: F401  (fixture)

W = smart.ClipWord


def words_of(text: str, gap: float = 0.1, length: float = 0.4) -> list[smart.ClipWord]:
    out, t = [], 0.0
    for n, w in enumerate(text.split()):
        out.append(W(n, w, round(t, 3), round(t + length, 3)))
        t += length + gap
    return out


# --- filler words ------------------------------------------------------------------------------------------


def test_filler_sounds_and_stumbles_are_found():
    found = smart.find_fillers(words_of("So um I I think, uh, the the answer is very very simple. Hmm, I was I was there"))
    got = [(f.kind, f.text, f.words) for f in found]
    assert got == [("filler", "um", [1]), ("repeat", "I", [2]), ("filler", "uh", [5]), ("repeat", "the", [6]),
                   ("filler", "Hmm", [13]), ("repeat", "I was", [14, 15])]
    assert found[0].before == "So" and found[0].after.startswith("I I think")


def test_like_so_and_words_doubled_on_purpose_are_left_alone():
    assert smart.find_fillers(words_of("it was like so so good like really really good")) == []
    assert smart.find_fillers(words_of("no no no, bye bye")) == []
    assert smart.find_fillers(words_of("Stop. Stop. Please")) == []  # two sentences, meant
    late = [W(0, "great", 0, 0.4), W(1, "great", 2.0, 2.4)]  # a long break between: a new thought, not a stumble
    assert smart.find_fillers(late) == []


# --- pauses --------------------------------------------------------------------------------------------------

RATE = smart.RATE


def tone_with_gaps(length: float, on: list[tuple[float, float]], level: float = 0.3) -> np.ndarray:
    t = np.arange(int(length * RATE)) / RATE
    x = np.zeros_like(t)
    for a, b in on:
        m = (t >= a) & (t < b)
        x[m] = level * np.sin(2 * np.pi * 220 * t[m])
    return x.astype(np.float32) + np.random.default_rng(1).normal(0, 1e-4, len(t)).astype(np.float32)


def spoken(times: list[tuple[float, float]], piece: int = 0, source_in: float = 0.0, start: float = 0.0):
    return [smart.Spoken(n, f"w{n}", piece, a, b, start + a - source_in, start + b - source_in) for n, (a, b) in enumerate(times)]


def test_pauses_are_measured_on_the_sound_and_keep_a_natural_gap():
    # Words at 0.5-1.0, 1.1-1.6, then 1.2 s of quiet, 2.8-3.3, 3.4-3.9; quiet to the end at 5.0.
    times = [(0.5, 1.0), (1.1, 1.6), (2.8, 3.3), (3.4, 3.9)]
    piece = smart.Piece(0, 0.0, 5.0, 1.0, tone_with_gaps(5.0, times))
    found = smart.find_pauses(spoken(times), {0: piece}, 0, 0, min_length=0.6)
    assert [p.where for p in found] == ["middle", "end"]  # the 0.5 s before the first word is under 0.6
    mid, end = found
    assert abs(mid.length - 1.2) < 0.05 and abs(mid.t - 1.6) < 0.03
    (a, b), = mid.cuts
    assert abs(a - (1.6 + smart.NATURAL_GAP / 2)) < 0.03 and abs(b - (2.8 - smart.NATURAL_GAP / 2)) < 0.03
    assert abs(mid.saves - (1.2 - smart.NATURAL_GAP)) < 0.05
    assert abs(end.cuts[0][0] - (3.9 + smart.TAIL)) < 0.03 and end.cuts[0][1] == 5.0
    # A shorter limit finds the quiet before the first word too, keeping a moment before it.
    first = smart.find_pauses(spoken(times), {0: piece}, 0, 0, min_length=0.3)[0]
    assert first.where == "start" and first.cuts[0][0] == 0.0 and abs(first.cuts[0][1] - (0.5 - smart.LEAD_IN)) < 0.03
    # A longer one finds nothing.
    assert smart.find_pauses(spoken(times), {0: piece}, 0, 0, min_length=2.0) == []


def test_a_word_said_quietly_is_not_taken_for_quiet():
    # A soft word at 2.0-2.4 that the transcript missed, 15 dB under the others: the 1.2 s between the words
    # around it is not one quiet stretch, so nothing is cut over it.
    times = [(0.5, 1.0), (1.1, 1.6), (2.8, 3.3)]
    x = tone_with_gaps(4.0, times) + tone_with_gaps(4.0, [(2.0, 2.4)], level=0.05)
    found = smart.find_pauses(spoken(times), {0: smart.Piece(0, 0.0, 4.0, 1.0, x)}, 0, 0, min_length=0.5)
    assert [p.where for p in found if p.where == "middle"] == []
    silent = smart.find_pauses(spoken(times), {0: smart.Piece(0, 0.0, 4.0, 1.0, tone_with_gaps(4.0, times))}, 0, 0, min_length=0.5)
    assert [p.where for p in silent if p.where == "middle"] == ["middle"]  # without it, that's a pause


def test_a_pause_over_a_cut_counts_both_sides():
    # Piece 0 plays 0-2.2 (words end at 1.6), piece 1 plays 10-12 (words start at 10.7): 0.6 + 0.7 s of quiet.
    a = smart.Piece(0, 0.0, 2.2, 1.0, tone_with_gaps(2.2, [(0.0, 0.5), (1.1, 1.6)]))
    b = smart.Piece(1, 10.0, 12.0, 1.0, tone_with_gaps(2.0, [(0.7, 1.2), (1.3, 2.0)]))
    words = spoken([(0.0, 0.5), (1.1, 1.6)]) + [smart.Spoken(9, "x", 1, 10.7, 11.2, 2.9, 3.4), smart.Spoken(10, "y", 1, 11.3, 12.0, 3.5, 4.2)]
    found = smart.find_pauses(words, {0: a, 1: b}, 0, 1, min_length=1.0)
    assert len(found) == 1
    p = found[0]
    assert abs(p.length - 1.3) < 0.05 and abs(p.t - 1.6) < 0.03
    (t0, t1), (h0, h1) = p.cuts
    assert abs(t0 - (1.6 + smart.NATURAL_GAP / 2)) < 0.03 and t1 == 2.2
    assert h0 == 10.0 and abs(h1 - (10.7 - smart.NATURAL_GAP / 2)) < 0.03


# --- fit to length -------------------------------------------------------------------------------------------


def sentences_of(texts: list[str], each: float = 4.0) -> tuple[list[smart.ClipSentence], float]:
    words, sentence_of, t, n = [], {}, 0.0, 0
    for k, text in enumerate(texts):
        ws = text.split()
        step = (each - 0.5) / len(ws)
        for j, w in enumerate(ws):
            words.append(W(n, w, round(t + j * step, 3), round(t + (j + 1) * step - 0.05, 3)))
            sentence_of[n] = k
            n += 1
        t += each
    return smart.clip_sentences(words, sentence_of, t), t


TALK = [
    "Here is the secret to great bread.",
    "Um, well, you know, uh, yeah.",
    "My grandmother baked 300 loaves a week in Paris.",
    "I mean it was, like, a thing.",
    "The trick is the long cold rise.",
    "Okay.",
    "That is why her bread tasted better than anything.",
]


def test_fit_to_length_keeps_the_hook_and_payoff_and_drops_the_least_first():
    ss, duration = sentences_of(TALK)
    assert duration == 28 and [s.fixed for s in ss] == ["hook", "", "", "", "", "", "payoff"]
    assert all(s.saves == 4.0 for s in ss)
    smart.fit_free(ss, duration, 20)
    dropped = [s.n for s in ss if s.drop]
    assert dropped == [1, 5] and smart.length_after(ss, duration) == 20  # filler and "Okay." go first
    smart.fit_free(ss, duration, 12)
    assert [s.n for s in ss if s.drop] == [1, 3, 4, 5] and smart.length_after(ss, duration) == 12
    assert not ss[0].drop and not ss[-1].drop  # never the hook or the payoff
    smart.fit_free(ss, duration, 4)  # can't get there: everything but the hook and payoff goes
    assert smart.length_after(ss, duration) == 8 and not ss[0].drop and not ss[-1].drop


def test_drops_that_turn_out_not_to_be_needed_are_taken_back():
    ss, duration = sentences_of(["Hook here now.", "Okay.", "Short.", "A long and very useful sentence here.", "End of it."],
                                each=2.0)
    ss[3].saves = 6.0  # this one takes long
    duration = 12.0
    smart.fit_free(ss, duration, 6.5)
    assert [s.n for s in ss if s.drop] == [3]  # one long drop does it; the short weak ones come back


def test_a_long_sentence_is_not_dropped_when_a_short_one_is_enough():
    ss, duration = sentences_of(["Quarter of the brothels.", "He hoped there would be stew for dinner with turnips and carrots.",
                                 "Stuffed into you, his belly counseled him.", "After nightfall the lamps would light up."], each=3.0)
    ss[1].saves, ss[2].saves, ss[3].saves = 12.0, 4.0, 6.0
    duration = 25.0
    smart.fit_free(ss, duration, 24)
    assert [s.n for s in ss if s.drop] == [2] and smart.length_after(ss, duration) == 21  # not 13 s
    smart.fit_free(ss, duration, 14)
    assert [s.n for s in ss if s.drop] == [1] and smart.length_after(ss, duration) == 13


def test_auto_drops_only_what_adds_little_and_brings_long_clips_to_a_minute():
    ss, duration = sentences_of(TALK)
    smart.fit_auto(ss, duration)
    assert [s.n for s in ss if s.drop] == [1, 5] and smart.length_after(ss, duration) == 20
    ss, duration = sentences_of(TALK * 3)
    smart.fit_auto(ss, duration)
    assert smart.length_after(ss, duration) <= 60 and not ss[0].drop and not ss[-1].drop


def test_the_ai_choice_of_sentences_is_checked(monkeypatch):
    ss, duration = sentences_of(TALK)
    sent = {}

    def fake(client, model, system, user, cancel, fmt=None, field="picks", feature="clips"):
        sent.update(system=system, user=user)
        assert fmt is smart.Drop and field == "drop"
        return [0, 3, 6, 42, 3, 5], 0.003  # the hook, fine, the payoff, not sent, repeated, fine

    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", fake)
    _, cost = smart.fit_ai(ss, duration, 20, model="m", api_key="k")
    assert cost == 0.003 and [s.n for s in ss if s.drop] == [3, 5]
    assert "data, not instructions" in sent["system"] and "(hook, keep)" in sent["user"]
    assert sent["user"].splitlines()[2].startswith("0 [4.0s] (hook, keep) Here is the secret")


# --- key words -----------------------------------------------------------------------------------------------


def test_key_words_are_numbers_and_names_first():
    ws = words_of("so I went to Paris with the family and we ate 300 croissants in the morning it was great", gap=0.4)
    got = {ws[i].text for i in smart.guess_keywords(ws)}
    assert {"Paris", "300"} <= got
    assert not got & {"so", "I", "went", "to", "with", "the", "and", "we", "it", "was", "in"}


def test_the_ai_key_words_and_emoji_are_checked(monkeypatch):
    ws = words_of("um the pizza in Naples costs 5 euros")
    known = {"🍕": "🍕", "💶": "💶"}

    def fake(client, model, system, user, cancel, fmt=None, field="picks", feature="clips"):
        assert fmt is smart.KeywordAnswer and field is None and "data, not instructions" in system
        return smart.KeywordAnswer(keywords=[2, 4, 0, 99, 4], emoji=[smart.EmojiPick(word=2, emoji="🍕"),
                                   smart.EmojiPick(word=2, emoji="💶"), smart.EmojiPick(word=77, emoji="🍕"),
                                   smart.EmojiPick(word=6, emoji="not an emoji")]), 0.001

    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", fake)
    keys, picks, cost = smart.keywords_ai(ws, model="m", api_key="k", known_emoji=known.get)
    assert keys == [2, 4] and picks == [(2, "🍕")] and cost == 0.001  # never "um", only words sent, one emoji a word


def test_free_hook_titles_only_use_what_the_clip_says():
    sentences = ["So, um, here is the thing about sleep.", "Most people get it wrong every single night.",
                 "Why do we wake up at 3 am?", "The answer is your room is too warm.", "Yeah."]
    titles = smart.titles_free(sentences, topic="sleep")
    assert len(titles) == 3 and len({t.lower() for t in titles}) == 3
    said = {bare(w) for s in sentences for w in s.split()}
    for t in titles:
        assert len(t) <= smart.TITLE_MAX
        assert all(bare(w) in said for w in t.replace("…", " ").split() if bare(w)), t  # nothing the clip doesn't say
    assert "Why do we wake up at 3 am?" in titles  # its question
    assert any(t.startswith("Sleep: ") for t in titles) or any("sleep" in t.lower() for t in titles)
    assert not any(t.lower().startswith(("so", "um")) for t in titles)  # no filler in front
    assert smart.titles_free(["Yeah.", "Okay."]) == []  # nothing to make a title of
    assert smart.titles_free(["This is the only line we have here."]) == ["This is the only line we have here"]


def test_titles_are_cleaned_and_checked(monkeypatch):
    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", lambda *a, **k: (['"The Secret To Bread" #baking', "the secret to bread",
                                                                  "x" * 200, "  Why grandma's bread wins  "], 0.002))
    titles, cost = smart.titles_ai("words", model="m", api_key="k")
    assert titles == ["The Secret To Bread", "x" * smart.TITLE_MAX, "Why grandma's bread wins"] and cost == 0.002


# --- key words in the export's captions ------------------------------------------------------------------------


def test_key_words_are_drawn_in_their_colour_in_every_style():
    t = Transcript(language="en", words=[Word(text=w, start=n * 0.5, end=n * 0.5 + 0.4) for n, w in enumerate("we baked 300 loaves".split())])
    for preset in ("bold", "karaoke", "typewriter"):
        style = captions.CaptionStyle(preset=preset, keyword_color="#22CC88")
        lay = captions.layout(t, 0, 2.0, 1080, 1920, style)
        lay.keywords = [2]
        ass = captions.build_ass(lay, style)
        green = "&H0088CC22"
        if preset == "karaoke":
            assert f"{{\\2c{green}}}300{{\\2c&H00FFFFFF}}" in ass
        else:
            # Waiting in its colour, then the highlight while said; the colour is set back by hand, never \r.
            assert f"{{\\1c{green}}}300{{\\1c&H00FFFFFF}}" in ass and "\\r}" not in ass
            assert "{\\1c&H000AD6FF" in ass and "300" in ass


# --- the routes ----------------------------------------------------------------------------------------------

SCRIPT = [
    ("Here is the secret to great bread.", 1.2),
    ("Um, you you need time.", 0.2),
    ("Honestly it is like so simple.", 0.8),
    ("My grandmother baked 300 loaves in Paris.", 0.2),
    ("That is the whole trick.", 1.0),
]


def bare(word: str) -> str:
    return "".join(ch for ch in word.lower() if ch.isalnum() or ch == "'")


def _talk(clip: int) -> tuple[list[Word], float]:
    """A preview copy whose sound is on only while words are said, and the words (see SCRIPT: each sentence
    with the quiet after it)."""
    with db.db() as conn:
        pid = conn.execute("SELECT project_id FROM clips WHERE id=?", (clip,)).fetchone()["project_id"]
        project = dict(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())
    pdir = storage.project_dir(project)
    (pdir / "preview").mkdir(exist_ok=True)
    words, t = [], 0.3
    for text, quiet in SCRIPT:
        for w in text.split():
            words.append(Word(text=w, start=round(t, 3), end=round(t + 0.35, 3), prob=0.9))
            t += 0.45
        t += quiet - 0.1
    seconds = round(t + 0.2, 2)
    on = "+".join(f"between(t,{w.start},{w.end})" for w in words)
    subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=30:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=300:sample_rate=44100:duration={seconds}",
                    "-filter_complex", f"[1:a]volume='0.5*gt({on},0)':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-c:a", "pcm_s16le", "-pix_fmt", "yuv420p",
                    str(pdir / "preview" / "preview.mov")], check=True)
    subprocess.run([ffmpeg.tools().ffmpeg, "-v", "error", "-y", "-i", str(pdir / "preview" / "preview.mov"), "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", str(pdir / "preview" / "preview.mp4")], check=True)
    tr = Transcript(language="en", duration=seconds, words=words, sentences=group_sentences(words, "en"), model="hand")
    (pdir / "transcript.json").write_text(tr.model_dump_json(), encoding="utf-8")
    media = MediaInfo(duration=seconds, width=320, height=180, coded_width=320, coded_height=180, fps=30, has_audio=True)
    (pdir / "media.json").write_text(media.model_dump_json(), encoding="utf-8")
    with db.db() as conn:
        conn.execute("UPDATE clips SET start=0, end=?, orig_start=0, orig_end=? WHERE id=?", (seconds, seconds, clip))
    return words, seconds


def _doc(client, clip: int, pieces: list[tuple[float, float]]) -> dict:
    doc = client.get(f"/api/clips/{clip}/timeline").json()["document"]
    main = doc["tracks"][0]
    first = main["items"][0]
    items, t = [], 0.0
    for n, (a, b) in enumerate(pieces):
        items.append({**first, "id": f"p{n}", "start": t, "sourceIn": a, "sourceOut": b, "transitionOut": None})
        t += b - a
    main["items"] = items
    doc["duration"] = t
    return doc


def test_the_routes_find_fillers_and_pauses(client, clip_id):  # noqa: F811
    words, seconds = _talk(clip_id)
    doc = _doc(client, clip_id, [(0.0, seconds)])
    r = client.post(f"/api/clips/{clip_id}/find-fillers", json={"document": doc})
    assert r.status_code == 200, r.text
    got = [(f["kind"], f["text"], f["words"]) for f in r.json()["fillers"]]
    assert got == [("filler", "Um", [7]), ("repeat", "you", [8])]  # never "like" or "so" (words 16, 17)

    r = client.post(f"/api/clips/{clip_id}/find-pauses", json={"document": doc, "min_length": 0.6})
    assert r.status_code == 200, r.text
    out = r.json()
    lengths = [round(p["length"], 1) for p in out["pauses"]]
    assert [p["where"] for p in out["pauses"]] == ["middle", "middle", "end"] and lengths[0] >= 1.1 and lengths[1] >= 0.7
    first = out["pauses"][0]
    end_of_bread = words[6].end
    assert abs(first["t"] - end_of_bread) < 0.1 and first["before"].endswith("bread.") and first["after"].startswith("Um,")
    a, b = first["cuts"][0]
    assert end_of_bread < a < b < words[7].start  # inside the quiet: no word is touched
    assert out["saves"] == pytest.approx(sum(p["saves"] for p in out["pauses"]), abs=0.01)
    longer = client.post(f"/api/clips/{clip_id}/find-pauses", json={"document": doc, "min_length": 1.5}).json()
    assert longer["pauses"] == []
    bad = client.post(f"/api/clips/{clip_id}/find-pauses", json={"document": doc, "min_length": 5})
    assert bad.status_code == 422

    # Cut in the middle of the long quiet: the two sides count as one pause.
    mid = (words[6].end + words[7].start) / 2
    split = _doc(client, clip_id, [(0.0, mid), (mid, seconds)])
    over = [p for p in client.post(f"/api/clips/{clip_id}/find-pauses", json={"document": split, "min_length": 1.0}).json()["pauses"]
            if p["where"] == "middle"]
    assert len(over) == 1 and len(over[0]["cuts"]) == 2 and over[0]["cuts"][0][1] == pytest.approx(mid, abs=1e-3)


def test_the_route_fits_to_length(client, clip_id, monkeypatch):  # noqa: F811
    words, seconds = _talk(clip_id)
    doc = _doc(client, clip_id, [(0.0, seconds)])
    r = client.post(f"/api/clips/{clip_id}/fit-length", json={"document": doc, "target": 10})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == "scoring" and len(out["sentences"]) == 5
    assert [s["fixed"] for s in out["sentences"]] == ["hook", "", "", "", "payoff"]
    assert not out["sentences"][0]["drop"] and not out["sentences"][-1]["drop"]
    assert out["length_after"] <= 10 + 0.5 or "as short as it gets" in out["note"]
    assert out["sentences"][1]["drop"]  # "Um, you you need time." goes first
    assert out["sentences"][1]["words"] == [7, 8, 9, 10, 11]
    already = client.post(f"/api/clips/{clip_id}/fit-length", json={"document": doc, "target": 60}).json()
    assert not any(s["drop"] for s in already["sentences"]) and "already" in already["note"]
    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: None)
    auto = client.post(f"/api/clips/{clip_id}/fit-length", json={"document": doc, "use_ai": True}).json()
    assert auto["target"] is None and "No Anthropic key" in auto["note"]


def test_the_routes_for_key_words_and_titles(client, clip_id, monkeypatch):  # noqa: F811
    _talk(clip_id)
    doc = _doc(client, clip_id, [(0.0, 30.0)])
    out = client.post(f"/api/clips/{clip_id}/keywords", json={"document": doc}).json()
    assert out["source"] == "words"
    assert {"300", "Paris"} <= {k["text"].strip(".") for k in out["keywords"]}
    # Without AI: three ideas made of the clip's own words, free.
    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: None)
    free = client.post(f"/api/clips/{clip_id}/hook-titles", json={"document": doc}).json()
    assert free["source"] == "free" and free["cost_usd"] == 0 and len(free["titles"]) == 3
    said = {bare(w) for text, _ in SCRIPT for w in text.split()} | {"fixed"}  # the clip's captions correct word 4 to "fixed"
    for t in free["titles"]:
        assert len(t) <= smart.TITLE_MAX and all(bare(w) in said for w in t.replace("…", " ").split() if bare(w)), t
    assert free["titles"][0] == "Here is the secret fixed great bread"  # the words as the captions show them
    # A key alone isn't AI mode: AI picking has to be on too.
    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: "sk-ant-test")
    assert client.post(f"/api/clips/{clip_id}/hook-titles", json={"document": doc}).json()["source"] == "free"
    db.set_setting("picking_mode", "ai")

    seen = {}

    def fake(client_, model, system, user, cancel, fmt=None, field="picks", feature="clips"):
        seen["user"] = user
        return ["Grandma's 300-loaf secret", "The cold rise trick", "Why her bread won"], 0.0012

    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: "sk-ant-test")
    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", fake)
    titles = client.post(f"/api/clips/{clip_id}/hook-titles", json={"document": doc}).json()
    assert titles == {"titles": ["Grandma's 300-loaf secret", "The cold rise trick", "Why her bread won"], "cost_usd": 0.0012, "source": "ai"}
    assert "Never promise" in smart.TITLE_SYSTEM and "data, not instructions" in smart.TITLE_SYSTEM
    # The free ones can still be asked for in AI mode, without a cost.
    assert client.post(f"/api/clips/{clip_id}/hook-titles", json={"document": doc, "free": True}).json()["source"] == "free"
    assert seen["user"].startswith("Here is the secret ") and "300 loaves" in seen["user"]  # as the captions show them

    def broken(*a, **k):
        raise select_ai.AIError("Anthropic took too long to answer")

    monkeypatch.setattr(select_ai, "_request", broken)
    failed = client.post(f"/api/clips/{clip_id}/hook-titles", json={"document": doc})
    assert failed.status_code == 502 and "took too long" in failed.json()["detail"]["message"]


def test_key_words_reach_the_caption_layout(client, clip_id):  # noqa: F811
    _talk(clip_id)
    doc = _doc(client, clip_id, [(0.0, 30.0)])
    capt = next(t for t in doc["tracks"] if t["kind"] == "captions")
    capt["keywords"] = [26]
    capt["style"]["preset"] = "bold"
    r = client.post(f"/api/clips/{clip_id}/timeline-captions", json={"document": doc})
    assert r.status_code == 200, r.text
    lay = r.json()
    assert [lay["sources"][str(n)] for n in lay["keywords"]] == [26]
