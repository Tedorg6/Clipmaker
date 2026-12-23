"""Write frontend/openapi.json from the FastAPI app, so the TypeScript types match the backend.

Run:  uv run python scripts/gen_openapi.py && (cd frontend && npm run types)
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CLIPMAKER_DATA", tempfile.mkdtemp(prefix="clipmaker-schema-"))

from backend.main import create_app  # noqa: E402


def schema() -> dict:
    return create_app().openapi()


if __name__ == "__main__":
    out = ROOT / "frontend" / "openapi.json"
    out.write_text(json.dumps(schema(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
