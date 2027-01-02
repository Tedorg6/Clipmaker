"""The program inside the desktop app (built with PyInstaller). One program plays three parts:

    clipmaker-backend            the app: web server and interface (started by the desktop app)
    clipmaker-backend worker     the background worker (started by the app)
    clipmaker-backend yt-dlp …   the video downloader that came with the app (started by the worker; a newer
                                 official yt-dlp from "Update downloader" runs on its own instead)
    clipmaker-backend speakers … tells the voices in a video apart (started by the worker, see
                                 backend/pipeline/speakers.py)

The browser version doesn't use this file: it runs `python -m backend.main` and friends directly.
"""

from __future__ import annotations

import multiprocessing
import sys


def main() -> None:
    multiprocessing.freeze_support()
    role = sys.argv[1] if len(sys.argv) > 1 else ""
    if role == "worker":
        from backend import worker

        worker.main()
    elif role == "yt-dlp":
        import yt_dlp

        sys.argv = ["yt-dlp", *sys.argv[2:]]
        sys.exit(yt_dlp.main())
    elif role == "speakers":
        from backend.pipeline import speakers

        if len(sys.argv) != 6:
            sys.stderr.write("usage: speakers <wav> <out.json> <segmentation.onnx> <embedding.onnx>\n")
            sys.exit(2)
        speakers.diarize_file(*sys.argv[2:6])
    elif role in ("", "app"):
        from backend import main as app

        app.run()
    else:
        sys.stderr.write(f"Unknown part: {role}\n")
        sys.exit(2)


if __name__ == "__main__":
    main()
