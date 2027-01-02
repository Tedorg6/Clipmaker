"""Who is speaking (brief section 6.1): tidying the voice finder's turns, giving words and sentences their
speaker, names, the clip filter's shares, framing that follows the voice, and the pipeline step. The real voice
finder runs only in the test marked network and model."""

import json

import numpy as np
import pytest

from backend import db
from backend.models import Transcript, Word
from backend.pipeline import framing, select_ai, select_free, speakers
from backend.pipeline.transcribe import group_sentences
from tests.fixtures import make_transcript


def _turns_by_sentence(t: Transcript, pattern=(0, 1)) -> list[tuple[float, float, int]]:
    return [(s.start - 0.05, s.end + 0.05, pattern[n % len(pattern)]) for n, s in enumerate(t.sentences)]


# --- tidying and assigning -------------------------------------------------------------------------

def test_tidy_numbers_voices_in_order_folds_tiny_ones_and_joins_short_gaps():
    raw = [(0.0, 5.0, 7), (5.2, 9.0, 7), (9.1, 9.3, 3), (9.5, 20.0, 2), (20.5, 30.0, 7)]
    out = speakers.tidy(raw)
    # 7 speaks first so it is 0; 3 talks for 0.2 s of 30 so it joins its nearest real neighbour; the same voice
    # after a 0.2 s pause is one turn.
    assert out[0] == (0.0, 9.3, 0)
    assert {k for _, _, k in out} == {0, 1}
    assert out[-1] == (20.5, 30.0, 0)
    assert speakers.tidy([]) == []


def test_assign_gives_words_sentences_and_speakers():
    t = make_transcript(60)
    turns = _turns_by_sentence(t)
    out = speakers.assign(t, turns, {1: "Sam"})
    assert out.speakers_checked
    assert [sp.id for sp in out.speakers] == [0, 1]
    assert out.speakers[1].label == "Sam" and out.speakers[0].label == "Speaker 1"
    assert out.speakers[0].color != out.speakers[1].color
    assert all(w.speaker is not None for w in out.words)
    assert [s.speaker for s in out.sentences[:4]] == [0, 1, 0, 1]
    assert len(out.words) == len(t.words), "caption edits keep pointing at the same words"
    assert out.turns and out.turns[0][2] == 0


def test_a_new_voice_starts_a_new_sentence_even_without_a_full_stop():
    words = [Word(text=w, start=i * 0.4, end=i * 0.4 + 0.3, speaker=0 if i < 4 else 1)
             for i, w in enumerate("so what did you do then we left early".split())]
    sentences = group_sentences(words, "en")
    assert [s.text for s in sentences] == ["so what did you", "do then we left early"]
    assert [s.speaker for s in sentences] == [0, 1]


def test_shares_and_turns_inside_a_clip():
    t = speakers.assign(make_transcript(60), [(0.0, 20.0, 0), (20.0, 60.0, 1)])
    got = dict(speakers.shares(t, 10.0, 40.0))
    assert set(got) == {0, 1} and got[1] > got[0] and abs(sum(got.values()) - 1) < 0.01
    assert speakers.turns_between(t, 10.0, 40.0) == [(0.0, 10.0, 0), (10.0, 30.0, 1)]
    assert speakers.label(t, 1) == "Speaker 2"


# --- framing follows the voice ---------------------------------------------------------------------

W, H = 1920, 1080
FPS = framing.SAMPLE_FPS


def _samples(seconds, faces_at):
    times = [round(i / FPS, 3) for i in range(int(seconds * FPS))]
    rng = np.random.default_rng(2)
    out = []
    for t in times:
        faces = []
        for x, y, h, talk in faces_at(t):
            mouth = (np.full((12, 24), 100) + rng.integers(0, 1 + int(talk * 120), size=(12, 24))).astype(np.uint8)
            faces.append(framing.Face(x=x, y=y, w=h * 0.8, h=h, mouth=mouth))
        out.append(faces)
    return framing.Samples(times=times, faces=out)


def _x_at(plan, t):
    seg = next(s for s in plan.segments if s.start <= t <= s.end)
    x = seg.keys[0].x
    for k in seg.keys:
        if k.t <= t - seg.start:
            x = k.x
    return x


