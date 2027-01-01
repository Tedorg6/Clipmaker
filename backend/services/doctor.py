"""Health checks for the "Check my setup" page. Each item is a tick or a plain-English problem."""

from __future__ import annotations

import platform
import sys

from backend import config, db
from backend.models import HealthItem, HealthReport
from backend.pipeline import fetch, transcribe
from backend.services import ffmpeg, secrets, setup
from backend.services.storage import free_bytes

MIN_FREE_GB = 5


def check_all() -> HealthReport:
    items = [
        _python(),
        *_ffmpeg(),
        _ytdlp(),
        _deno(),
        _speech(),
        _faces(),
        _fonts(),
        _disk(),
        _gpu(),
        _api_key(),
    ]
    ok = all(i.ok or i.optional for i in items)
    return HealthReport(ok=ok, items=items)


def _python() -> HealthItem:
    v = sys.version_info
    ok = (v.major, v.minor) >= (3, 11)
    return HealthItem(
        id="python", label="Python", ok=ok,
        message=f"Python {v.major}.{v.minor}.{v.micro} on {platform.system()} {platform.machine()}"
        if ok else f"Python {v.major}.{v.minor} is too old. Restart ClipMaker with its start file to fix this.",
    )


def _ffmpeg() -> list[HealthItem]:
    found = ffmpeg.find_tools(refresh=True)
    if found is None:
        return [HealthItem(
            id="ffmpeg", label="Video tools (ffmpeg)", ok=False,
            message="No copy of ffmpeg that can add captions was found.",
            fix="ffmpeg", fix_label="Download video tools",
        )]
    where = {"system": "installed on this computer", "static": "downloaded by ClipMaker", "env": "chosen in settings",
             "bundled": "came with ClipMaker"}[found.source]
    items = [HealthItem(id="ffmpeg", label="Video tools (ffmpeg)", ok=True, message=f"Version {found.version}, {where}")]
    hdr_ok = "zscale" in found.filters and "tonemap" in found.filters
    items.append(HealthItem(
        id="ffmpeg_filters", label="Captions, loudness and blur filters", ok=True,
        message="All present" + ("" if hdr_ok else ". HDR colour fixing isn't available, so HDR videos may look pale."),
    ))
    hw = ffmpeg.hardware_encoder() if db.get_setting("hardware_encoder") else None
    items.append(HealthItem(
        id="encoder", label="Video encoder", ok=True, optional=True,
        message=f"Using the graphics chip ({hw})" if hw else "Using the processor (libx264)",
    ))
    return items


def _ytdlp() -> HealthItem:
    version = fetch.ytdlp_version()
    if not version:
        return HealthItem(id="ytdlp", label="Video downloader (yt-dlp)", ok=False,
                          message="The downloader doesn't start.", fix="ytdlp", fix_label="Reinstall downloader")
    extra = " (updated copy)" if fetch.overlay_active() else ""
    return HealthItem(id="ytdlp", label="Video downloader (yt-dlp)", ok=True, message=f"Version {version}{extra}",
                      fix="ytdlp", fix_label="Update downloader")


def _deno() -> HealthItem:
    version = fetch.deno_version()
    if not version:
        return HealthItem(id="deno", label="JavaScript runtime (for YouTube)", ok=False,
                          message="Deno is missing, so YouTube downloads may fail.", fix="ytdlp", fix_label="Reinstall downloader")
    return HealthItem(id="deno", label="JavaScript runtime (for YouTube)", ok=True, message=f"Deno {version}")


def _speech() -> HealthItem:
    quality = transcribe.resolve_quality(db.get_setting("speech_quality"))
    name = config.SPEECH_MODELS[quality]["name"]
    label = config.SPEECH_MODELS[quality]["label"]
    if transcribe.model_ready(name):
        return HealthItem(id="speech", label="Listening model", ok=True, message=f"{label} model is ready")
    return HealthItem(id="speech", label="Listening model", ok=False,
                      message=f"The {label} model isn't downloaded yet (about {config.SPEECH_MODELS[quality]['size_mb']} MB).",
                      fix="setup", fix_label="Download it")


def _faces() -> HealthItem:
    if setup.yunet_path():
        return HealthItem(id="faces", label="Face finder", ok=True, message="Ready")
    return HealthItem(id="faces", label="Face finder", ok=False,
                      message="Missing, so clips will be centred instead of following faces.",
                      fix="setup", fix_label="Download it")


def _fonts() -> HealthItem:
    fonts = list(config.FONTS_DIR.glob("*.ttf")) + list(config.FONTS_DIR.glob("*.otf"))
    if fonts:
        return HealthItem(id="fonts", label="Caption fonts", ok=True, message=f"{len(fonts)} fonts bundled")
    return HealthItem(id="fonts", label="Caption fonts", ok=False,
                      message="The caption fonts are missing. Download ClipMaker again to restore them.")


def _disk() -> HealthItem:
    free = free_bytes()
    gb = free / 1024**3
    ok = gb >= MIN_FREE_GB
    return HealthItem(id="disk", label="Free disk space", ok=ok,
                      message=f"{gb:.1f} GB free" if ok else f"Only {gb:.1f} GB free. Long videos need {MIN_FREE_GB} GB or more.",
                      fix=None if ok else "storage", fix_label=None if ok else "Free up space")


def _gpu() -> HealthItem:
    if transcribe.cuda_available():
        return HealthItem(id="gpu", label="Graphics card", ok=True, optional=True,
                          message="NVIDIA graphics card found, so listening uses the Best model by default")
    return HealthItem(id="gpu", label="Graphics card", ok=True, optional=True,
                      message="No NVIDIA graphics card. Listening runs on the processor, which is slower but works.")


def _api_key() -> HealthItem:
    mode = db.get_setting("picking_mode")
    has = secrets.has_api_key()
    if mode == "ai" and not has:
        return HealthItem(id="api_key", label="AI clip picking", ok=False, optional=True,
                          message="AI mode is on but no key is saved, so free mode will be used.",
                          fix="settings", fix_label="Open Settings")
    if has:
        return HealthItem(id="api_key", label="AI clip picking", ok=True, optional=True,
                          message="A key is saved" + (" and AI mode is on" if mode == "ai" else ". Free mode is on."))
    return HealthItem(id="api_key", label="AI clip picking", ok=True, optional=True,
                      message="Not set up. Free mode works without it.")
