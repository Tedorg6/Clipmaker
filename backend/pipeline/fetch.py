"""Stage 1 and 2: check a link, read its details, and download it with yt-dlp.

yt-dlp always runs as a separate program so that it can be cancelled, and so that
"Update downloader" can install a newer copy without touching the locked environment.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import sys
import sysconfig
import time
from pathlib import Path
from typing import Callable, Optional
import urllib.error
import urllib.request
from urllib.parse import urlparse

from backend import config
from backend.errors import ClipMakerError
from backend.models import Chapter, HeatPoint, VideoInfo
from backend.services import proc
from backend.services.storage import free_bytes, source_file

# --- where yt-dlp and deno live -----------------------------------------------------

def _exe(name: str) -> str:
    return name + (sysconfig.get_config_var("EXE") or (".exe" if os.name == "nt" else ""))


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", v or "")[:4])


def _overlay_version() -> str:
    f = config.YTDLP_OVERLAY_DIR / "yt_dlp" / "version.py"
    try:
        m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", f.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return m.group(1) if m else ""


def _bundled_version() -> str:
    try:
        from yt_dlp.version import __version__

        return __version__
    except Exception:
        return ""


# In the desktop app, "Update downloader" fetches yt-dlp's official standalone program from its GitHub releases
# (the packaged app has no Python installer to update itself with).
STANDALONE_DIR = config.TOOLS_DIR / "yt-dlp-app"
STANDALONE_RELEASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
STANDALONE_MAX_BYTES = 300 * 1024**2


def standalone_path() -> Path:
    return STANDALONE_DIR / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")


def _standalone_version() -> str:
    try:
        return (STANDALONE_DIR / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def standalone_active() -> bool:
    """True in the desktop app when "Update downloader" fetched a copy newer than the one the app came with."""
    if not config.FROZEN or not standalone_path().is_file():
        return False
    return _version_tuple(_standalone_version()) > _version_tuple(_bundled_version())


def standalone_asset() -> Optional[str]:
    """The name of yt-dlp's official download for this computer, if it makes one."""
    machine = platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    if sys.platform == "win32":
        return "yt-dlp_arm64.exe" if arm else "yt-dlp.exe"
    if sys.platform == "darwin":
        return "yt-dlp_macos"
    if sys.platform.startswith("linux"):
        return "yt-dlp_linux_aarch64" if arm else ("yt-dlp_linux" if machine in ("x86_64", "amd64") else None)
    return None


def overlay_active() -> bool:
    """True when "Update downloader" installed a copy newer than the one ClipMaker came with."""
    if config.FROZEN:
        return standalone_active()
    if not (config.YTDLP_OVERLAY_DIR / "yt_dlp" / "__init__.py").exists():
        return False
    return _version_tuple(_overlay_version()) > _version_tuple(_bundled_version())


def deno_path() -> Optional[str]:
    candidates = []
    if config.FROZEN:
        candidates.append(config.BUNDLED_BIN / _exe("deno"))
    elif overlay_active():
        candidates.append(config.YTDLP_OVERLAY_DIR / "bin" / _exe("deno"))
    candidates.append(Path(sysconfig.get_path("scripts")) / _exe("deno"))
    candidates.append(Path(sys.executable).parent / _exe("deno"))
    for c in candidates:
        if c.is_file():
            return str(c)
    found = shutil.which("deno")
    return found


