"""Test setup: every test run uses its own empty data folder and never touches the real keychain."""

import os
import shutil
import tempfile
from pathlib import Path

_DATA = Path(tempfile.mkdtemp(prefix="clipmaker-test-"))
os.environ["CLIPMAKER_DATA"] = str(_DATA)
os.environ["CLIPMAKER_NO_KEYRING"] = "1"
os.environ["CLIPMAKER_NO_BROWSER"] = "1"
os.environ.pop("ANTHROPIC_API_KEY", None)
# No test may reach a real platform (brief section 20): every platform call goes to a closed port on this computer,
# unless a test starts the fake platforms (tests/fake_platforms.py) and points ClipMaker there instead.
os.environ["CLIPMAKER_TEST_PLATFORMS"] = "http://127.0.0.1:9"

import pytest  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return _DATA


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from backend.main import create_app

    app = create_app(port=None, extra_hosts=("testserver",))
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def no_leftover_jobs():
    """Tests share one database; jobs an earlier test queued but never ran must not be picked up by the next, and
    settings a test changed (AI mode, say) go back to how they were, AI spending starts at nothing, and nothing
    has been learned yet (30 downloads across the run would otherwise start moving other tests' rankings)."""
    from backend import db
    from backend.services import learning

    before = None
    try:
        with db.db() as conn:
            conn.execute("UPDATE jobs SET status='cancelled' WHERE status IN ('queued','running','held')")
            before = [tuple(r) for r in conn.execute("SELECT key, value FROM settings")]
            conn.execute("DELETE FROM feedback")
    except Exception:
        pass  # no database yet
    learning.forget_cache()
    yield
    if before is not None:
        with db.db() as conn:
            conn.execute("DELETE FROM settings")
            conn.executemany("INSERT INTO settings(key, value) VALUES(?, ?)", before)
            conn.execute("DELETE FROM budget_usage")  # each test starts the month with nothing spent


@pytest.fixture(autouse=True)
def one_voice(request):
    """Telling voices apart needs a 31 MB download and a few seconds a video. Tests hear one voice unless they ask
    for more; the ones marked `model` in test_speakers.py run the real thing. Its own patch context, so a test's
    `monkeypatch` is still undone before that test's own fixtures clean up."""
    from backend.pipeline import speakers

    if request.node.get_closest_marker("model"):
        yield
        return

    def fake(wav, temp, cancel=None, on_progress=None):
        import wave

        with wave.open(str(wav), "rb") as f:
            seconds = f.getnframes() / float(f.getframerate())
        return [(0.0, round(seconds, 3), 0)]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(speakers, "models_ready", lambda: True)
        mp.setattr(speakers, "find_turns", fake)
        yield


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_DATA, ignore_errors=True)


@pytest.fixture()
def fake_listening(monkeypatch):
    """Use a hand-written transcript instead of the speech model."""
    from pathlib import Path

    from backend.pipeline import transcribe
    from tests.fixtures import make_transcript

    calls = []

    def fake(audio_path, model_name, language=None, duration=0.0, cancel=None, on_progress=None):
        calls.append(audio_path)
        assert Path(audio_path).exists()
        if on_progress:
            on_progress(1.0)
        return make_transcript(duration)

    monkeypatch.setattr(transcribe, "transcribe", fake)
    monkeypatch.setattr(transcribe, "release_model", lambda: None)
    return calls
