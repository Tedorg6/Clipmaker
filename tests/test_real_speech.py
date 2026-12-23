"""The real listening model on real speech, end to end. Needs the internet the first time
(the "base" speech model and a few public sample recordings from Hugging Face), so it only runs with:

    uv run pytest -m "network and model"
"""

import json
import subprocess
import tempfile
from pathlib import Path

import pytest

from backend import config
from backend.pipeline import runner, transcribe
from backend.services import ffmpeg

pytestmark = [pytest.mark.network, pytest.mark.model, pytest.mark.slow]

CACHE = Path(tempfile.gettempdir()) / "clipmaker-test-cache"
SAMPLES = ["1.flac", "2.flac", "3.flac", "4.flac"]  # public test recordings, dataset Narsil/asr_dummy


@pytest.fixture(scope="module")
def speech_video() -> Path:
    from huggingface_hub import hf_hub_download

    CACHE.mkdir(parents=True, exist_ok=True)
    paths = [hf_hub_download("Narsil/asr_dummy", f, repo_type="dataset", local_dir=CACHE / "samples") for f in SAMPLES]
    out = CACHE / "speech_video.mp4"
    if not out.exists():
        t = ffmpeg.tools()
        inputs = sum((["-i", p] for p in paths), [])
        pads = "".join(f"[{i}:a]aresample=48000,apad=pad_dur=1.2[a{i}];" for i in range(len(paths)))
        concat = "".join(f"[a{i}]" for i in range(len(paths)))
        subprocess.run([t.ffmpeg, "-v", "error", "-y", *inputs, "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
                        "-filter_complex", f"{pads}{concat}concat=n={len(paths)}:v=0:a=1,aloop=loop=3:size=3000000[a]",
                        "-map", f"{len(paths)}:v", "-map", "[a]", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                        "-crf", "35", "-c:a", "aac", str(out)], check=True)
    return out


@pytest.fixture()
def cached_models(monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", CACHE / "models")
    (CACHE / "models").mkdir(parents=True, exist_ok=True)
    if not transcribe.model_ready("base"):
        transcribe.download_model("base")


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
