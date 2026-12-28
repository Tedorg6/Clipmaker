"""Copy the license of every library the built interface contains into backend/assets/licenses/web/.

The libraries are the frontend's dependencies (not the build tools) and theirs, as installed in
frontend/node_modules. Settings > About and licenses lists them from the index.json written here.
Run it after changing the frontend's dependencies:  python scripts/collect_web_licenses.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = ROOT / "frontend" / "node_modules"
OUT = ROOT / "backend" / "assets" / "licenses" / "web"


def package(name: str) -> dict | None:
    p = MODULES / name / "package.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def license_text(name: str) -> str | None:
    for f in sorted((MODULES / name).glob("*")):
        if f.is_file() and re.match(r"(?i)(licen[cs]e|copying)(\.md|\.txt)?$", f.name):
            return f.read_text(encoding="utf-8", errors="replace")
    return None


def main() -> int:
    top = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["dependencies"]
    seen: dict[str, dict] = {}
    todo = list(top)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        pkg = package(name)
        if pkg is None:  # an optional peer that isn't installed, so it isn't in the build either
            continue
        seen[name] = pkg
        todo += list((pkg.get("dependencies") or {}))
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.txt"):
        old.unlink()
    index, missing = [], []
    for name in sorted(seen):
        pkg = seen[name]
        text = license_text(name)
        if text is None:
            missing.append(name)
            continue
        file = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") + ".txt"
        (OUT / file).write_text(text, encoding="utf-8")
        index.append({"name": name, "version": pkg.get("version", ""), "license": pkg.get("license", ""), "file": file,
                      "direct": name in top})
    (OUT / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    print(f"{len(index)} licenses written to {OUT.relative_to(ROOT)}")
    if missing:
        print("No license file found for:", ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
