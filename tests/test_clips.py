"""Picking moments, clip edges, captions and the render's filter syntax, without rendering video."""

import re

import pytest

from backend import config
from backend.models import Candidate, CaptionStyle, Signals, Transcript, Word
from backend.pipeline import boundaries, captions, framing, select_free
from backend.pipeline.render import filter_path
from backend.pipeline.transcribe import group_sentences
from backend.services import fonts
from tests.fixtures import make_transcript


def _signals(duration: float, jumps=()) -> Signals:
    n = int(duration / 0.5) + 1
    return Signals(step=0.5, loudness=[-25.0] * n, motion=[0.1] * n, jumps=list(jumps))


# --- picking ---------------------------------------------------------------------------------

def test_free_picks_are_whole_sentences_and_scored():
    t = make_transcript(240)
    cands = select_free.select_free(t, _signals(240), 20, 60, 0, 240)
    assert cands
    starts = {s.start for s in t.sentences}
    ends = {s.end for s in t.sentences}
    for c in cands:
        assert c.start in starts and c.end in ends
        assert 20 <= c.end - c.start <= 60
        assert 0 <= c.score <= 100
        assert c.title and c.reason.endswith(".")


def test_sponsor_reads_and_connector_starts_lose():
    t = make_transcript(240)
    cands = select_free.select_free(t, _signals(240), 20, 60, 0, 240)
    for c in cands:
        first = t.sentences[c.first_sentence].text
        assert "sponsored" not in " ".join(t.sentences[k].text for k in range(c.first_sentence, c.last_sentence + 1))
        if first.lower().startswith(("and ", "so,")):
            twin = [o for o in cands if o.first_sentence == c.first_sentence + 1 and o.last_sentence == c.last_sentence]
            if twin and twin[0].end - twin[0].start >= 20:
                assert twin[0].score >= c.score - 5


def test_reactions_raise_the_score():
    t = make_transcript(240)
    quiet = select_free.select_free(t, _signals(240), 20, 60, 0, 240)
    loud = select_free.select_free(t, _signals(240, jumps=[80.0, 82.5]), 20, 60, 0, 240)
    q = {(c.start, c.end): c.score for c in quiet}
    gains = [c.score - q[(c.start, c.end)] for c in loud if c.start <= 80 <= c.end]
    assert gains and min(gains) > 0


def test_part_of_video_is_respected():
    t = make_transcript(300)
    cands = select_free.select_free(t, _signals(300), 20, 60, 100, 200)
    assert cands and all(100 <= c.start and c.end <= 200 for c in cands)


def test_titles_come_from_the_clip():
    assert select_free.make_title(["So here's the secret nobody tells you about money and why it matters so much."]) \
        == "Here's the secret nobody tells you about money…"
    assert select_free.make_title(["Why save?"]) == "Why save?"


# --- edges -------------------------------------------------------------------------------------

def test_snap_adds_breathing_room_without_cutting_words():
    t = make_transcript(240)
    c = Candidate(start=0, end=0, first_sentence=3, last_sentence=6)
    s = boundaries.snap(c, t, 10, 60, 0, 240)
    first, last = t.sentences[3], t.sentences[6]
    assert first.start - config.PAD_BEFORE - 1e-6 <= s.start <= first.start
    assert last.end <= s.end <= last.end + config.PAD_AFTER + 1e-6
    prev_word, next_word = t.words[first.first_word - 1], t.words[last.last_word + 1]
    assert s.start > prev_word.end and s.end < next_word.start


def test_snap_trims_long_and_extends_short():
    t = make_transcript(400)
    long = boundaries.snap(Candidate(start=0, end=0, first_sentence=2, last_sentence=30), t, 20, 60, 0, 400)
    assert long.end - long.start <= 62.5
    short = boundaries.snap(Candidate(start=0, end=0, first_sentence=2, last_sentence=2), t, 20, 60, 0, 400)
    assert short.end - short.start >= 18.5


def test_choose_limits_overlap_and_quality():
    a = Candidate(start=0, end=30, score=90)
    b = Candidate(start=5, end=35, score=85)  # overlaps a by 83%
    c = Candidate(start=25, end=55, score=80)  # overlaps a by 17%
    d = Candidate(start=100, end=130, score=20)  # too weak
    chosen = boundaries.choose([d, c, b, a], target=5, min_score=38)
    assert [x.score for x in chosen] == [90, 80]
    assert boundaries.choose([a, c], target=5, existing=[Candidate(start=0, end=30)]) == [c]


@pytest.mark.parametrize("count, seconds, expected", [(5, 600, 5), ("auto", 600, 3), ("auto", 3600, 12), ("auto", 60, 1)])
def test_target_count(count, seconds, expected):
    assert boundaries.target_count(count, seconds, 20, 60) == expected


# --- captions ----------------------------------------------------------------------------------

