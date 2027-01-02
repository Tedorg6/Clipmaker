"""Settings, API key, setup check, first-run downloads, storage and tools."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from fastapi import APIRouter

from backend import about as about_parts, config, db
from backend.api.common import fail
from backend.models import (
    AboutGroupOut, AboutOut, AboutPartOut, ActionResult, ApiKeyRequest, CleanupRequest, CleanupResult, ClipOptions, HealthReport, LicenseOut,
    KeyTestResult, SettingsOut, SettingsUpdate, SetupStatus, StorageOut,
)
from backend.pipeline import fetch, select_ai, transcribe
from backend.services import doctor, ffmpeg, notify, secrets, setup, storage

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
        ai_budget=round(float(s.get("ai_budget") if s.get("ai_budget") is not None else config.DEFAULT_SETTINGS["ai_budget"]), 2),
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
        notify_when_done=notify.wanted(),
        hook_new_clips=bool(s.get("hook_new_clips")),
        find_speakers=bool(s.get("find_speakers", True)),
        learn_from_me=bool(s.get("learn_from_me", True)),
        data_dir=str(config.DATA_DIR),
        logs_dir=str(config.LOGS_DIR),
    )


@router.get("/about", response_model=AboutOut)
def about() -> AboutOut:
    """The version, and everything ClipMaker includes or downloads, with each part's license (see backend/about.py)."""
    groups = [AboutGroupOut(title=g["title"], note=g["note"], parts=[
        AboutPartOut(name=p.name, version=p.version, use=p.use, license=p.license, source=about_parts.SOURCES[p.source],
                     license_id=p.license_id) for p in g["parts"]]) for g in about_parts.groups()]
    return AboutOut(version=config.APP_VERSION, groups=groups)


@router.get("/about/licenses/{license_id}", response_model=LicenseOut)
def license_text(license_id: str) -> LicenseOut:
    found = about_parts.license_text(license_id)
    if found is None:
        raise fail("unexpected", 404, message="That license isn't in ClipMaker's list.")
    return LicenseOut(name=found[0], text=found[1])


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
    if "ai_budget" in changes:
        changes["ai_budget"] = round(float(changes["ai_budget"]), 2)
    for key, value in changes.items():
        if key == "default_options":
            value = ClipOptions(**value).model_dump()
        db.set_setting(key, value)
    if changes.get("keep_originals_days"):
        storage.expire_originals()  # apply the new limit now, not at the next hourly check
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
            subprocess.Popen(["open", str(path)], stdin=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return ActionResult(ok=False, message=f"I couldn't open the folder. It's here: {path}")
    return ActionResult(ok=True, message=str(path))


@router.get("/storage", response_model=StorageOut)
def storage_usage() -> StorageOut:
    return StorageOut(**storage.usage(), projects_dir=str(storage.projects_root()))


@router.post("/storage/cleanup", response_model=CleanupResult)
def storage_cleanup(body: CleanupRequest) -> CleanupResult:
    """Delete original videos of finished projects and leftover temporary files. Clips stay."""
    return CleanupResult(freed_bytes=storage.free_up_space(originals=body.originals, temp=body.temp))


@router.get("/tools/ffmpeg-info")
def ffmpeg_info() -> dict:
    found = ffmpeg.find_tools()
    return {"found": bool(found), "source": found.source if found else None, "version": found.version if found else None}
