"""Small, fast checks of the building blocks: links, file names, sentences, database, errors."""

import pytest

from backend import db
from backend.errors import CATALOGUE, ClipMakerError, friendly
from backend.models import Word
from backend.pipeline import fetch
from backend.pipeline.transcribe import group_sentences
from backend.services import storage


# --- links -------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw, cleaned",
    [
        ("https://www.youtube.com/watch?v=abc123", "https://www.youtube.com/watch?v=abc123"),
        ("  https://vimeo.com/12345  ", "https://vimeo.com/12345"),
        ("youtube.com/watch?v=abc", "https://youtube.com/watch?v=abc"),
        ("www.example.com/video", "https://www.example.com/video"),
        ("https://www.youtube.com/watch?v=abc&list=PL123", "https://www.youtube.com/watch?v=abc&list=PL123"),
    ],
)
def test_good_links(raw, cleaned):
    assert fetch.check_url(raw, resolve=False) == cleaned


@pytest.mark.parametrize(
    "raw, code",
    [
        ("", "not_a_link"),
        ("hello", "not_a_link"),
        ("ftp://example.com/video.mp4", "not_a_link"),
        ("file:///etc/passwd", "not_a_link"),
        ("javascript:alert(1)", "not_a_link"),
        ("https://user:pass@example.com/v", "unsafe_link"),
        ("https://www.youtube.com/playlist?list=PL123", "playlist"),
    ],
)
def test_bad_links(raw, code):
    with pytest.raises(ClipMakerError) as e:
        fetch.check_url(raw, resolve=False)
    assert e.value.code == code


@pytest.mark.parametrize("host", ["http://127.0.0.1:8765/api/settings", "http://localhost/", "http://192.168.1.1/", "http://10.0.0.5/x", "http://[::1]/"])
def test_private_hosts_refused(host):
    with pytest.raises(ClipMakerError) as e:
        fetch.check_url(host)
    assert e.value.code == "unsafe_link"


@pytest.mark.parametrize(
    "stderr, code",
    [
        ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "private"),
        ("ERROR: [youtube] abc: Sign in to confirm you're not a bot.", "bot_check"),
        ("ERROR: [youtube] abc: The uploader has not made this video available in your country", "region_blocked"),
        ("ERROR: [youtube] abc: This live event will begin in 3 hours.", "live"),
        ("ERROR: [generic] Unsupported URL: https://example.com/", "unsupported_site"),
        ("ERROR: [youtube] abc: Unable to extract nsig function", "outdated_downloader"),
        ("ERROR: [youtube] abc: nsig extraction failed: You may need to update yt-dlp", "outdated_downloader"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "outdated_downloader"),
        ("ERROR: [Errno -3] Temporary failure in name resolution", "offline"),
        ("ERROR: This video is DRM protected", "drm"),
        ("ERROR: something nobody expected", "download_failed"),
    ],
)
def test_download_errors_are_classified(stderr, code):
    assert fetch.classify_error(stderr) == code


# --- file names ----------------------------------------------------------------------------

@pytest.mark.parametrize(
    "title, expected",
    [
        ("The Best Moment!", "The Best Moment!"),
        ('What? A "test" / with: bad <chars>|*', "What A test with bad chars"),
        ("CON", "clip CON"),
        ("nul.txt", "clip nul.txt"),
        ("...", "clip"),
        ("", "clip"),
        ("  lots   of\tspace\n ", "lots of space"),
        ("Café — ünïcode 日本語", "Café — ünïcode 日本語"),
        ("../../etc/passwd", "etcpasswd"),
    ],
)
def test_safe_filename(title, expected):
    assert storage.safe_filename(title) == expected


def test_long_titles_are_cut_at_a_word():
    name = storage.safe_filename("word " * 40)
    assert len(name) <= 80 and not name.endswith(" ")


def test_clip_filename():
    assert storage.clip_filename(3, "Why: it works?") == "03 - Why it works.mp4"


def test_is_inside(tmp_path):
    assert storage.is_inside(tmp_path / "a" / "b.mp4", tmp_path)
    assert not storage.is_inside(tmp_path / ".." / "x", tmp_path)


# --- sentences -------------------------------------------------------------------------------

def _words(spec):
    """spec: list of (text, start, end)."""
    return [Word(text=t, start=s, end=e) for t, s, e in spec]


def test_sentences_split_on_punctuation_and_pauses():
    words = _words([
        ("Hello", 0.0, 0.4), ("there.", 0.5, 0.9),
        ("This", 1.0, 1.2), ("is", 1.3, 1.4), ("Dr.", 1.5, 1.7), ("Smith", 1.8, 2.1),
        ("talking", 2.2, 2.5),
        ("then", 4.0, 4.2), ("a", 4.3, 4.4), ("pause", 4.5, 4.9),
    ])
    sentences = group_sentences(words)
    assert [s.text for s in sentences] == ["Hello there.", "This is Dr. Smith talking", "then a pause"]
    assert [s.id for s in sentences] == [0, 1, 2]
    assert sentences[1].first_word == 2 and sentences[1].last_word == 6
    assert sentences[2].start == 4.0 and sentences[2].end == 4.9


def test_very_long_sentences_are_split():
    words = _words([(f"w{i}", i * 0.3, i * 0.3 + 0.25) for i in range(120)])
    sentences = group_sentences(words)
    assert len(sentences) >= 3
    assert all(s.last_word - s.first_word + 1 <= 45 for s in sentences)
    # Every word is in exactly one sentence, in order.
    covered = [i for s in sentences for i in range(s.first_word, s.last_word + 1)]
    assert covered == list(range(120))


def test_no_space_languages():
    words = _words([("今日", 0.0, 0.3), ("は", 0.3, 0.4), ("晴れ。", 0.4, 0.8)])
    assert group_sentences(words, "ja")[0].text == "今日は晴れ。"


# --- database ------------------------------------------------------------------------------

def test_migrations_are_repeatable(tmp_path):
    path = tmp_path / "t.db"
    v1 = db.migrate(path)
    v2 = db.migrate(path)
    assert v1 == v2 >= 1
    with db.db(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"projects", "clips", "jobs", "transcripts", "settings", "stage_timings"} <= tables


def test_settings_round_trip():
    db.migrate()
    db.set_setting("language", "fr")
    assert db.get_setting("language") == "fr"
    assert db.all_settings()["language"] == "fr"
    db.set_setting("language", "auto")


def test_speed_factor_uses_recent_median():
    db.migrate()
    assert db.speed_factor("unit-test-stage") is None
    for wall in (10, 20, 30, 1000, 25):
        db.record_timing("unit-test-stage", media_seconds=100, wall_seconds=wall)
    assert db.speed_factor("unit-test-stage") == pytest.approx(0.25)


# --- friendly errors --------------------------------------------------------------------

def test_every_error_has_three_parts():
    for code in CATALOGUE:
        e = friendly(code, details="x")
        assert e.title and e.title.endswith((".", "?", "!")), code
        assert e.action and e.action_label or e.action == "none", code


def test_unknown_code_falls_back():
    assert friendly("no_such_code").code == "unexpected"
