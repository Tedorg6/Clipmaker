# PyInstaller recipe for the back end inside the desktop app.
# Don't run this directly: run `python desktop/scripts/build_backend.py`, which first gathers ffmpeg, ffprobe
# and Deno for this system into desktop/build/tools.
#
# The result is a folder (desktop/build/dist/clipmaker-backend), not a single file: a single file would unpack
# several hundred MB into a temporary folder every time ClipMaker starts.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent  # the project folder
TOOLS = Path(os.environ["CLIPMAKER_TOOLS_DIR"])

datas = [
    (str(ROOT / "backend" / "assets"), "backend/assets"),
    (str(ROOT / "backend" / "timeline" / "parity.json"), "backend/timeline"),
    (str(ROOT / "frontend" / "dist"), "frontend/dist"),
]
datas += collect_data_files("faster_whisper")  # the voice-activity model
datas += collect_data_files("yt_dlp_ejs")  # scripts yt-dlp runs with Deno for YouTube
datas += collect_data_files("certifi")
# The Plan's time zones (backend/services/plan/clock.py): Windows has no zone database of its own, so zoneinfo
# reads the tzdata package's files, which it finds by importing tzdata.zoneinfo.<area> packages.
datas += collect_data_files("tzdata")


def runtime_distributions() -> list[str]:
    """Every library ClipMaker depends on (pyproject.toml's dependencies and theirs), not the build tools.
    Their metadata goes in too: some read it at run time, and Settings > About lists them from it."""
    import importlib.metadata as md
    import tomllib

    from packaging.requirements import Requirement

    todo = [(Requirement(r), "") for r in tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]]
    names, done = {}, set()
    while todo:
        req, extra = todo.pop()
        if req.marker and not req.marker.evaluate({"extra": extra}):
            continue  # for another system, or for an extra nobody asked for
        key = req.name.lower().replace("_", "-")
        wanted = {""} | set(req.extras)
        if {(key, e) for e in wanted} <= done:
            continue
        try:
            dist = md.distribution(req.name)
        except md.PackageNotFoundError:
            continue
        names[key] = dist.metadata["Name"]
        for e in wanted - {x for k, x in done if k == key}:
            done.add((key, e))
            todo += [(Requirement(r), e) for r in dist.requires or []]
    return sorted(names.values())


for dist in runtime_distributions():
    datas += copy_metadata(dist)

binaries = [(str(p), "bin") for p in sorted(TOOLS.iterdir()) if p.is_file()]
# Telling speakers apart (backend/pipeline/speakers.py): sherpa-onnx loads its own libraries from its lib folder.
binaries += collect_dynamic_libs("sherpa_onnx")

hiddenimports = collect_submodules("backend") + collect_submodules("uvicorn") + collect_submodules("keyring.backends")
# Offline translation imports these only when a model is used (backend/pipeline/argos.py).
hiddenimports += ["sentencepiece", "sacremoses", "subword_nmt.apply_bpe", "segno"]
hiddenimports += collect_submodules("sherpa_onnx")
hiddenimports += collect_submodules("tzdata")

a = Analysis(
    [str(ROOT / "backend" / "launch.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PyInstaller", "setuptools", "pip"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="clipmaker-backend",
    console=True,  # the desktop app starts it without a window (CREATE_NO_WINDOW on Windows)
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="clipmaker-backend")
