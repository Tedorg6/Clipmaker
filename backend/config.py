"""Settings, paths and tunable defaults. Every number you might want to tweak lives here."""

from __future__ import annotations

import os
from pathlib import Path

# Model downloads: no usage reporting (no analytics, as promised in Settings), plain HTTP downloads so the
# setup screen can show steady progress, and no progress bars cluttering the console window.
for _key in ("HF_HUB_DISABLE_TELEMETRY", "HF_HUB_DISABLE_XET", "HF_HUB_DISABLE_PROGRESS_BARS", "HF_HUB_DISABLE_IMPLICIT_TOKEN"):
    os.environ.setdefault(_key, "1")

APP_NAME = "ClipMaker"
APP_VERSION = "0.1.0"

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
ASSETS_DIR = BACKEND_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
YUNET_MODEL = ASSETS_DIR / "models" / "face_detection_yunet_2023mar.onnx"
FRONTEND_DIST = ROOT / "frontend" / "dist"

DATA_DIR = Path(os.environ.get("CLIPMAKER_DATA", ROOT / "data")).resolve()
DB_PATH = DATA_DIR / "clipmaker.db"
DEFAULT_PROJECTS_DIR = DATA_DIR / "projects"
MODELS_DIR = DATA_DIR / "models"
TOOLS_DIR = DATA_DIR / "tools"
YTDLP_OVERLAY_DIR = TOOLS_DIR / "yt-dlp"  # "Update downloader" installs newer yt-dlp here
LOGS_DIR = DATA_DIR / "logs"
RUN_FILE = DATA_DIR / "running.json"  # port + pid of the running app

HOST = "127.0.0.1"
DEFAULT_PORT = 8765

# --- AI clip picking -------------------------------------------------------
# Prices are US dollars per million tokens. Check them against
# https://platform.claude.com/docs/en/about-claude/pricing before relying on estimates.
AI_MODELS: dict[str, dict] = {
    "balanced": {"id": "claude-sonnet-5-5", "label": "Balanced", "input": 2.00, "output": 10.00},
    "cheaper": {"id": "claude-haiku-5-5", "label": "Cheaper", "input": 0.10, "output": 0.50},
    "smartest": {"id": "claude-opus-5-5", "label": "Smartest", "input": 4.00, "output": 20.00},
}
AI_DEFAULT_MODEL = "balanced"
AI_PRICES_CHECKED = "2026-12-10"
AI_EFFORT = "medium"
AI_MAX_OUTPUT_TOKENS = 16000
AI_CHUNK_SENTENCES = 3000  # sentences per request (about 5 hours of talking) before splitting
AI_CHUNK_OVERLAP = 40
AI_TIMEOUT_SECONDS = 180

# --- Speech to text --------------------------------------------------------
# Sizes are the approximate download size of each model.
SPEECH_MODELS: dict[str, dict] = {
    "fast": {"name": "base", "label": "Fast", "size_mb": 145},
    "balanced": {"name": "small", "label": "Balanced", "size_mb": 485},
    "best": {"name": "turbo", "label": "Best", "size_mb": 1620},
}
SPEECH_REPOS = {
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}

# --- Clip options ----------------------------------------------------------
LENGTHS: dict[str, tuple[float, float]] = {
    "auto": (20.0, 60.0),
    "short": (15.0, 30.0),
    "medium": (30.0, 60.0),
    "long": (60.0, 90.0),
}
# The length wheel: Auto, then 10 to 60 seconds in 5-second steps, then 75, 90, 120, 150 and 180.
WHEEL_SECONDS: list[int] = [*range(10, 61, 5), 75, 90, 120, 150, 180]
TARGET_SPREAD = (0.8, 1.2)  # a target length allows 80 to 120 % of it
COUNTS = ["auto", 3, 5, 10, 15]
SHAPES: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "16:9": (1920, 1080),
}
FRAMING_MODES = ["auto", "face", "center", "fit", "split", "manual"]
CAPTION_STYLES = ["bold", "clean", "box", "pop", "minimal", "none"]

LONG_VIDEO_WARNING_SECONDS = 3 * 3600
MAX_UPLOAD_BYTES = 40 * 1024**3
UPLOAD_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}

# --- Free-mode scoring weights (must add up to 100) -------------------------
FREE_WEIGHTS = {
    "opening": 26,
    "energy": 20,
    "reaction": 16,
    "heatmap": 14,
    "completeness": 24,
}
FREE_PENALTIES = {
    "connector_start": 14,
    "long_silence": 12,
    "intro_outro": 10,
}
MIN_GOOD_SCORE = 38  # clips below this are not "good moments"
OVERLAP_LIMIT = 0.30
PAD_BEFORE = 0.15
PAD_AFTER = 0.30

# --- Captions --------------------------------------------------------------
SAFE_TOP = 0.12
SAFE_BOTTOM = 0.20
SAFE_RIGHT = 0.12

# --- Rendering -------------------------------------------------------------
CRF = 20
AUDIO_BITRATE = "192k"
LOUDNORM = "loudnorm=I=-14:TP=-2:LRA=11"  # TP -2 leaves room for the small overshoot AAC encoding adds (aim: under -1 dBTP)
MAX_FPS = 60
REQUIRED_FILTERS = [
    "ass", "loudnorm", "crop", "sendcmd", "gblur", "scale", "overlay",
    # The editor's export: transitions, looks and adjustments, effects.
    "xfade", "lut3d", "convolution", "vignette", "blend", "rgbashift", "colorlevels", "colorchannelmixer",
    # Sound: loops, ducking under speech, Clean up voice.
    "aloop", "asetnsamples", "highpass", "afftdn", "acompressor",
]

# --- Defaults saved in the settings table ------------------------------------
DEFAULT_SETTINGS: dict[str, object] = {
    "picking_mode": "free",  # free | ai
    "ai_model": AI_DEFAULT_MODEL,
    "ai_cost_confirmed": False,
    "speech_quality": None,  # None = choose by hardware
    "language": "auto",
    "video_quality": "1080",  # 1080 | 2160
    "projects_dir": None,  # None = data/projects
    "keep_originals_days": 0,  # 0 = keep forever
    "hardware_encoder": True,
    "default_options": {
        "length": "auto",
        "count": "auto",
        "shape": "9:16",
        "caption_style": "bold",
    },
    "notify_when_done": False,
}


def cpu_threads() -> int:
    """Leave one core free so the computer stays usable."""
    return max(1, (os.cpu_count() or 2) - 1)


def ensure_dirs() -> None:
    for d in (DATA_DIR, DEFAULT_PROJECTS_DIR, MODELS_DIR, TOOLS_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)