def ytdlp_env() -> dict:
    env = dict(os.environ)
    paths = []
    if config.FROZEN:
        paths.append(str(config.BUNDLED_BIN))
    elif overlay_active():
        env["PYTHONPATH"] = str(config.YTDLP_OVERLAY_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        paths.append(str(config.YTDLP_OVERLAY_DIR / "bin"))
    paths.append(str(Path(sys.executable).parent))
    try:
        from backend.services import ffmpeg

        found = ffmpeg.find_tools()
        if found:
            paths.append(str(Path(found.ffmpeg).parent))
    except Exception:
        pass
    env["PATH"] = os.pathsep.join(paths + [env.get("PATH", "")])
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _ytdlp_program() -> list[str]:
    return [str(standalone_path())] if standalone_active() else config.self_command("yt-dlp")


def ytdlp_base() -> list[str]:
    cmd = [*_ytdlp_program(), "--ignore-config", "--no-warnings", "--no-playlist"]
    deno = deno_path()
    if deno:
        cmd += ["--js-runtimes", f"deno:{deno}"]
    return cmd


def ytdlp_version() -> Optional[str]:
    try:
        res = proc.run([*_ytdlp_program(), "--version"], env=ytdlp_env(), timeout=60)
    except (OSError, TimeoutError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def deno_version() -> Optional[str]:
    deno = deno_path()
    if not deno:
        return None
    try:
        res = proc.run([deno, "--version"], timeout=30)
    except (OSError, TimeoutError):
        return None
    if res.returncode != 0:
        return None
    first = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
    return first.replace("deno ", "").split(" ")[0]


def uv_executable() -> Optional[str]:
    for candidate in (os.environ.get("UV"), shutil.which("uv")):
        if candidate and Path(candidate).exists():
            return candidate
    home = Path.home()
    for c in (home / ".local" / "bin" / _exe("uv"), home / ".cargo" / "bin" / _exe("uv")):
        if c.exists():
            return str(c)
    return None


def update_downloader() -> tuple[bool, str]:
    """Install the newest yt-dlp into data/tools. Returns (ok, message)."""
    if config.FROZEN:
        return _update_standalone()
    uv = uv_executable()
    if not uv:
        return False, "The installer (uv) wasn't found. Restart ClipMaker with its start file and try again."
    target = config.YTDLP_OVERLAY_DIR
    staging = target.with_name("yt-dlp.new")
    shutil.rmtree(staging, ignore_errors=True)
    cmd = [uv, "pip", "install", "--quiet", "--upgrade", "--target", str(staging),
           "--python", sys.executable, "yt-dlp[default,deno]"]
    try:
        res = proc.run(cmd, timeout=600)
    except (OSError, TimeoutError) as exc:
        return False, f"The update didn't finish: {exc}"
    if res.returncode != 0:
        shutil.rmtree(staging, ignore_errors=True)
        return False, "The update didn't finish. Check your internet connection. " + res.stderr[-500:]
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    if not overlay_active():  # nothing newer than the copy ClipMaker came with: don't keep a duplicate
        shutil.rmtree(target, ignore_errors=True)
    version = ytdlp_version() or "unknown"
    return True, f"The downloader is up to date (version {version})."


def _update_standalone() -> tuple[bool, str]:
    """Fetch yt-dlp's latest official program, check it against the release's published checksums, and keep it
    if it's newer than the copy that came with the app."""
    import httpx

    asset = standalone_asset()
    if not asset:
        return False, "yt-dlp doesn't make a ready-made download for this kind of computer."
    staging = STANDALONE_DIR.with_name("yt-dlp-app.new")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    target = staging / standalone_path().name
    try:
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0)) as client:
            sums = client.get(STANDALONE_RELEASE + "SHA2-256SUMS")
            sums.raise_for_status()
            expected = next((line.split()[0].lower() for line in sums.text.splitlines()
                             if len(line.split()) == 2 and line.split()[1] == asset), None)
            if not expected or not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise ValueError("the release doesn't list a checksum for this computer's download")
            digest, size = hashlib.sha256(), 0
            with client.stream("GET", STANDALONE_RELEASE + asset) as resp, open(target, "wb") as out:
                resp.raise_for_status()
                for chunk in resp.iter_bytes(1 << 20):
                    size += len(chunk)
                    if size > STANDALONE_MAX_BYTES:
                        raise ValueError("the download was far bigger than expected")
                    digest.update(chunk)
                    out.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("the download didn't match yt-dlp's published checksum")
        target.chmod(0o755)
        res = proc.run([str(target), "--version"], timeout=120)
        version = res.stdout.strip() if res.returncode == 0 else ""
        if not re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,2}(\.\d+)?", version):
            raise ValueError("the new downloader didn't start")
    except (OSError, TimeoutError, ValueError, httpx.HTTPError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        reason = str(exc) if isinstance(exc, ValueError) else "check your internet connection"
        return False, f"The update didn't finish: {reason}."
    if _version_tuple(version) <= _version_tuple(_bundled_version()):
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(STANDALONE_DIR, ignore_errors=True)
        return True, f"The downloader is up to date (version {_bundled_version()})."
    (staging / "version.txt").write_text(version, encoding="utf-8")
    shutil.rmtree(STANDALONE_DIR, ignore_errors=True)
    staging.rename(STANDALONE_DIR)
    return True, f"The downloader is up to date (version {version})."


# --- checking links --------------------------------------------------------------------

_PLAYLIST_ONLY = re.compile(r"[?&]list=|/playlist\b|/sets/|/album/", re.I)


def _is_private_host(host: str) -> bool:
    host = host.strip("[]").lower()
    if host in ("127.0.0.1", "localhost") and os.environ.get("CLIPMAKER_TEST_LOCAL_LINKS") == "1":
        return False  # only the browser tests set this, to serve test videos from this computer
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost", ".lan", ".home.arpa")):
        return True
    try:
        addrs = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except (socket.gaierror, UnicodeError, OSError):
            return False  # unknown names are left to yt-dlp, which will report them
        addrs = {ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos}
    return any(a.is_private or a.is_loopback or a.is_link_local or a.is_reserved
               or a.is_multicast or a.is_unspecified for a in addrs)


def check_url(url: str, resolve: bool = True) -> str:
    """Return a cleaned link or raise ClipMakerError with a friendly reason."""
    url = (url or "").strip()
    if not url:
        raise ClipMakerError("not_a_link", "empty")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        if re.match(r"^(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)+(/|$)", url, re.I):
            url = "https://" + url
        else:
            raise ClipMakerError("not_a_link", url[:200])
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ClipMakerError("not_a_link", url[:200])
    if parsed.username or parsed.password:
        raise ClipMakerError("unsafe_link", "links with a user name or password are not accepted")
    if resolve and _is_private_host(parsed.hostname):
        raise ClipMakerError("unsafe_link", parsed.hostname)
    # A pure playlist link (no single video in it) is rejected; watch?v=..&list=.. is fine.
    if _PLAYLIST_ONLY.search(url) and not re.search(r"[?&]v=|youtu\.be/", url):
        raise ClipMakerError("playlist", url[:200])
    return url


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or _is_private_host(parsed.hostname):
            raise urllib.error.URLError("redirect to a disallowed address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def safe_get(url: str, max_bytes: int = 5_000_000, timeout: float = 15) -> bytes:
    """Fetch a small public file (a thumbnail). Refuses addresses on this computer or the local network."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or _is_private_host(parsed.hostname):
        raise ValueError("not a public web address")
    opener = urllib.request.build_opener(_SafeRedirects)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read(max_bytes)


# --- turning yt-dlp errors into friendly ones -------------------------------------------

_PATTERNS: list[tuple[str, str]] = [
    (r"drm|protected by digital rights|widevine", "drm"),
    (r"is live|live event will begin|premieres in|this live stream|is_live|currently live", "live"),
    (r"not available in your country|geo.?restrict|blocked it in your country|not made this video available in your", "region_blocked"),
    (r"sign in to confirm you.?re not a bot|confirm you are not a robot|captcha|too many requests|http error 429|rate.?limit", "bot_check"),
    (r"private video|members.?only|join this channel|video unavailable|has been removed|account .* terminated|"
     r"sign in to confirm your age|age.?restricted|requires? (authentication|login|payment)|this video is not available|"
     r"http error 401|http error 404|no longer available|does not exist", "private"),
    (r"unsupported url|no video formats found|unable to extract|is not a valid url", "unsupported_site"),
    (r"name or service not known|getaddrinfo failed|temporary failure in name resolution|network is unreachable|"
     r"no route to host|nodename nor servname|connection refused|failed to establish a new connection", "offline"),
    (r"nsig extraction failed|signature extraction failed|please report this issue|unable to extract .*player|"
     r"requested format is not available|jsc|challenge solving failed|http error 403", "outdated_downloader"),
]


def classify_error(stderr: str) -> str:
    text = stderr.lower()
    # "Unable to extract" after a known extractor usually means the site changed.
    for pattern, code in _PATTERNS:
        if re.search(pattern, text):
            if code == "unsupported_site" and "[generic]" not in text and "unsupported url" not in text:
                return "outdated_downloader"
            return code
    return "download_failed"


# --- reading details ------------------------------------------------------------------

def _parse_info(url: str, data: dict) -> VideoInfo:
    chapters = [
        Chapter(start=float(c.get("start_time") or 0), end=float(c.get("end_time") or 0), title=str(c.get("title") or ""))
        for c in (data.get("chapters") or []) if isinstance(c, dict)
    ]
    heat = [
        HeatPoint(start=float(h.get("start_time") or 0), end=float(h.get("end_time") or 0), value=float(h.get("value") or 0))
        for h in (data.get("heatmap") or []) if isinstance(h, dict)
    ]
    thumb = data.get("thumbnail") or ""
    if not thumb and data.get("thumbnails"):
        thumbs = [t for t in data["thumbnails"] if isinstance(t, dict) and t.get("url")]
        if thumbs:
            thumb = thumbs[-1]["url"]
    return VideoInfo(
        url=url,
        webpage_url=str(data.get("webpage_url") or url),
        title=str(data.get("title") or "Untitled video")[:300],
        channel=str(data.get("channel") or data.get("uploader") or data.get("creator") or "")[:200],
        duration=float(data.get("duration") or 0),
        thumbnail=str(thumb),
        extractor=str(data.get("extractor_key") or data.get("extractor") or ""),
        chapters=chapters,
        heatmap=heat,
        is_live=bool(data.get("is_live")) or data.get("live_status") in ("is_live", "is_upcoming", "post_live"),
    )


def inspect(url: str, cancel: proc.CancelToken = proc.NEVER, timeout: float = 90) -> VideoInfo:
    """Read a video's details without downloading it."""
    url = check_url(url)
    cmd = ytdlp_base() + ["--dump-single-json", "--skip-download", "--no-progress", "--", url]
    res = proc.run(cmd, env=ytdlp_env(), cancel=cancel, timeout=timeout, keep_lines=100000)
    if res.returncode != 0:
        raise ClipMakerError(classify_error(res.stderr), res.stderr)
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise ClipMakerError("unsupported_site", f"yt-dlp returned no details: {exc}")
    if data.get("_type") == "playlist" and data.get("entries") is not None:
        raise ClipMakerError("playlist", url)
    info = _parse_info(url, data)
    if info.is_live:
        raise ClipMakerError("live", url)
    return info


# --- downloading ------------------------------------------------------------------------

_PROGRESS = re.compile(r"^CMPROG (\S+) (\S+) (\S+) (\S+) (\S+)")


def format_selector(max_height: int) -> str:
    h = max_height
    return (
        f"bv*[height<={h}][vcodec^=avc1]+ba[acodec^=mp4a]/"
        f"bv*[height<={h}][vcodec^=avc1]+ba/"
        f"bv*[height<={h}]+ba/"
        f"b[height<={h}]/bv*+ba/b"
    )


def download(
    url: str,
    dest_dir: Path,
    *,
    expected_seconds: float = 0,
    max_height: int = 1080,
    cancel: proc.CancelToken = proc.NEVER,
    on_progress: Optional[Callable[[float, str], None]] = None,
    attempts: int = 3,
) -> Path:
    """Download the best version up to `max_height` into dest_dir. Returns the file path."""
    url = check_url(url)
    dest_dir.mkdir(parents=True, exist_ok=True)
    # About 0.75 MB per second of 1080p video (2.5 MB for 4K), twice over while the two streams are
    # joined, plus room for the preview copy and the clips.
    need = int(max(expected_seconds, 60) * (0.75e6 if max_height <= 1080 else 2.5e6) * 2.1) + 500_000_000
    have = free_bytes(dest_dir)
    if have < need:
        from backend.errors import disk_full

        raise ClipMakerError.from_friendly(disk_full(need, have))

    template = str(dest_dir / "source.%(ext)s")
    cmd = ytdlp_base() + [
        "-f", format_selector(max_height),
        "-S", "res,fps,+hdr,vcodec:avc1,acodec:aac",
        "--merge-output-format", "mp4/mkv",
        "--newline", "--progress",
        "--progress-template",
        "download:CMPROG %(progress.downloaded_bytes)s %(progress.total_bytes)s "
        "%(progress.total_bytes_estimate)s %(progress.speed)s %(progress.eta)s",
        "--continue", "--no-mtime", "--retries", "3", "--fragment-retries", "5",
        "-o", template, "--", url,
    ]
    last_err = ""
    for attempt in range(attempts):
        state = {"stream": 0, "last_done": 0.0}

        def on_line(line: str) -> None:
            m = _PROGRESS.match(line)
            if not m or not on_progress:
                return
            done, total, estimate, speed, eta = m.groups()
            try:
                done_b = float(done)
                total_b = float(total) if total not in ("NA", "None") else float(estimate) if estimate not in ("NA", "None") else 0
            except ValueError:
                return
            frac = done_b / total_b if total_b > 0 else 0.0
            # video and audio arrive one after the other; count the first as 90%
            if frac < state["last_done"] - 0.5:
                state["stream"] += 1
            state["last_done"] = frac
            overall = 0.9 * frac if state["stream"] == 0 else 0.9 + 0.1 * frac
            msg = _progress_message(speed, eta)
            on_progress(min(overall, 0.99), msg)

        res = proc.run(cmd, env=ytdlp_env(), cancel=cancel, on_stdout_line=on_line, keep_lines=400)
        if res.returncode == 0:
            break
        last_err = res.stderr
        code = classify_error(last_err)
        if code not in ("download_failed", "offline") or attempt == attempts - 1:
            raise ClipMakerError(code, last_err)
        for _ in range(int(4 * 2 ** attempt * 10)):  # wait 4s, 8s, ...
            cancel.check()
            time.sleep(0.1)
    found = source_file(dest_dir.parent)
    if found is None:
        raise ClipMakerError("download_failed", last_err or "no file was written")
    if on_progress:
        on_progress(1.0, "")
    return found


def _progress_message(speed: str, eta: str) -> str:
    parts = []
    try:
        sp = float(speed)
        parts.append(f"{sp / 1e6:.1f} MB/s" if sp >= 1e6 else f"{sp / 1e3:.0f} KB/s")
    except ValueError:
        pass
    try:
        e = int(float(eta))
        parts.append(f"{e // 60} min {e % 60} s left" if e >= 60 else f"{e} s left")
    except ValueError:
        pass
    return " · ".join(parts)
