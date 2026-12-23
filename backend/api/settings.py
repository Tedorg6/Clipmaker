"""Settings, API key, setup check, first-run downloads, storage and tools."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from fastapi import APIRouter

from backend import config, db
from backend.api.common import fail
from backend.models import (
    ActionResult, ApiKeyRequest, CleanupRequest, CleanupResult, ClipOptions, HealthReport,
    KeyTestResult, SettingsOut, SettingsUpdate, SetupStatus, StorageOut,
)
from backend.pipeline import fetch, select_ai, transcribe
from backend.services import doctor, ffmpeg, secrets, setup, storage

router = APIRouter(prefix="/api", tags=["settings"])


def _settings_out() -> SettingsOut:
    s = db.all_settings()
    quality = transcribe.resolve_quality(s.get("speech_quality"))
    return SettingsOut(
        picking_mode=s["picking_mode"],
        ai_model=s["ai_model"] if s["ai_model"] in config.AI_MODELS else config.AI_DEFAULT_MODEL,
        ai_models=[{"key": k, "id": v["id"], "label": v["label"], "input": v["input"], "output": v["output"],
                    "per_hour": round(select_ai.estimate(3600, k), 4), "per_10_min": round(select_ai.estimate(600, k), 4)}
                   for k, v in config.AI_MODELS.items()],
        ai_prices_checked=config.AI_PRICES_CHECKED,
        ai_cost_confirmed=bool(s.get("ai_cost_confirmed")),
        has_api_key=secrets.has_api_key(),
        key_storage=secrets.storage_kind(),
        speech_quality=quality,
        speech_models=[{"key": k, "label": v["label"], "size_mb": v["size_mb"],
                        "ready": transcribe.model_ready(v["name"])} for k, v in config.SPEECH_MODELS.items()],
        language=s.get("language") or "auto",
        video_quality=s.get("video_quality") or "1080",
        projects_dir=str(storage.projects_root()),
        keep_originals_days=int(s.get("keep_originals_days") or 0),
        hardware_encoder=bool(s.get("hardware_encoder")),
        default_options=ClipOptions(**(s.get("default_options") or {})),
        notify_when_done=bool(s.get("notify_when_done")),
        data_dir=str(config.DATA_DIR),
        logs_dir=str(config.LOGS_DIR),
    )


@router.get("/settings", response_model=SettingsOut)
def get_settings() -> SettingsOut:
    return _settings_out()


@router.put("/settings", response_model=SettingsOut)
def put_settings(body: SettingsUpdate) -> SettingsOut:
    changes = body.model_dump(exclude_none=True)
    if "ai_model" in changes and changes["ai_model"] not in config.AI_MODELS:
        raise fail("unexpected", message="Unknown model choice.")
    if "projects_dir" in changes:
        path = Path(changes["projects_dir"]).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".clipmaker_write_test"
            probe.write_text("ok")
            probe.unlink()
        except OSError:
            raise fail("unexpected", message="I can't save files in that folder. Choose another one.")
        changes["projects_dir"] = str(path.resolve())
    for key, value in changes.items():
        if key == "default_options":
            value = ClipOptions(**value).model_dump()
        db.set_setting(key, value)
    return _settings_out()


@router.put("/settings/api-key", response_model=SettingsOut)
def save_api_key(body: ApiKeyRequest) -> SettingsOut:
    secrets.set_api_key(body.key)
    return _settings_out()


@router.delete("/settings/api-key", response_model=SettingsOut)
def remove_api_key() -> SettingsOut:
    secrets.delete_api_key()
    db.set_setting("picking_mode", "free")
    return _settings_out()


@router.post("/settings/test-key", response_model=KeyTestResult)
def test_key() -> KeyTestResult:
    key = secrets.get_api_key()
    if not key:
        return KeyTestResult(ok=False, message="No key is saved yet.")
    ok, message = select_ai.test_key(key)
    return KeyTestResult(ok=ok, message=message)


@router.get("/health", response_model=HealthReport)
def health() -> HealthReport:
    return doctor.check_all()


@router.get("/ping")
def ping() -> dict:
    return {"ok": True, "app": config.APP_NAME, "version": config.APP_VERSION}


@router.post("/health/fix/{fix_id}", response_model=ActionResult)
def health_fix(fix_id: str) -> ActionResult:
    if fix_id in ("setup", "ffmpeg"):
        setup.SETUP.start()
        return ActionResult(ok=True, message="Downloading. You can watch progress on the setup screen.")
    if fix_id == "ytdlp":
        ok, msg = fetch.update_downloader()
        return ActionResult(ok=ok, message=msg)
    raise fail("unexpected", message="There's no automatic fix for that.")


@router.get("/setup", response_model=SetupStatus)
def setup_status() -> SetupStatus:
    return setup.SETUP.status()


@router.post("/setup/start", response_model=SetupStatus)
def setup_start() -> SetupStatus:
    return setup.SETUP.start()


_update_lock = threading.Lock()


@router.post("/tools/update-downloader", response_model=ActionResult)
def update_downloader() -> ActionResult:
    if not _update_lock.acquire(blocking=False):
        return ActionResult(ok=False, message="An update is already running.")
    try:
        ok, msg = fetch.update_downloader()
        return ActionResult(ok=ok, message=msg)
    finally:
        _update_lock.release()


@router.post("/tools/open-folder/{which}", response_model=ActionResult)
def open_folder(which: str) -> ActionResult:
    folders = {"logs": config.LOGS_DIR, "data": config.DATA_DIR, "projects": storage.projects_root()}
    path = folders.get(which)
    if path is None:
        raise fail("unexpected", message="Unknown folder.")
    path.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return ActionResult(ok=False, message=f"I couldn't open the folder. It's here: {path}")
    return ActionResult(ok=True, message=str(path))


@router.get("/storage", response_model=StorageOut)
def storage_usage() -> StorageOut:
    root = storage.projects_root()
    originals = clips = other = 0
    for child in root.iterdir() if root.exists() else []:
        if not child.is_dir():
            continue
        o = storage.dir_size(child / "source")
        c = storage.dir_size(child / "clips")
        originals += o
        clips += c
        other += storage.dir_size(child) - o - c
    models = storage.dir_size(config.MODELS_DIR)
    return StorageOut(
        total_bytes=originals + clips + other + models,
        originals_bytes=originals,
        clips_bytes=clips,
        other_bytes=other + models,
        free_bytes=storage.free_bytes(),
        projects_dir=str(root),
    )


@router.post("/storage/cleanup", response_model=CleanupResult)
def storage_cleanup(body: CleanupRequest) -> CleanupResult:
    """Delete original videos of finished projects and leftover temporary files. Clips stay."""
    freed = 0
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM projects")]
        busy = {r["project_id"] for r in conn.execute("SELECT project_id FROM jobs WHERE status IN ('queued','running')")}
    for row in rows:
        if row["id"] in busy:
            continue
        pdir = storage.project_dir(row)
        if body.temp:
            freed += storage.dir_size(pdir / "temp")
            storage.clear_temp(pdir)
        if body.originals and row["status"] == "done":
            src = pdir / "source"
            size = storage.dir_size(src)
            for f in src.iterdir() if src.exists() else []:
                f.unlink(missing_ok=True)
            freed += size
    return CleanupResult(freed_bytes=freed)


@router.get("/tools/ffmpeg-info")
def ffmpeg_info() -> dict:
    found = ffmpeg.find_tools()
    return {"found": bool(found), "source": found.source if found else None, "version": found.version if found else None}
