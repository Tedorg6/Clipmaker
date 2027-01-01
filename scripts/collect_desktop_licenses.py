"""Copy the licenses of what the desktop app adds into backend/assets/licenses/desktop/.

That is the Rust libraries its window and tray are built from (those that end up in the app on Linux, Windows or
macOS, not the build tools), plus the Python, PyInstaller and Deno license files. Settings > About and licenses lists them in
the desktop app. Each distinct license text is stored once. Run it after changing desktop/src-tauri/Cargo.toml:

    python scripts/collect_desktop_licenses.py
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "backend" / "assets" / "licenses" / "desktop"
LICENSES = ROOT / "backend" / "assets" / "licenses"
MANIFEST = ROOT / "desktop" / "src-tauri" / "Cargo.toml"


def runtime_crates(meta: dict) -> list[dict]:
    """Crates reachable from the app through normal (not build or dev) dependencies."""
    packages = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    root = meta["resolve"]["root"]
    seen, todo = set(), [root]
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        for dep in nodes[pid]["deps"]:
            if any(k["kind"] is None for k in dep["dep_kinds"]):
                todo.append(dep["pkg"])
    return sorted((packages[p] for p in seen if p != root), key=lambda p: (p["name"], p["version"]))


def license_files(pkg: dict) -> list[Path]:
    folder = Path(pkg["manifest_path"]).parent
    return [f for f in sorted(folder.iterdir()) if f.is_file() and re.match(r"(?i)(licen[cs]e|copying|notice)", f.name)]


# The systems the desktop app is built for.
TARGETS = ("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu", "x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc",
           "x86_64-apple-darwin", "aarch64-apple-darwin")


def crates() -> list[dict]:
    found = {}
    for target in TARGETS:
        meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--manifest-path", str(MANIFEST),
                                          "--filter-platform", target], check=True, capture_output=True, text=True).stdout)
        for pkg in runtime_crates(meta):
            found[pkg["id"]] = pkg
    return sorted(found.values(), key=lambda p: (p["name"], p["version"]))


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "texts").mkdir(parents=True)
    rows, texts = [], {}
    for pkg in crates():
        parts = []
        for f in license_files(pkg):
            parts.append(f"--- {f.name} ---\n{f.read_text(encoding='utf-8', errors='replace').strip()}\n")
        text_id = None
        if parts:
            body = "\n".join(parts)
            text_id = hashlib.sha256(body.encode()).hexdigest()[:16]
            if text_id not in texts:
                texts[text_id] = body
                (OUT / "texts" / f"{text_id}.txt").write_text(body, encoding="utf-8")
        rows.append({"name": pkg["name"], "version": pkg["version"], "license": pkg.get("license") or "See its license",
                     "text": text_id})
    (OUT / "index.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")

    # The Python that runs the back end in the app, PyInstaller's starter, and Deno.
    site = Path(sysconfig.get_paths()["purelib"])
    copies = {
        "Python-PSF.txt": Path(sysconfig.get_paths()["stdlib"]) / "LICENSE.txt",
        "PyInstaller-GPL-bootloader-exception.txt": next(site.glob("pyinstaller-*.dist-info/licenses/COPYING.txt"), None),
        "Deno-MIT.txt": next(site.glob("deno-*.dist-info/licenses/LICENSE"), None),
    }
    for name, src in copies.items():
        if src is None or not src.is_file():
            print(f"missing: {name} (install the desktop dependency group: uv sync --group desktop)", file=sys.stderr)
            return 1
        shutil.copyfile(src, LICENSES / name)
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"{len(rows)} Rust libraries, {len(texts)} distinct license texts, {size // 1024} KB in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