def _busy_listener(t):
    # Two people too far apart for one frame (and one of them off screen for a moment, so no split screen).
    # The first talks for 6 s; then the second talks while the first laughs along, lips moving even more.
    a = 0.5 if t < 6 else 0.6
    b = 0.02 if t < 6 else 0.5
    out = [(400, 500, 300, a)]
    if t < 2 or t > 4:
        out.append((1600, 500, 300, b))
    return out


def test_framing_follows_the_voice_not_the_busiest_lips():
    s = _samples(12, _busy_listener)
    turns = [(0.0, 6.0, 0), (6.0, 12.0, 1)]
    plan = framing.plan_from_faces(s, W, H, 1080, 1920, 12, [], mode="face", turns=turns)
    assert _x_at(plan, 5) < W / 2, "the first voice's face while they talk"
    assert _x_at(plan, 10) > W / 2, "then the second voice's face, though the first one's lips move more"
    # Without knowing who speaks, it can only go by lips, and stays on the laughing listener.
    lips = framing.plan_from_faces(s, W, H, 1080, 1920, 12, [], mode="face")
    assert _x_at(lips, 10) < W / 2


def test_voices_are_matched_to_faces_by_their_lips():
    # Both always on screen; each one's lips move a little more while their voice is heard.
    s = _samples(12, lambda t: [(400, 500, 300, 0.45 if t < 6 else 0.15), (1600, 500, 300, 0.15 if t < 6 else 0.45)])
    tracks = framing.main_tracks(framing.link_tracks(s), H)
    speaking = framing.speaking_at([(0.0, 6.0, 0), (6.0, 12.0, 1)], s.times)
    left = next(t.id for t in tracks if np.median([f.x for f in t.points.values()]) < W / 2)
    right = next(t.id for t in tracks if t.id != left)
    assert framing.match_voices(tracks, speaking) == {0: left, 1: right}
    # A voice nobody's lips follow (someone off screen) is not given a face.
    off = framing.speaking_at([(0.0, 4.0, 0), (4.0, 8.0, 2), (8.0, 12.0, 1)], s.times)
    assert 2 not in framing.match_voices(tracks, off)
    assert framing.speaking_at(None, [0.0, 1.0]) == [None, None]


# --- picking: exchanges and their edges ------------------------------------------------------------

def _dialogue() -> Transcript:
    """An interviewer (0) asks, the guest (1) answers at length, then the interviewer asks the next question."""
    lines = [
        (0, "Welcome back to the show everyone, today we are talking about money."),
        (0, "We have a lot to get through so let's go."),
        (0, "Why do most people never manage to save anything at all?"),
        (1, "Honestly it comes down to one habit that almost nobody talks about."),
        (1, "People wait to see what is left at the end of the month before saving."),
        (1, "If you move the money on payday you never miss it, and it adds up quickly."),
        (1, "That single change doubled what my clients kept within a year."),
        (0, "And what about people who earn very little, what should they do?"),
        (1, "Start with a tiny amount, the amount matters far less than the habit."),
        (1, "Even five a week builds the muscle and the rest follows later."),
        (0, "That is really useful advice for everyone listening today."),
    ]
    words, t = [], 1.0
    for who, line in lines:
        for tok in line.split():
            words.append(Word(text=tok, start=round(t, 3), end=round(t + 0.3, 3), speaker=who))
            t += 0.38
        t += 0.9
    return Transcript(language="en", duration=t + 2, words=words, sentences=group_sentences(words, "en"),
                      speakers=[], turns=[])


def _signals(duration):
    from backend.models import Signals

    n = int(duration / 0.5) + 1
    return Signals(step=0.5, loudness=[-25.0] * n, motion=[0.1] * n)


def _cand(cands, first, last):
    return next(c for c in cands if c.first_sentence == first and c.last_sentence == last)


def test_a_question_and_its_whole_answer_scores_as_an_exchange():
    t = _dialogue()
    cands = select_free.select_free(t, _signals(t.duration), 10, 60, 0, t.duration)
    whole = _cand(cands, 2, 6)
    keys = {p.key for p in whole.why.parts}
    assert "exchange" in keys and "mid_answer" not in keys and "before_answer" not in keys
    # Starting mid-answer, and stopping on the next question before its answer, are named weak points.
    assert "mid_answer" in {p.key for p in _cand(cands, 4, 6).why.parts}
    assert "before_answer" in {p.key for p in _cand(cands, 3, 7).why.parts}
    assert whole.score > _cand(cands, 4, 6).score and whole.score > _cand(cands, 3, 7).score


