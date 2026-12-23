"""Links: reading details, downloading with progress, cancelling, resuming and friendly errors.

The downloader is pointed at a small web server on this computer that serves a generated video, so these
tests need no internet. Normally ClipMaker refuses links to this computer; the tests switch that check off.
"""

import http.server
import json
import threading
import time
from pathlib import Path

import pytest

from backend.errors import Cancelled, ClipMakerError
from backend.pipeline import fetch, runner
from backend.services import proc, storage

from tests.fixtures import make_video

pytestmark = pytest.mark.slow


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path):
        self.root = root
        self.bytes_per_second = 0  # 0 = as fast as possible
        self.requests: list[tuple[str, str]] = []  # (path, Range header)
        super().__init__(("127.0.0.1", 0), _Handler)


class _Handler(http.server.BaseHTTPRequestHandler):
    server: _Server

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self._serve(head=True)

    def do_GET(self):
        self._serve(head=False)

    def _serve(self, head: bool):
        self.server.requests.append((self.path, self.headers.get("Range", "")))
        if self.path.startswith("/gone"):
            self.send_error(404)
            return
        if self.path.startswith("/page"):
            body = b"<html><head><title>Just a page</title></head><body>No video here.</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        f = self.server.root / self.path.lstrip("/").split("?")[0]
        if not f.is_file():
            self.send_error(404)
            return
        data = f.read_bytes()
        start = 0
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            start = int(rng[6:].split("-")[0] or 0)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        if head:
            return
        chunk = 32 * 1024
        try:
            for i in range(start, len(data), chunk):
                self.wfile.write(data[i: i + chunk])
                if self.server.bytes_per_second:
                    time.sleep(chunk / self.server.bytes_per_second)
        except (BrokenPipeError, ConnectionResetError):
            pass


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    make_video(root / "talk.mp4", duration=40, size="640x360")
    server = _Server(root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()


@pytest.fixture(autouse=True)
def allow_this_computer(monkeypatch, site):
    monkeypatch.setattr(fetch, "_is_private_host", lambda host: False)
    site.bytes_per_second = 0
    site.requests.clear()


def url(site, path="talk.mp4") -> str:
    return f"http://127.0.0.1:{site.server_address[1]}/{path}"


def test_still_refuses_this_computer_without_the_test_switch(monkeypatch):
    monkeypatch.undo()
    with pytest.raises(ClipMakerError) as e:
        fetch.check_url("http://127.0.0.1:9/video.mp4")
    assert e.value.code == "unsafe_link"


def test_inspect_reads_details(site):
    info = fetch.inspect(url(site))
    assert info.title == "talk"
    assert not info.is_live


def test_download_reports_progress_and_writes_one_file(site, tmp_path):
    site.bytes_per_second = 400_000
    seen: list[float] = []
    path = fetch.download(url(site), tmp_path / "p" / "source", expected_seconds=40,
                          on_progress=lambda f, m: seen.append(f))
    assert path.name == "source.mp4"
    assert path.stat().st_size == (site.root / "talk.mp4").stat().st_size
    assert [p.name for p in (tmp_path / "p" / "source").iterdir()] == ["source.mp4"]
    assert len(seen) >= 3 and seen[-1] == 1.0
    assert all(b >= a for a, b in zip(seen, seen[1:])), "progress never goes backwards"


def test_cancel_stops_the_download_then_it_resumes(site, tmp_path):
    size = (site.root / "talk.mp4").stat().st_size
    site.bytes_per_second = size // 6  # about 6 seconds in all
    dest = tmp_path / "p" / "source"
    token = proc.CancelToken()
    progress: list[float] = []
    pressed: list[float] = []

    def on_progress(f, m):
        progress.append(f)
        if f > 0.25 and not pressed:
            pressed.append(time.monotonic())  # like pressing Cancel a quarter of the way in
            token.set()

    with pytest.raises(Cancelled):
        fetch.download(url(site), dest, cancel=token, on_progress=on_progress)
    took = time.monotonic() - pressed[0]
    print(f"stopped {took:.2f} s after cancel")
    assert took < 2, f"cancel should stop the download promptly, took {took:.1f} s"
    assert storage.source_file(dest.parent) is None, "a half-finished file must not look finished"
    partial = sum(f.stat().st_size for f in dest.iterdir())
    assert 0 < partial < size

    site.requests.clear()
    site.bytes_per_second = 0
    path = fetch.download(url(site), dest)
    assert path.stat().st_size == size
    assert any(r.startswith("bytes=") and int(r[6:].split("-")[0]) > 0 for _, r in site.requests), \
        "the second try should continue from where the first stopped"


def test_missing_video_is_a_friendly_error(site, tmp_path):
    with pytest.raises(ClipMakerError) as e:
        fetch.inspect(url(site, "gone/video.mp4"))
    assert e.value.code == "private"
    assert e.value.friendly.title and e.value.friendly.action


def test_page_without_video_is_a_friendly_error(site):
    with pytest.raises(ClipMakerError) as e:
        fetch.inspect(url(site, "page.html"))
    assert e.value.code == "unsupported_site"


def test_inspect_endpoint_and_link_project_to_clips(client, site, fake_listening):
    r = client.post("/api/inspect", json={"url": url(site)})
    assert r.status_code == 200 and r.json()["ok"], r.text
    r = client.post("/api/projects", json={"url": url(site), "options": {"length": "short", "count": 1}})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    while (job := runner.claim(("process", "more", "render"))) is not None:
        runner.run_job(job)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "done", json.dumps(p.get("error"))
    assert p["title"] == "talk"
    assert p["clips"] and p["clips"][0]["status"] == "done"


def test_cancel_during_download_then_finish_the_rest(client, site, fake_listening):
    size = (site.root / "talk.mp4").stat().st_size
    site.bytes_per_second = size // 8
    link = url(site, "talk.mp4?copy=2")  # a link not used before, so there is no earlier download to reuse
    r = client.post("/api/projects", json={"url": link, "options": {"length": "short", "count": 1}})
    pid = r.json()["id"]
    job = runner.claim(("process", "more", "render"))
    worker = threading.Thread(target=runner.run_job, args=(job,))
    worker.start()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        p = client.get(f"/api/projects/{pid}").json()
        if p["stage"] == "fetch" and p["job"] and p["job"]["stage_progress"] > 0.1:
            break
        time.sleep(0.2)
    else:
        worker.join(timeout=60)
        pytest.fail(f"the download never started: {p.get('stage')} {p.get('job')}")
    assert client.post(f"/api/projects/{pid}/cancel").json()["ok"]
    worker.join(timeout=10)
    assert not worker.is_alive(), "cancel should stop the job within a few seconds"
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "cancelled"

    site.bytes_per_second = 0
    site.requests.clear()
    assert client.post(f"/api/projects/{pid}/resume").status_code == 200
    while (job := runner.claim(("process", "more", "render"))) is not None:
        runner.run_job(job)
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "done", json.dumps(p.get("error"))
    assert any(r.startswith("bytes=") and int(r[6:].split("-")[0]) > 0 for _, r in site.requests)
