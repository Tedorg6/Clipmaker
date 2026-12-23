"""The real listening model on real speech, end to end. Needs the internet the first time
(the "base" speech model and a few public sample recordings from Hugging Face), so it only runs with:

    uv run pytest -m "network and model"
"""

import json

import pytest

from backend import config
from backend.pipeline import runner
from tests.media import CACHE, base_model_dir
from tests.media import speech_video as make_speech_video

pytestmark = [pytest.mark.network, pytest.mark.model, pytest.mark.slow]


@pytest.fixture(scope="module")
def speech_video():
    return make_speech_video()


@pytest.fixture()
def cached_models(monkeypatch):
    base_model_dir()
    monkeypatch.setattr(config, "MODELS_DIR", CACHE / "models")


def test_real_speech_to_clips(client, speech_video, cached_models):
    client.put("/api/settings", json={"speech_quality": "fast"})
    r = client.post(f"/api/projects/upload?filename=talk.mp4&options={json.dumps({'length': 'short', 'count': 2})}",
                    content=speech_video.read_bytes())
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    while (job := runner.claim(("process", "more", "render"))) is not None:
        runner.run_job(job)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "done", p.get("error")
    t = client.get(f"/api/projects/{pid}/transcript").json()
    text = " ".join(w["text"] for w in t["words"]).lower()
    assert "stew" in text and "dinner" in text and t["language"] == "en"
    assert p["clips"] and all(c["status"] == "done" for c in p["clips"])
    for c in p["clips"]:
        srt = client.get(f"/api/clips/{c['id']}/download?kind=srt").text
        assert "-->" in srt
    client.put("/api/settings", json={"speech_quality": None})
