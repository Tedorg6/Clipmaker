"""Serve project media (previews, clips, thumbnails) with range requests for smooth seeking."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from backend import db
from backend.api.common import fail, get_project_row
from backend.services import storage

router = APIRouter(prefix="/api/media", tags=["media"])

TYPES = {
    ".mp4": "video/mp4", ".jpg": "image/jpeg", ".png": "image/png", ".json": "application/json",
    ".srt": "application/x-subrip", ".webm": "video/webm",
}
ALLOWED_TOP = {"preview", "clips", "exports", "thumb.jpg"}


@router.get("/{project_id}/{rel_path:path}")
def media(project_id: int, rel_path: str) -> FileResponse:
    with db.db() as conn:
        row = get_project_row(conn, project_id)
    root = storage.project_dir(row)
    parts = Path(rel_path).parts
    if not parts or parts[0] not in ALLOWED_TOP or ".." in parts or ".work" in parts:
        raise fail("unexpected", status=404, message="Not found.")
    path = (root / rel_path).resolve()
    if not storage.is_inside(path, root) or not path.is_file():
        raise fail("unexpected", status=404, message="Not found.")
    media_type = TYPES.get(path.suffix.lower())
    if media_type is None:
        raise fail("unexpected", status=404, message="Not found.")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-cache"})