def test_every_score_is_the_sum_of_its_parts():
    t = _dialogue()
    for c in select_free.select_free(t, _signals(t.duration), 10, 60, 0, t.duration):
        assert c.why is not None and c.why.total == c.score
        total = sum(p.points for p in c.why.parts)
        assert c.why.capped or abs(total - c.score) < 0.15, (c.first_sentence, c.last_sentence)
        assert all(p.label for p in c.why.parts)
        # A weak opening always says why it is weak, not only what is fine about it.
        opening = next(p for p in c.why.parts if p.key == "opening")
        if opening.kind == "weak":
            assert any(r in opening.detail for r in ("needs what was said before", "filler", "pause", "no question")), opening.detail


def test_the_ai_sees_voices_as_s1_s2_never_the_names_typed_in_the_app():
    t = speakers.assign(_dialogue(), [(w.start, w.end, w.speaker) for w in _dialogue().words], {0: "Alex Private"})
    lines = [line for _, line in select_ai.transcript_lines(t, None, 0, t.duration)]
    assert any(" S1 |" in x for x in lines) and any(" S2 |" in x for x in lines)
    assert not any("Alex" in x for x in lines)


# --- the app ----------------------------------------------------------------------------------------

def _two_voices(monkeypatch):
    def fake(wav, temp, cancel=None, on_progress=None):
        import wave

        with wave.open(str(wav), "rb") as f:
            seconds = f.getnframes() / float(f.getframerate())
        out, t, k = [], 0.0, 0
        while t < seconds:
            out.append((round(t, 3), round(min(seconds, t + 7.0), 3), k))
            t += 7.0
            k = 1 - k
        if on_progress:
            on_progress(1.0)
        return out

    monkeypatch.setattr(speakers, "find_turns", fake)


def _make_project(client, tmp_path):
    from backend.pipeline import runner
    from tests.fixtures import make_video

    video = make_video(tmp_path / "talk.mp4", duration=90)
    options = json.dumps({"count": 2, "clip_length": "30-60"})
    r = client.post(f"/api/projects/upload?filename=talk.mp4&options={options}", content=video.read_bytes())
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    job = runner.claim(("process", "more", "refind"))
    runner.run_job(job)
    return pid


def test_speakers_in_the_app(client, tmp_path, fake_listening, monkeypatch):
    _two_voices(monkeypatch)
    pid = _make_project(client, tmp_path)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["speakers_checked"] and [sp["id"] for sp in p["speakers"]] == [0, 1]
    assert p["clips"], p.get("error")
    for clip in p["clips"]:
        assert clip["speakers"] and abs(sum(s["share"] for s in clip["speakers"]) - 1) < 0.02
        assert clip["why"] and clip["why"]["parts"]

    r = client.put(f"/api/projects/{pid}/speakers/0", json={"name": "  Alex   Smith "})
    assert r.status_code == 200 and r.json()[0]["name"] == "Alex Smith"
    assert client.get(f"/api/projects/{pid}").json()["speakers"][0]["name"] == "Alex Smith"
    assert client.put(f"/api/projects/{pid}/speakers/9", json={"name": "x"}).status_code == 404
    assert client.put(f"/api/projects/{pid}/speakers/0", json={"name": "x" * 41}).status_code == 422

    w = client.get(f"/api/projects/{pid}/words", params={"start": 0, "end": 30}).json()
    assert {x["speaker"] for x in w["words"]} == {0, 1} and len(w["speakers"]) == 2

    # Telling them apart again keeps the names.
    r = client.post(f"/api/projects/{pid}/speakers/find")
    assert r.status_code == 200
    from backend.pipeline import runner

    job = runner.claim(("process", "more", "refind", "speakers"))
    assert job["kind"] == "speakers"
    runner.run_job(job)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "done" and p["speakers"][0]["name"] == "Alex Smith"


def test_one_voice_shows_no_speakers(client, tmp_path, fake_listening):
    pid = _make_project(client, tmp_path)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["speakers_checked"] and len(p["speakers"]) == 1
    assert all(c["speakers"] == [] for c in p["clips"])


