"""Try the packaged back end the way the desktop app runs it, on a real video, and stop it cleanly.

    uv run --group desktop python desktop/scripts/smoke_backend.py [path to clipmaker-backend]

1. Starts it in desktop mode with an empty data folder (plus the small speech model) and waits for its
   CLIPMAKER-READY line.
2. Checks the health report: the bundled ffmpeg, ffprobe and Deno, and the downloader, all work.
3. Uploads a short speech video and waits for the clips, then checks each clip file plays (ffprobe) and that the
   recording's several readers were told apart (the voice models are downloaded on the way).
4. Closes its input pipe, as the desktop app does when it quits, and checks that it and everything it started
   (the worker, ffmpeg) have stopped within 20 seconds.

Exits with an error if any step fails. Used on every system by .github/workflows/desktop.yml.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
EXE = ".exe" if os.name == "nt" else ""
DEFAULT = ROOT / "desktop" / "build" / "dist" / "clipmaker-backend" / f"clipmaker-backend{EXE}"


def request(url: str, data: bytes | None = None, method: str = "GET", timeout: float = 60,
            content_type: str = "application/json") -> dict:
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def plays(path: Path, ffprobe: Path) -> float:
    """The video's length in seconds, if ffprobe can read its picture and sound; 0 if not."""
    out = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "stream=codec_type:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
    info = json.loads(out.stdout or "{}")
    kinds = {s.get("codec_type") for s in info.get("streams", [])}
    return float(info.get("format", {}).get("duration", 0)) if {"video", "audio"} <= kinds else 0.0


def step(text: str) -> None:
    print(f"- {text}", flush=True)


def main() -> None:
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not exe.is_file():
        sys.exit(f"Not built yet: {exe}")
    from tests.media import copy_base_model, speech_video

    data = Path(tempfile.mkdtemp(prefix="clipmaker-smoke-"))
    copy_base_model(data / "models")
    video = speech_video()
    # A tiny web server on this computer, to check the downloader reads a video link.
    import functools
    import http.server
    import threading

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(video.parent))
    handler.log_message = lambda *a, **k: None  # type: ignore[attr-defined]
    site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    site.handle_error = lambda *a: None  # the downloader hangs up once it has what it needs
    threading.Thread(target=site.serve_forever, daemon=True).start()
    link = f"http://127.0.0.1:{site.server_address[1]}/{video.name}"
    env = {**os.environ, "CLIPMAKER_DESKTOP": "1", "CLIPMAKER_SHELL_TOKEN": secrets.token_hex(32),
           "CLIPMAKER_DATA": str(data), "CLIPMAKER_NO_KEYRING": "1", "CLIPMAKER_TEST_LOCAL_LINKS": "1"}
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW, as the desktop app starts it
    started = time.monotonic()
    app = subprocess.Popen([str(exe)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8", creationflags=flags)
    output: list[str] = []
    try:
        line = ""
        while time.monotonic() - started < 180:
            line = app.stdout.readline()
            if not line:
                break
            output.append(line)
            if line.startswith("CLIPMAKER-"):
                break
        if not line.startswith("CLIPMAKER-READY "):
            raise SystemExit("It didn't start:\n" + "".join(output))
        base = json.loads(line.split(" ", 1)[1])["url"].rstrip("/")
        step(f"started in {time.monotonic() - started:.1f} s at {base}")

        # Read the rest of its output in the background, so it never blocks on a full pipe.
        threading.Thread(target=lambda: output.extend(iter(app.stdout.readline, "")), daemon=True).start()

        health = request(base + "/api/health")
        for item in health["items"]:
            step(f"health: {item['label']}: {'ok' if item['ok'] else 'NOT OK'} ({item['message']})")
        required = {"ffmpeg", "ytdlp", "deno"}
        bad = [i for i in health["items"] if i["id"] in required and not i["ok"]]
        if bad or required - {i["id"] for i in health["items"]}:
            raise SystemExit("The bundled tools don't all work.")
        ffmpeg_item = next(i for i in health["items"] if i["id"] == "ffmpeg")
        if "came with ClipMaker" not in ffmpeg_item["message"] and os.environ.get("SMOKE_ALLOW_SYSTEM_FFMPEG") != "1":
            raise SystemExit("It isn't using the ffmpeg that comes with it.")

        inspected = request(base + "/api/inspect", json.dumps({"url": link}).encode(), method="POST", timeout=180)
        if not inspected["ok"]:
            raise SystemExit(f"The downloader couldn't read a link: {json.dumps(inspected['error'])}")
        step(f"downloader read a link: \"{inspected['info']['title']}\"")

        request(base + "/api/settings", json.dumps({"speech_quality": "fast"}).encode(), method="PUT")
        options = json.dumps({"count": 3, "shape": "9:16"})
        project = request(f"{base}/api/projects/upload?filename=talk.mp4&options={urllib.request.quote(options)}",
                          video.read_bytes(), method="POST", timeout=300, content_type="application/octet-stream")
        step(f"uploaded a {video.stat().st_size / 1024**2:.0f} MB video as project {project['id']}")
        t = time.monotonic()
        while True:
            project = request(f"{base}/api/projects/{project['id']}")
            if project["status"] in ("done", "failed", "cancelled"):
                break
            if time.monotonic() - t > 1200:
                raise SystemExit("Making clips took more than 20 minutes.")
            time.sleep(2)
        if project["status"] != "done":
            raise SystemExit(f"Making clips {project['status']}: {json.dumps(project.get('error'))}")
        clips = [c for c in project["clips"] if c.get("download_url")]
        step(f"made {len(clips)} clips in {time.monotonic() - t:.0f} s")
        # Telling voices apart runs as the app's own "speakers" part with sherpa-onnx's libraries. If it fails the
        # clips are still made (with a notice), so check it found the recording's several readers.
        voices = project.get("speakers") or []
        step(f"told {len(voices)} voices apart")
        if len(voices) < 2:
            raise SystemExit("Telling the voices apart didn't work: " + json.dumps(project.get("notices")))
        if not clips:
            raise SystemExit("No clips were made.")
        ffprobe = exe.parent / "_internal" / "bin" / f"ffprobe{EXE}"
        for clip in clips:
            target = data / f"clip-{clip['id']}.mp4"
            with urllib.request.urlopen(base + clip["download_url"], timeout=120) as resp:
                target.write_bytes(resp.read())
            seconds = plays(target, ffprobe)
            if not seconds:
                raise SystemExit(f"Clip {clip['id']} doesn't play.")
            step(f"clip {clip['id']}: {seconds:.1f} s, {target.stat().st_size / 1024**2:.1f} MB, plays")

        descendants = psutil.Process(app.pid).children(recursive=True)
        step(f"running: it and {len(descendants)} programs it started")
    except BaseException:
        app.kill()
        print("".join(output))
        raise
    t = time.monotonic()
    app.stdin.close()
    try:
        app.wait(timeout=20)
    except subprocess.TimeoutExpired:
        app.kill()
        raise SystemExit("It didn't stop within 20 seconds of the desktop app closing.")
    gone, alive = psutil.wait_procs(descendants, timeout=5)
    if alive:
        raise SystemExit(f"Left running after it stopped: {[p.pid for p in alive]}")
    step(f"stopped in {time.monotonic() - t:.1f} s, with nothing left running")
    if any("Traceback" in line for line in output):
        print("".join(output))
        raise SystemExit("It printed an error.")
    print("Smoke test passed.")


if __name__ == "__main__":
    main()
