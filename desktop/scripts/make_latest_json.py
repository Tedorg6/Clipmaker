"""Writes latest.json, the file the installed desktop apps read once a day to find a new version (made for the
release workflow, .github/workflows/desktop.yml):

    python desktop/scripts/make_latest_json.py FOLDER VERSION OWNER/REPO > latest.json

FOLDER holds the installers and their .sig files (made with the updater key). Each kind of install gets its own
entry, so an app installed from the .deb is offered the .deb, one from the AppImage the AppImage, and so on.
The release notes come from VERSION's section of CHANGELOG.md. Exits with 2 (and writes nothing) if there are no
signatures, that is, if the installers were built without the updater key.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# file name pattern -> the updater's name for that kind of install
KINDS = [
    (r"_amd64\.AppImage$", "linux-x86_64-appimage"),
    (r"_amd64\.deb$", "linux-x86_64-deb"),
    (r"_x64-setup\.exe$", "windows-x86_64-nsis"),
    (r"_aarch64\.app\.tar\.gz$", "darwin-aarch64-app"),
    (r"_x64\.app\.tar\.gz$", "darwin-x86_64-app"),
]


def notes(version: str) -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m or not m.group(1).strip():
        sys.exit(f"CHANGELOG.md has no notes for {version}: add a '## {version}' section first.")
    return m.group(1).strip()


def main() -> int:
    folder, version, repo = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    platforms = {}
    for f in sorted(folder.iterdir()):
        for pattern, kind in KINDS:
            if re.search(pattern, f.name) and version in f.name:
                sig = f.with_name(f.name + ".sig")
                if sig.is_file():
                    platforms[kind] = {
                        "signature": sig.read_text(encoding="utf-8").strip(),
                        "url": f"https://github.com/{repo}/releases/download/v{version}/{f.name}",
                    }
    if not platforms:
        print("No signed installers: this release won't be offered as an update.", file=sys.stderr)
        return 2
    print(json.dumps({
        "version": version,
        "notes": notes(version),
        "pub_date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": platforms,
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
