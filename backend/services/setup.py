"""First-run downloads with progress: video tools (if needed), the speech model and the face finder."""

from __future__ import annotations

import logging
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

from backend import config, db
from backend.models import SetupItem, SetupStatus
from backend.pipeline import transcribe
from backend.services import ffmpeg
from backend.services.storage import dir_size

log = logging.getLogger("clipmaker.setup")

YUNET_URL = "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx"
YUNET_SIZE_MB = 0.23


def yunet_path() -> Optional[Path]:
    for p in (config.YUNET_MODEL, config.MODELS_DIR / config.YUNET_MODEL.name):
        if p.exists() and p.stat().st_size > 100_000:
            return p
    return None


class _Setup:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None
        self.items: dict[str, SetupItem] = {}

    # what is needed right now
    def needed(self) -> list[SetupItem]:
        items: list[SetupItem] = []
        if ffmpeg.find_tools() is None:
            items.append(SetupItem(id="ffmpeg", label="Video tools (ffmpeg)", size_mb=0, status="waiting",
                                   message="Size shown when the download starts"))
        name = transcribe.model_name_for(db.get_setting("speech_quality"))
        if not transcribe.model_ready(name):
            quality = transcribe.resolve_quality(db.get_setting("speech_quality"))
            label = f"Listening model ({config.SPEECH_MODELS[quality]['label']})"
            items.append(SetupItem(id=f"speech:{name}", label=label,
                                   size_mb=config.SPEECH_MODELS[quality]["size_mb"], status="waiting"))
        if yunet_path() is None:
            items.append(SetupItem(id="yunet", label="Face finder", size_mb=YUNET_SIZE_MB, status="waiting"))
        return items

    def status(self) -> SetupStatus:
        with self.lock:
            running = self.thread is not None and self.thread.is_alive()
            if running:
                return SetupStatus(ready=False, running=True, items=list(self.items.values()))
        needed = self.needed()
        with self.lock:
            # keep failed states visible so the user sees what went wrong
            shown = []
            for item in needed:
                previous = self.items.get(item.id)
                shown.append(previous if previous and previous.status == "failed" else item)
        return SetupStatus(ready=not needed, running=False, items=shown)

    def start(self) -> SetupStatus:
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                return SetupStatus(ready=False, running=True, items=list(self.items.values()))
            self.items = {i.id: i for i in self.needed()}
            if not self.items:
                return SetupStatus(ready=True, running=False, items=[])
            self.thread = threading.Thread(target=self._run, name="setup", daemon=True)
            self.thread.start()
        return self.status()

    def _update(self, item_id: str, **changes) -> None:
        with self.lock:
            item = self.items.get(item_id)
            if item:
                self.items[item_id] = item.model_copy(update=changes)

    def _run(self) -> None:
        for item_id in list(self.items):
            self._update(item_id, status="downloading", progress=0.0, message="")
            try:
                if item_id == "ffmpeg":
                    self._get_ffmpeg()
                elif item_id.startswith("speech:"):
                    self._get_speech(item_id.split(":", 1)[1], item_id)
                elif item_id == "yunet":
                    self._get_yunet()
                self._update(item_id, status="done", progress=1.0, message="")
            except Exception as exc:  # shown to the user with a retry button
                log.exception("setup item %s failed", item_id)
                self._update(item_id, status="failed", message=_explain(exc))

    def _watch(self, item_id: str, path_fn, total_bytes: float, stop: threading.Event) -> None:
        while not stop.wait(0.5):
            done = path_fn()
            if total_bytes > 0:
                self._update(item_id, progress=min(0.99, done / total_bytes),
                             message=f"{done / 1e6:.0f} of {total_bytes / 1e6:.0f} MB")
            else:
                self._update(item_id, message=f"{done / 1e6:.0f} MB so far")

    def _get_ffmpeg(self) -> None:
        target = ffmpeg.static_download_target()
        size = _remote_size_for_static()
        if size:
            self._update("ffmpeg", size_mb=round(size / 1e6, 1), message="")
        stop = threading.Event()
        watcher = threading.Thread(
            target=self._watch,
            args=("ffmpeg", lambda: target.stat().st_size if target and target.exists() else 0, size or 0, stop),
            daemon=True,
        )
        watcher.start()
        try:
            found = ffmpeg.find_tools(download_static=True, refresh=True)
        finally:
            stop.set()
        if found is None:
            raise RuntimeError("The downloaded video tools can't add captions. Please install ffmpeg yourself.")

    def _get_speech(self, name: str, item_id: str) -> None:
        size = transcribe.download_size_bytes(name)
        if size:
            self._update(item_id, size_mb=round(size / 1e6))
        else:
            size = next(m["size_mb"] for m in config.SPEECH_MODELS.values() if m["name"] == name) * 1e6
        stop = threading.Event()
        watcher = threading.Thread(target=self._watch, args=(item_id, lambda: dir_size(transcribe.model_dir(name)), size, stop), daemon=True)
        watcher.start()
        try:
            transcribe.download_model(name)
        finally:
            stop.set()

    def _get_yunet(self) -> None:
        dest = config.MODELS_DIR / config.YUNET_MODEL.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        with urllib.request.urlopen(YUNET_URL, timeout=60) as resp, open(tmp, "wb") as f:
            while chunk := resp.read(1 << 16):
                f.write(chunk)
        if tmp.stat().st_size < 100_000:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("the face finder download was incomplete")
        tmp.replace(dest)


def _remote_size_for_static() -> Optional[int]:
    try:
        from static_ffmpeg import run as static_run

        url = static_run.get_platform_http_zip()
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=15) as resp:
            length = resp.headers.get("Content-Length")
            return int(length) if length else None
    except Exception:
        return None


def _explain(exc: Exception) -> str:
    text = str(exc).lower()
    if any(k in text for k in ("getaddrinfo", "name resolution", "network", "connection", "timed out", "offline", "urlopen")):
        return "The download didn't work. Check your internet connection and try again."
    if "no space" in text or "disk" in text:
        return "There isn't enough free disk space."
    return f"The download didn't finish ({str(exc)[:160]})."


SETUP = _Setup()


def wait_until_done(timeout: float = 3600) -> SetupStatus:
    start = time.time()
    while time.time() - start < timeout:
        st = SETUP.status()
        if not st.running:
            return st
        time.sleep(0.5)
    return SETUP.status()
