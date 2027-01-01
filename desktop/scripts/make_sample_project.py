"""Make one finished project in a ClipMaker data folder, for the desktop app's tests: its clips put video on screen
in the packaged app's window (which is how a missing video plug-in was found: the page stopped).

    python desktop/scripts/make_sample_project.py DATA_FOLDER

The video is generated (test patterns and tones), and a hand-written transcript stands in for the speech model, as
in the Python tests, so nothing is downloaded. Prints {"project": id, "clips": n}.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    data = Path(sys.argv[1]).resolve()
    data.mkdir(parents=True, exist_ok=True)
    os.environ["CLIPMAKER_DATA"] = str(data)  # before anything reads the settings
    os.environ["CLIPMAKER_NO_KEYRING"] = "1"
    sys.path.insert(0, str(ROOT))

    from fastapi.testclient import TestClient

    from backend.main import create_app
    from backend.pipeline import runner, transcribe
    from tests.fixtures import make_transcript, make_video

    def listen(audio_path, model_name, language=None, duration=0.0, cancel=None, on_progress=None):
        if on_progress:
            on_progress(1.0)
        return make_transcript(duration)

    transcribe.transcribe = listen
    transcribe.release_model = lambda: None

    with tempfile.TemporaryDirectory() as tmp:
        src = make_video(Path(tmp) / "sample talk.mp4", duration=60, loud_at=(20, 23))
        with TestClient(create_app(port=None, extra_hosts=("testserver",))) as client:
            r = client.post(f"/api/projects/upload?filename={src.name}&options={json.dumps({'count': 2})}",
                            content=src.read_bytes())
            r.raise_for_status()
            pid = r.json()["id"]
            while (job := runner.claim(("process", "more", "refind", "render"))) is not None:
                runner.run_job(job)
            project = client.get(f"/api/projects/{pid}").json()
    if project["status"] != "done" or not project["clips"]:
        print(f"The sample project didn't finish: {project.get('status')} {project.get('error')}", file=sys.stderr)
        return 1
    print(json.dumps({"project": pid, "clips": len(project["clips"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
