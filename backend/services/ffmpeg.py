"""The only place that runs ffmpeg and ffprobe.

Finds a working ffmpeg (the system one if it has every filter we need, otherwise the
`static-ffmpeg` build), runs it with progress and cancel, and reads files with ffprobe.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from backend import config
from backend.errors import ClipMakerError
from backend.services import proc

_lock = threading.Lock()
_tools: Optional["Tools"] = None


@dataclass
class Tools:
    ffmpeg: str
    ffprobe: str
    source: str  # system | static | env
    filters: set[str]
    version: str
    # The transitions this ffmpeg's xfade has (they vary between versions).
    transitions: set[str] = field(default_factory=set)


def _quiet_run(cmd: list[str], timeout: float = 30) -> str:
    out = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    return out.stdout.decode("utf-8", errors="replace")


def list_filters(ffmpeg: str) -> set[str]:
    try:
        text = _quiet_run([ffmpeg, "-hide_banner", "-filters"])
    except (OSError, subprocess.TimeoutExpired):
        return set()
    names = set()
    for line in text.splitlines():
        parts = line.split()
        # lines look like " T.C ass  V->V  Render ASS subtitles..."
        if len(parts) >= 3 and "->" in parts[2]:
            names.add(parts[1])
    return names


def xfade_transitions(ffmpeg: str) -> set[str]:
    """The transitions xfade offers, from its help (lines like "     slideleft   5   ..FV....... slide left")."""
    try:
        text = _quiet_run([ffmpeg, "-hide_banner", "-h", "filter=xfade"])
    except (OSError, subprocess.TimeoutExpired):
        return set()
    names = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1].lstrip("-").isdigit() and parts[2].startswith(".") and parts[0] != "custom":
            names.add(parts[0])
    return names


def version_of(ffmpeg: str) -> str:
    try:
        first = _quiet_run([ffmpeg, "-hide_banner", "-version"]).splitlines()[0]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return ""
    return first.replace("ffmpeg version ", "").split(" Copyright")[0].strip()


def missing_filters(filters: set[str]) -> list[str]:
    return [f for f in config.REQUIRED_FILTERS if f not in filters]


def _static_paths(download: bool) -> Optional[tuple[str, str]]:
    try:
        from static_ffmpeg import run as static_run
    except ImportError:
        return None
    if download:
        ff, fp = static_run.get_or_fetch_platform_executables_else_raise()
        return ff, fp
    exe_dir = Path(static_run.get_platform_dir())
    suffix = ".exe" if os.name == "nt" else ""
    ff, fp = exe_dir / f"ffmpeg{suffix}", exe_dir / f"ffprobe{suffix}"
    if ff.exists() and fp.exists():
        return str(ff), str(fp)
    return None


def static_download_target() -> Optional[Path]:
    """Where static-ffmpeg puts its zip while downloading (for progress display)."""
    try:
        from static_ffmpeg import run as static_run
    except ImportError:
        return None
    return Path(static_run.get_platform_dir() + ".zip")


def find_tools(download_static: bool = False, refresh: bool = False) -> Optional[Tools]:
    """Pick the ffmpeg to use. Returns None if no complete ffmpeg is available yet."""
    global _tools
    with _lock:
        if _tools is not None and not refresh:
            return _tools
        candidates: list[tuple[str, str, str]] = []
        env_ff, env_fp = os.environ.get("CLIPMAKER_FFMPEG"), os.environ.get("CLIPMAKER_FFPROBE")
        if env_ff and env_fp:
            candidates.append((env_ff, env_fp, "env"))
        if config.FROZEN:  # the copy that comes with the desktop app
            suffix = ".exe" if os.name == "nt" else ""
            b_ff, b_fp = config.BUNDLED_BIN / f"ffmpeg{suffix}", config.BUNDLED_BIN / f"ffprobe{suffix}"
            if b_ff.is_file() and b_fp.is_file():
                candidates.append((str(b_ff), str(b_fp), "bundled"))
        if os.environ.get("CLIPMAKER_FORCE_STATIC_FFMPEG") != "1":
            sys_ff, sys_fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
            if sys_ff and sys_fp:
                candidates.append((sys_ff, sys_fp, "system"))
        static = _static_paths(download=False)
        if static:
            candidates.append((static[0], static[1], "static"))
        for ff, fp, source in candidates:
            filters = list_filters(ff)
            if not missing_filters(filters):
                _tools = Tools(ff, fp, source, filters, version_of(ff), xfade_transitions(ff))
                return _tools
        if download_static:
            static = _static_paths(download=True)
            if static:
                filters = list_filters(static[0])
                if not missing_filters(filters):
                    _tools = Tools(static[0], static[1], "static", filters, version_of(static[0]), xfade_transitions(static[0]))
                    return _tools
        return None


def tools() -> Tools:
    found = find_tools()
    if found is None:
        raise ClipMakerError("tools_missing", "No ffmpeg with the required filters was found.")
    return found


def has_filter(name: str) -> bool:
    return name in tools().filters


# --- running ------------------------------------------------------------------------

def run_ffmpeg(
    args: list[str],
    *,
    cwd: Optional[Path] = None,
    cancel: proc.CancelToken = proc.NEVER,
    duration: Optional[float] = None,
    on_progress: Optional[Callable[[float], None]] = None,
    threads: Optional[int] = None,
    timeout: Optional[float] = None,
) -> proc.ProcResult:
    """Run ffmpeg with `args` (everything after the program name). Raises on failure."""
    t = tools()
    thread_args = ["-threads", str(threads if threads else config.cpu_threads())]
    cmd = [t.ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
           "-progress", "pipe:1", "-nostats", *args]
    # -threads must come before the output file to apply to encoding; place it just before the last arg
    cmd = cmd[:-1] + thread_args + cmd[-1:]

    def on_line(line: str) -> None:
        if on_progress and duration and line.startswith("out_time_us="):
            try:
                us = int(line.split("=", 1)[1])
            except ValueError:
                return
            on_progress(max(0.0, min(1.0, us / 1e6 / duration)))

    result = proc.run(cmd, cwd=cwd, cancel=cancel, on_stdout_line=on_line, timeout=timeout)
    if result.returncode != 0:
        raise FFmpegError(result.stderr or f"ffmpeg exited with code {result.returncode}", cmd)
    if on_progress:
        on_progress(1.0)
    return result


class FFmpegError(RuntimeError):
    def __init__(self, stderr: str, cmd: list[str]):
        super().__init__(stderr.strip()[-3000:])
        self.cmd = cmd


def probe_json(path: Path, timeout: float = 60) -> dict:
    t = tools()
    cmd = [t.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    result = proc.run(cmd, timeout=timeout)
    if result.returncode != 0:
        raise FFmpegError(result.stderr, cmd)
    return json.loads(result.stdout or "{}")


def probe_frames(path: Path, args: list[str], timeout: float = 300) -> str:
    """Run ffprobe with extra arguments and return its text output."""
    t = tools()
    cmd = [t.ffprobe, "-v", "error", *args, str(path)]
    result = proc.run(cmd, timeout=timeout, keep_lines=10_000_000)
    if result.returncode != 0:
        raise FFmpegError(result.stderr, cmd)
    return result.stdout


def stream_raw(args: list[str], *, on_chunk: Callable[[bytes], None], cancel: proc.CancelToken = proc.NEVER,
               timeout: float = 6 * 3600, chunk_size: int = 1 << 20) -> None:
    """Run ffmpeg and hand its raw stdout to `on_chunk` piece by piece (for long audio or many frames)."""
    t = tools()
    cmd = [t.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *args]
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
    err: list[bytes] = []

    def pump_err():
        err.append(p.stderr.read())

    te = threading.Thread(target=pump_err, daemon=True)
    te.start()
    started = time.monotonic()
    try:
        while True:
            if cancel.cancelled:
                proc.kill_tree(p)
                cancel.check()
            if time.monotonic() - started > timeout:
                proc.kill_tree(p)
                raise FFmpegError("timed out", cmd)
            data = p.stdout.read(chunk_size)
            if not data:
                break
            on_chunk(data)
        p.wait(timeout=60)
    finally:
        if p.poll() is None:
            proc.kill_tree(p)
        te.join(timeout=5)
    if p.returncode != 0:
        raise FFmpegError(b"".join(err).decode("utf-8", errors="replace"), cmd)


def read_raw(args: list[str], *, cancel: proc.CancelToken = proc.NEVER, timeout: float = 600) -> bytes:
    """Run ffmpeg and return raw bytes from stdout (small outputs only, e.g. tiny frames)."""
    chunks: list[bytes] = []
    stream_raw(args, on_chunk=chunks.append, cancel=cancel, timeout=timeout)
    return b"".join(chunks)


# --- hardware encoders ---------------------------------------------------------------

_HW_ORDER = ["h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"]
_hw_choice: Optional[str] = None
_hw_tested = False


def hardware_encoder() -> Optional[str]:
    """Return a hardware H.264 encoder that passes a short test encode, else None."""
    global _hw_choice, _hw_tested
    if _hw_tested:
        return _hw_choice
    _hw_tested = True
    t = tools()
    try:
        text = _quiet_run([t.ffmpeg, "-hide_banner", "-encoders"])
    except (OSError, subprocess.TimeoutExpired):
        return None
    for enc in _HW_ORDER:
        if f" {enc} " not in text:
            continue
        cmd = [t.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi",
               "-i", "testsrc2=size=1080x1920:rate=30:duration=1", *hw_quality_args(enc),
               "-pix_fmt", "yuv420p", "-f", "null", "-"]
        try:
            res = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if res.returncode == 0:
            _hw_choice = enc
            break
    return _hw_choice


def hw_quality_args(encoder: str) -> list[str]:
    """Roughly equivalent quality to libx264 CRF 20 for each hardware encoder."""
    if encoder == "h264_videotoolbox":
        return ["-c:v", encoder, "-q:v", "62", "-profile:v", "high"]
    if encoder == "h264_nvenc":
        return ["-c:v", encoder, "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0", "-profile:v", "high"]
    if encoder == "h264_qsv":
        return ["-c:v", encoder, "-global_quality", "21", "-profile:v", "high"]
    return ["-c:v", encoder, "-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