@pytest.mark.parametrize("preset", ["bold", "pop", "box", "clean", "minimal"])
@pytest.mark.parametrize("shape", ["9:16", "1:1", "16:9"])
def test_caption_groups_fit_and_cover_every_word_in_order(preset, shape):
    t = make_transcript(120)
    w, h = config.SHAPES[shape]
    style = captions.default_style(preset)
    lay = captions.layout(t, 10, 50, w, h, style)
    font = fonts.FontChoice(lay.font_family, lay.font_file, False)
    seen = []
    prev_end = 0.0
    for g in lay.groups:
        assert g.start >= prev_end - 1e-6, "captions never overlap"
        assert g.end > g.start
        assert g.end <= 40 + 1e-6
        prev_end = g.end
        assert len(g.lines) <= captions.PRESETS[preset].max_lines
        for line in g.lines:
            text = " ".join(lay.texts[str(i)] for i in line.words)
            assert fonts.text_width(font, text, g.font_size) <= (w - lay.margin_l - lay.margin_r) + 1
            seen += line.words
    expected = [i for i, _ in captions.clip_words(t, 10, 50)]
    assert seen == expected
    ass = captions.build_ass(lay, style)
    assert f"PlayResX: {w}" in ass and f"PlayResY: {h}" in ass
    assert ass.count("Dialogue:") >= len(lay.groups)


def test_caption_edits_and_hidden_words():
    t = make_transcript(60)
    words = captions.clip_words(t, 5, 20)
    first, second = words[0][0], words[1][0]
    lay = captions.layout(t, 5, 20, 1080, 1920, CaptionStyle(preset="clean", uppercase=False),
                          {str(first): "Fixed", str(second): ""})
    assert lay.texts[str(first)] == "Fixed"
    assert str(second) not in lay.texts


def test_transcript_cannot_inject_caption_commands():
    words = [Word(text="{\\pos(0,0)\\fs500}hacked", start=1.0, end=1.5), Word(text="ok\\N", start=1.6, end=2.0)]
    t = Transcript(language="en", duration=5, words=words, sentences=group_sentences(words))
    style = CaptionStyle(preset="clean", uppercase=False)
    ass = captions.build_ass(captions.layout(t, 0, 5, 1080, 1920, style), style)
    events = [line.split(",,", 1)[1] for line in ass.splitlines() if line.startswith("Dialogue:")]
    for e in events:
        user_text = re.sub(r"\{\\1c&H[0-9A-F]{8}\}|\{\\r\}|\{\\fs\d+\}", "", e)
        assert "{" not in user_text and "\\" not in user_text.replace("\\N", "")


def test_srt_is_valid():
    t = make_transcript(60)
    srt = captions.build_srt(t, 5, 35)
    blocks = srt.strip().split("\n\n")
    assert blocks
    for n, block in enumerate(blocks, 1):
        lines = block.split("\n")
        assert lines[0] == str(n)
        assert re.match(r"\d\d:\d\d:\d\d,\d{3} --> \d\d:\d\d:\d\d,\d{3}$", lines[1])
        assert 1 <= len(lines[2:]) <= 2


def test_non_latin_text_gets_a_matching_font():
    assert fonts.choose("bold", "今日はいい天気").family == "Noto Sans JP"
    assert fonts.choose("bold", "안녕하세요").family == "Noto Sans KR"
    assert fonts.choose("bold", "مرحبا").rtl
    assert fonts.choose("bold", "Hello").family == "Montserrat Black"


# --- framing and filters ---------------------------------------------------------------------------

@pytest.mark.parametrize("src, out, expected", [
    ((1920, 1080), (1080, 1920), (608, 1080)),
    ((1080, 1920), (1080, 1920), (1080, 1920)),
    ((1920, 1080), (1920, 1080), (1920, 1080)),
    ((1280, 720), (1080, 1080), (720, 720)),
    ((720, 1280), (1920, 1080), (720, 404)),
])
def test_crop_size(src, out, expected):
    assert framing.crop_size(*src, *out) == expected


def test_filter_paths_are_escaped(tmp_path):
    weird = tmp_path / "it's [a], test; dir"
    weird.mkdir()
    escaped = filter_path(weird)
    assert "\\'" in escaped and "\\[" in escaped and "\\," in escaped and "\\;" in escaped
    assert ":" not in escaped.replace("\\\\:", "")


# --- reactions -------------------------------------------------------------------------------------

def test_talking_after_a_pause_is_not_a_reaction():
    from backend.pipeline.signals import find_jumps

    talk_after_silence = [-90.0] * 10 + [-24.0] * 20 + [-90.0] * 8 + [-23.0] * 20
    assert find_jumps(talk_after_silence) == []
    laughter = [-24.0] * 20 + [-12.0] * 4 + [-24.0] * 20
    assert find_jumps(laughter) == [10.0]
