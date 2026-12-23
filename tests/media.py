"""Real test media kept in a cache folder between runs: a video of people talking (made from public
sample recordings) and the small "base" listening model. Both need the internet the first time only."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

CACHE = Path(tempfile.gettempdir()) / "clipmaker-test-cache"
SAMPLES = ["1.flac", "2.flac", "3.flac", "4.flac"]  # public test recordings, dataset Narsil/asr_dummy


def speech_video() -> Path:
    """About a minute of talking over a test pattern."""
    from huggingface_hub import hf_hub_download

    from backend.services import ffmpeg

    CACHE.mkdir(parents=True, exist_ok=True)
    out = CACHE / "speech_video.mp4"
    if out.exists():
        return out
    paths = [hf_hub_download("Narsil/asr_dummy", f, repo_type="dataset", local_dir=CACHE / "samples") for f in SAMPLES]
    t = ffmpeg.tools()
    inputs = sum((["-i", p] for p in paths), [])
    pads = "".join(f"[{i}:a]aresample=48000,apad=pad_dur=1.2[a{i}];" for i in range(len(paths)))
    concat = "".join(f"[a{i}]" for i in range(len(paths)))
    tmp = out.with_suffix(".part.mp4")
    subprocess.run([t.ffmpeg, "-v", "error", "-y", *inputs, "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
                    "-filter_complex", f"{pads}{concat}concat=n={len(paths)}:v=0:a=1,aloop=loop=3:size=3000000[a]",
                    "-map", f"{len(paths)}:v", "-map", "[a]", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "35", "-c:a", "aac", str(tmp)], check=True, stdin=subprocess.DEVNULL)
    tmp.replace(out)
    return out


def base_model_dir() -> Path:
    """The "base" listening model, downloaded into the cache once."""
    from backend import config
    from backend.pipeline import transcribe

    models = CACHE / "models"
    models.mkdir(parents=True, exist_ok=True)
    saved = config.MODELS_DIR
    config.MODELS_DIR = models
    try:
        if not transcribe.model_ready("base"):
            transcribe.download_model("base")
        return transcribe.model_dir("base")
    finally:
        config.MODELS_DIR = saved


def copy_base_model(models_dir: Path) -> None:
    src = base_model_dir()
    dst = models_dir / src.name
    if not dst.exists():
        shutil.copytree(src, dst)
