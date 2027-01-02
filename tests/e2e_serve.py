"""Start ClipMaker for the browser tests (frontend/e2e): fill an empty data folder with the small listening
model and test videos, then run the app. Started by Playwright (see frontend/playwright.config.ts).

    uv run python -m tests.e2e_serve <data folder>
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def prepare(data: Path) -> None:
    from backend import config, db
    from backend.services import ffmpeg
    from tests.fixtures import make_song, make_video
    from tests.media import copy_base_model, speech_video

    config.ensure_dirs()
    db.migrate()
    db.set_setting("speech_quality", "fast")
    copy_base_model(data / "models")
    media = data / "e2e-media"
    media.mkdir(exist_ok=True)
    talk = media / "talk.mp4"
    if not talk.exists():
        talk.write_bytes(speech_video().read_bytes())
    if not (media / "long.mp4").exists():
        make_video(media / "long.mp4", duration=300, size="960x540")
    if not (media / "Drum Loop.mp3").exists():
        make_song(media / "Drum Loop.mp3", seconds=12, bpm=100)
    (media / "not-a-video.mp4").write_text("This is a text file pretending to be a video.\n", encoding="utf-8")
    (media / "page.html").write_text("<!doctype html><title>A page</title><p>No video here.</p>\n", encoding="utf-8")
    assert ffmpeg.tools() is not None


def main() -> None:
    data = Path(sys.argv[1]).resolve()
    data.mkdir(parents=True, exist_ok=True)
    os.environ["CLIPMAKER_DATA"] = str(data)
    os.environ["CLIPMAKER_NO_BROWSER"] = "1"
    os.environ["CLIPMAKER_NO_KEYRING"] = "1"
    os.environ["CLIPMAKER_TEST_LOCAL_LINKS"] = "1"
    # frontend/e2e/plan.spec.ts moves the plan's clock forward with test-clock.json in the data folder.
    os.environ["CLIPMAKER_TEST_CLOCK"] = "1"
    # The browser tests never reach a real platform: a fake YouTube, Instagram, Facebook and TikTok on this
    # computer stands in for them (frontend/e2e/accounts.spec.ts drives it through its /_control address).
    from tests.fake_platforms import FakePlatforms

    fake = FakePlatforms(int(os.environ.get("CLIPMAKER_FAKE_PLATFORMS_PORT") or 0)).start()
    os.environ["CLIPMAKER_TEST_PLATFORMS"] = fake.url
    prepare(data)
    from backend import main as app

    app.run()


if __name__ == "__main__":
    main()