def test_if_voices_cant_be_told_apart_clips_are_still_made(client, tmp_path, fake_listening, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("the model file is damaged")

    monkeypatch.setattr(speakers, "find_turns", broken)
    pid = _make_project(client, tmp_path)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["clips"] and p["status"] == "done"
    assert any("couldn't tell the speakers apart" in n["text"] for n in p["notices"])
    assert not p["speakers_checked"]


def test_the_setting_turns_it_off(client, tmp_path, fake_listening, monkeypatch):
    called = []
    monkeypatch.setattr(speakers, "find_turns", lambda *a, **k: called.append(1) or [])
    db.set_setting("find_speakers", False)
    pid = _make_project(client, tmp_path)
    assert not called and not client.get(f"/api/projects/{pid}").json()["speakers_checked"]


def test_an_older_clip_gets_its_why_measured_once(client, tmp_path, fake_listening):
    pid = _make_project(client, tmp_path)
    clip = client.get(f"/api/projects/{pid}").json()["clips"][0]
    with db.db() as conn:
        conn.execute("UPDATE clips SET why=NULL, score=61.5 WHERE id=?", (clip["id"],))
    why = client.get(f"/api/clips/{clip['id']}/why").json()
    assert why["measured"] and why["total"] == 61.5 and why["parts"]
    assert client.get(f"/api/clips/{clip['id']}").json()["why"]["total"] == 61.5


# --- the real voice finder ----------------------------------------------------------------------------

@pytest.mark.network
@pytest.mark.model
def test_real_voice_finder_on_real_speech(tmp_path):
    from backend.pipeline import probe
    from backend.services import proc
    from tests.media import speech_video

    speakers.download_models()
    assert speakers.models_ready()
    wav = tmp_path / "speech.wav"
    probe.extract_audio(speech_video(), wav, end=40)
    seen = []
    turns = speakers.find_turns(wav, tmp_path / "work", proc.NEVER, seen.append)
    assert turns and seen and seen[-1] == pytest.approx(1.0)
    voices = {k for _, _, k in turns}
    assert len(voices) >= 2, "the test recording has several different readers"
    assert all(0 <= a < b <= 40.5 for a, b, _ in turns)


@pytest.mark.network
@pytest.mark.model
def test_real_voice_finder_stops_when_cancelled(tmp_path):
    import threading
    import time

    from backend.errors import Cancelled
    from backend.pipeline import probe
    from backend.services import proc
    from tests.media import speech_video

    speakers.download_models()
    wav = tmp_path / "speech.wav"
    probe.extract_audio(speech_video(), wav)
    cancel = proc.CancelToken()
    threading.Timer(1.0, cancel.set).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        speakers.find_turns(wav, tmp_path / "work", cancel)
    assert time.monotonic() - t0 < 6


# --- names in captions ---------------------------------------------------------------------------------


def test_caption_names_sit_above_each_voice_and_reach_the_ass_file():
    from backend.models import Speaker
    from backend.pipeline import captions

    t = _dialogue()
    t = t.model_copy(update={"speakers": [Speaker(id=0, name="Alex", color="#FFB020", seconds=10),
                                           Speaker(id=1, name="", color="#4AC6FF", seconds=10)]})
    style = captions.default_style("bold")
    plain = captions.layout(t, 0, t.duration, 1080, 1920, style)
    assert all(g.label is None for g in plain.groups)
    # A caption never mixes two voices.
    for g in plain.groups:
        assert len({t.words[i].speaker for i, _, _ in g.word_times}) == 1
    named = captions.layout(t, 0, t.duration, 1080, 1920, style.model_copy(update={"speaker_names": True}))
    labels = [(g.speaker, g.label.text, g.label.color) for g in named.groups if g.label]
    assert labels and {x[1] for x in labels} == {"Alex", "Speaker 2"}
    assert all(c == ("#FFB020" if s == 0 else "#4AC6FF") for s, _, c in labels)
    g = next(g for g in named.groups if g.label)
    top = 1920 - named.margin_v - len(g.lines) * g.font_size
    assert g.label.y < top and g.label.size == round(g.font_size * captions.NAME_SIZE)
    ass = captions.build_ass(named, style.model_copy(update={"speaker_names": True}))
    assert "Style: Name," in ass and ",Name,," in ass and "}Alex" in ass
