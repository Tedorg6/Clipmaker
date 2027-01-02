"""App startup: the web server, security checks, static files, and the launcher used by the start files."""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend import config, db, logsetup
from backend.api import assets as assets_api, clips, media, projects, settings, timeline
from backend.api import desktop as desktop_api
from backend.api import exports as exports_api
from backend.api import post_text as post_text_api
from backend.api import watermark as watermark_api, translate as translate_api, budget as budget_api, phone as phone_api, learning as learning_api, clean as clean_api
from backend.api import accounts as accounts_api
from backend.api import posts as posts_api
from backend.api import plan as plan_api
from backend.api import insights as insights_api
from backend.api import trends as trends_api
from backend.api import queue as queue_api
from backend.api import smart as smart_api
from backend.api import templates as templates_api
from backend.services import phone, proc, storage
from backend.errors import ClipMakerError

log = logging.getLogger("clipmaker")


def create_app(port: Optional[int] = None, extra_hosts: tuple[str, ...] = ()) -> FastAPI:
    config.ensure_dirs()
    db.migrate()
    app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, docs_url=None, redoc_url=None)
    app.state.port = port
    app.state.extra_hosts = set(extra_hosts)

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        """Refuse requests from other websites (DNS rebinding and cross-site requests)."""
        if phone.is_phone_listener(request.scope):  # a phone on the home network: its own, stricter rules
            refused = phone.gate(request)
            if refused is not None:
                return refused
            response = await call_next(request)
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Frame-Options"] = "DENY"
            return response
        if not _host_allowed(request, app):
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and not _origin_allowed(origin, app):
            return JSONResponse({"detail": "Forbidden origin"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/"):
            # Browsers always send Origin on cross-site POSTs; also block simple form posts.
            fetch_site = request.headers.get("sec-fetch-site")
            if fetch_site and fetch_site not in ("same-origin", "none"):
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    app.include_router(projects.router)
    app.include_router(clips.router)
    app.include_router(settings.router)
    app.include_router(media.router)
    app.include_router(timeline.router)
    app.include_router(assets_api.router)
    app.include_router(smart_api.router)
    app.include_router(exports_api.router)
    app.include_router(templates_api.router)
    app.include_router(desktop_api.router)
    app.include_router(queue_api.router)
    app.include_router(queue_api.watch_router)
    app.include_router(post_text_api.router)
    app.include_router(watermark_api.router)
    app.include_router(translate_api.router)
    app.include_router(budget_api.router)
    app.include_router(phone_api.router)
    app.include_router(learning_api.router)
    app.include_router(clean_api.router)
    app.include_router(accounts_api.router)
    app.include_router(posts_api.router)
    app.include_router(plan_api.router)
    app.include_router(insights_api.router)
    app.include_router(trends_api.router)
    app.include_router(trends_api.moment_router)

    if config.FONTS_DIR.exists():
        app.mount("/fonts", StaticFiles(directory=config.FONTS_DIR), name="fonts")
    assets = config.FRONTEND_DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        candidate = (config.FRONTEND_DIST / path).resolve()
        if path and candidate.is_file() and storage.is_inside(candidate, config.FRONTEND_DIST):
            return FileResponse(candidate)
        index = config.FRONTEND_DIST / "index.html"
        if index.exists():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse({"detail": "The interface hasn't been built. Run: cd frontend && npm run build"}, status_code=500)

    return app


def _allowed_hosts(app: FastAPI) -> set[str]:
    port = app.state.port
    hosts = {"127.0.0.1", "localhost", "[::1]"}
    allowed = set(app.state.extra_hosts)
    for h in hosts:
        allowed.add(h if port is None else f"{h}:{port}")
    if os.environ.get("CLIPMAKER_DEV") == "1":
        allowed |= {"127.0.0.1:5173", "localhost:5173"}
    return allowed


def _host_allowed(request: Request, app: FastAPI) -> bool:
    host = (request.headers.get("host") or "").lower()
    return host in _allowed_hosts(app)


def _origin_allowed(origin: str, app: FastAPI) -> bool:
    origin = origin.lower().rstrip("/")
    allowed = {f"http://{h}" for h in _allowed_hosts(app)}
    return origin in allowed


# --- launcher ------------------------------------------------------------------------------

def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            # Like the server itself: a port that was just closed (TIME_WAIT) is free to reuse, so ClipMaker
            # keeps the same address after a restart. (On Windows this option would allow sharing a busy port.)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((config.HOST, port))
            return True
        except OSError:
            return False


def _pick_port() -> int:
    for port in range(config.DEFAULT_PORT, config.DEFAULT_PORT + 50):
        if _port_free(port):
            return port
    with socket.socket() as s:
        s.bind((config.HOST, 0))
        return s.getsockname()[1]


def _already_running() -> Optional[int]:
    try:
        info = json.loads(config.RUN_FILE.read_text())
        port = int(info["port"])
    except (OSError, ValueError, KeyError):
        return None
    try:
        with urllib.request.urlopen(f"http://{config.HOST}:{port}/api/ping", timeout=2) as resp:
            if json.loads(resp.read()).get("app") == config.APP_NAME:
                return port
    except Exception:
        return None
    return None


def _when_ready(url: str, then) -> None:
    def wait() -> None:
        for _ in range(300):
            try:
                with urllib.request.urlopen(url + "api/ping", timeout=1):
                    break
            except Exception:
                time.sleep(0.2)
        then()

    threading.Thread(target=wait, daemon=True).start()


def _open_browser() -> None:
    if os.environ.get("CLIPMAKER_NO_BROWSER") != "1":
        webbrowser.open(_url)


def shell_line(kind: str, **info) -> None:
    """A line for the desktop app, which reads our output: CLIPMAKER-READY {...} or CLIPMAKER-ERROR {...}."""
    print(f"CLIPMAKER-{kind} {json.dumps(info)}", flush=True)


_url = ""


def run() -> None:
    import uvicorn

    from backend.api.common import STOPPING

    global _url
    desktop = config.DESKTOP and bool(os.environ.get("CLIPMAKER_SHELL_TOKEN"))
    config.ensure_dirs()
    logsetup.setup("app")
    existing = _already_running()
    if existing:
        url = f"http://{config.HOST}:{existing}/"
        if desktop:
            log.warning("another ClipMaker is using %s (at %s)", config.DATA_DIR, url)
            shell_line("ERROR", code="already_running", port=existing)
            sys.exit(3)
        print(f"ClipMaker is already running. Opening {url}")
        if os.environ.get("CLIPMAKER_NO_BROWSER") != "1":
            webbrowser.open(url)
        return
    from backend.services import datafolder

    datafolder.take_incoming()  # a database brought over from the browser version, waiting for this restart
    db.migrate()
    if desktop:
        threading.Thread(target=datafolder.finish_move, name="finish-move", daemon=True).start()
    else:
        datafolder.remember_browser_folder()
    if os.environ.get("CLIPMAKER_TEST_LOCAL_LINKS") == "1":
        logging.getLogger("clipmaker").warning("Test setting on: links to this computer are allowed.")
    if os.environ.get("CLIPMAKER_TEST_PLATFORMS"):
        logging.getLogger("clipmaker").warning("Test setting on: platforms are replaced by a fake one on this computer.")
    if os.environ.get("CLIPMAKER_TEST_CLOCK") == "1":
        logging.getLogger("clipmaker").warning("Test setting on: the plan's clock can be moved forward by tests.")
    port = int(os.environ.get("CLIPMAKER_PORT") or 0) or _pick_port()
    url = _url = f"http://{config.HOST}:{port}/"

    worker = subprocess.Popen(
        config.self_command("worker"),
        cwd=str(config.ROOT),
        stdin=subprocess.PIPE,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    config.RUN_FILE.write_text(json.dumps({"port": port, "pid": os.getpid()}))

    app = create_app(port=port)
    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame) -> None:  # Ctrl+C or a stop signal
            STOPPING.set()
            super().handle_exit(sig, frame)

    # Stopping waits at most 2 seconds for open pages (a download, say) before closing them.
    server = Server(
        uvicorn.Config(app, host=config.HOST, port=port, log_level="warning", access_log=False, timeout_graceful_shutdown=2)
    )

    def stop(*_args) -> None:
        STOPPING.set()
        server.should_exit = True

    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, stop)  # terminal window closed

    if desktop:
        # The desktop app keeps a pipe to us open while it runs. When it closes (the app quits, or crashes),
        # stop cleanly, so nothing is left running.
        pipe = proc.take_stdin()

        def watch_shell() -> None:
            proc.wait_for_pipe_close(pipe)
            log.info("the desktop app closed; stopping")
            stop()

        threading.Thread(target=watch_shell, name="shell-watch", daemon=True).start()
        _when_ready(url, lambda: shell_line("READY", port=port, url=url, version=config.APP_VERSION))
    else:
        print()
        print(f"  ClipMaker is running at {url}")
        print("  Keep this window open while you use it. Close it to stop ClipMaker.")
        print()
        _when_ready(url, _open_browser)
    if db.get_setting("phone_access"):  # left on last time (brief section 5.6)
        try:
            phone.start(app)
        except ClipMakerError as exc:
            log.warning("phone access couldn't start: %s", exc.friendly.message)
    from backend.services import accounts

    accounts.start_health()  # keeps connected accounts' sign-ins alive while the app runs (brief section 7.3)
    try:
        server.run()
    except KeyboardInterrupt:
        pass  # Ctrl+C: the server already stopped cleanly and passed the key press on; no error to show
    finally:
        accounts.stop_health()
        phone.stop()
        try:
            if worker.stdin:
                worker.stdin.close()  # tells the worker to stop and clean up
            worker.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            worker.kill()
        try:
            info = json.loads(config.RUN_FILE.read_text())
            if info.get("pid") == os.getpid():
                config.RUN_FILE.unlink()
        except (OSError, ValueError):
            pass
        print("ClipMaker stopped.")
    proc.exit_now(0)


if __name__ == "__main__":
    run()
