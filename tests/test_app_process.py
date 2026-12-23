"""The app as people run it: started as its own program, then stopped with Ctrl+C."""

from __future__ import annotations

import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from backend import config

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Ctrl+C is sent differently on Windows")


def test_ctrl_c_stops_quickly_with_pages_open(tmp_path: Path):
    """An open ClipMaker page keeps a live-update connection; stopping must not wait for it."""
    port = 8799
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "CLIPMAKER_DATA": str(tmp_path), "CLIPMAKER_PORT": str(port), "CLIPMAKER_NO_BROWSER": "1",
           "CLIPMAKER_NO_KEYRING": "1", "PYTHONUNBUFFERED": "1"}
    app = subprocess.Popen([sys.executable, "-m", "backend.main"], cwd=str(config.ROOT), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
    streams = []
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"{base}/api/ping", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        with sqlite3.connect(tmp_path / "clipmaker.db") as conn:
            pid = conn.execute(
                "INSERT INTO projects(source_type, title, status, options, created_at, updated_at, media_dir)"
                " VALUES('file', 'open page', 'done', '{}', 0, 0, ?)", (str(tmp_path / "p"),),
            ).lastrowid
        # Two pages left open on this video.
        for _ in range(2):
            s = urllib.request.urlopen(f"{base}/api/projects/{pid}/events", timeout=10)
            assert s.readline().startswith(b"retry:")
            streams.append(s)
        started = time.monotonic()
        app.send_signal(signal.SIGINT)
        out, _ = app.communicate(timeout=20)
        took = time.monotonic() - started
    finally:
        for s in streams:
            s.close()
        if app.poll() is None:
            app.kill()
    assert took < 5, f"stopping took {took:.1f} s"
    assert "ClipMaker stopped." in out
    assert "Traceback" not in out, out
    # The worker noticed and stopped too (it watches its pipe from the app).
    log = (tmp_path / "logs" / "worker.log").read_text()
    assert "worker ready" in log and "parent gone; stopping" in log, log
