"""Build the back end for the desktop app.

    uv run --group desktop python desktop/scripts/build_backend.py

1. Gathers ffmpeg, ffprobe and Deno for this system into desktop/build/tools. ffmpeg comes from the same
   static builds the browser version downloads on first run (static-ffmpeg); Deno comes from the `deno`
   package that yt-dlp's extras install.
2. Runs PyInstaller (desktop/backend.spec) into desktop/build/dist/clipmaker-backend, which the desktop app
   ships as a resource.

--system-ffmpeg copies the ffmpeg already installed on this computer instead of the static build. Only for
trying a build on the machine that made it: a system ffmpeg usually depends on libraries that other computers
don't have.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "desktop" / "build"
TOOLS = BUILD / "tools"
EXE = ".exe" if os.name == "nt" else ""


def gather_tools(system_ffmpeg: bool) -> None:
    shutil.rmtree(TOOLS, ignore_errors=True)
    TOOLS.mkdir(parents=True)
    if system_ffmpeg:
        ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ff or not fp:
            sys.exit("ffmpeg and ffprobe aren't installed on this computer.")
    else:
        from static_ffmpeg import run as static_run

        ff, fp = static_run.get_or_fetch_platform_executables_else_raise()
    deno = Path(sysconfig.get_path("scripts")) / f"deno{EXE}"
    if not deno.is_file():
        sys.exit(f"Deno wasn't found at {deno}. Run `uv sync` first.")
    for src, name in ((ff, f"ffmpeg{EXE}"), (fp, f"ffprobe{EXE}"), (deno, f"deno{EXE}")):
        shutil.copy2(src, TOOLS / name)
        (TOOLS / name).chmod(0o755)
        print(f"  {name}: {Path(src)} ({(TOOLS / name).stat().st_size / 1024**2:.0f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--system-ffmpeg", action="store_true", help="use this computer's ffmpeg (local tries only)")
    args = parser.parse_args()
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        sys.exit("Build the interface first: cd frontend && npm run build")
    print("Gathering ffmpeg, ffprobe and Deno")
    gather_tools(args.system_ffmpeg)
    print("Running PyInstaller")
    env = {**os.environ, "CLIPMAKER_TOOLS_DIR": str(TOOLS)}
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
         "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"), str(ROOT / "desktop" / "backend.spec")],
        cwd=ROOT, env=env, check=True,
    )
    out = BUILD / "dist" / "clipmaker-backend"
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"Built {out} ({size / 1024**2:.0f} MB)")


if __name__ == "__main__":
    main()
