"""The logo watermark (third brief, 5.4): placement shared with the live preview, the switches (off for TikTok by
default), the settings API, and the brand kit's logo drawn on a real export only when asked."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from backend import db
from backend.pipeline import watermark
from backend.services import ffmpeg
from tests.test_exports import _new_project, _run


def _logo_png(w: int = 100, h: int = 50) -> bytes:
    img = np.zeros((h, w, 4), np.uint8)
    img[:, :] = (0, 0, 255, 255)  # solid red, opaque
    ok, data = cv2.imencode(".png", img)
    assert ok
    return data.tobytes()


def test_placement_matches_the_preview():
    # The same cases as frontend/src/watermark.test.ts.
    assert watermark.place("top-right", 0.2, 0.05, 400, 200, 1080, 1920) == (0.85, 0.0563, 216.0)
    assert watermark.place("bottom-left", 0.2, 0.05, 400, 200, 1080, 1920) == (0.15, 0.9438, 216.0)
    assert watermark.place("center", 0.2, 0, 100, 100, 1080, 1920) == (0.5, 0.5, 216.0)
    assert watermark.place("top", 0.1, 0.1, 300, 300, 1920, 1080) == (0.5, 0.2667, 192.0)


def test_off_until_turned_on_and_never_for_tiktok_by_default():
    w = watermark.Watermark()
    assert not w.enabled and not watermark.wanted(w, None)
    w.enabled = True
    assert watermark.wanted(w, None) and watermark.wanted(w, "youtube") and watermark.wanted(w, "instagram")
    assert not watermark.wanted(w, "tiktok")
    w.platforms.tiktok = True  # the person's choice
    assert watermark.wanted(w, "tiktok")
    assert watermark.load({"size": 9}) == watermark.Watermark()  # a broken setting falls back to the defaults


def test_settings_api(client):
    got = client.get("/api/watermark").json()
    assert got["settings"]["enabled"] is False and got["settings"]["platforms"]["tiktok"] is False
    assert "TikTok" in got["tiktok_rule"] and got["tiktok_source"].startswith("https://developers.tiktok.com/")
    new = {**got["settings"], "enabled": True, "position": "bottom-left", "size": 0.3, "opacity": 0.5, "margin": 0.1}
    saved = client.put("/api/watermark", json=new).json()["settings"]
    assert (saved["enabled"], saved["position"], saved["size"], saved["opacity"], saved["margin"]) == (True, "bottom-left", 0.3, 0.5, 0.1)
    assert client.get("/api/watermark").json()["settings"] == saved
    assert client.put("/api/watermark", json={**new, "size": 0.9}).status_code == 422
    assert client.put("/api/watermark", json={**new, "position": "somewhere"}).status_code == 422


def _frame(path: Path, t: float = 1.0) -> np.ndarray:
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, frame = cap.read()
    cap.release()
    assert ok
    return frame


def _red(patch: np.ndarray) -> bool:
    b, g, r = (float(patch[..., i].mean()) for i in range(3))
    return r > 180 and g < 80 and b < 80


def _dark_video(path: Path) -> Path:
    """Six seconds of plain dark blue with a quiet tone: no red in it, so the logo is easy to find."""
    t = ffmpeg.tools()
    subprocess.run([t.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=0x203040:size=640x360:rate=30:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=6", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True, stdin=subprocess.DEVNULL)
    return path


@pytest.fixture()
def dark_project():
    return _new_project(_dark_video)


def test_the_logo_goes_on_exports_only_when_asked(client, dark_project):
    _, _, cids = dark_project
    cid = cids[0]
    # Without a logo in the brand kit, asking for one changes nothing.
    client.put("/api/watermark", json={"enabled": True, "position": "top-left", "size": 0.25, "opacity": 1.0, "margin": 0.05})
    e = client.post(f"/api/clips/{cid}/export", json={"preset": "vertical", "quality": "draft", "watermark": True}).json()
    with db.db() as conn:
        assert "watermark" not in db.loads(conn.execute("SELECT params FROM exports WHERE id=?", (e["id"],)).fetchone()[0], {})

    assert client.post("/api/brand-kit/logo?filename=logo.png", content=_logo_png()).status_code == 200
    try:
        # On (the settings say so for downloads): the logo sits top left, inside the margin.
        on = _run(client.post(f"/api/clips/{cid}/export", json={"preset": "vertical", "quality": "draft"}).json()["id"])
        assert on["status"] == "done", on["error"]
        frame = _frame(Path(on["path"]))
        h, w = frame.shape[:2]  # 720 x 1280 for a draft
        x, y, width = watermark.place("top-left", 0.25, 0.05, 100, 50, w, h)
        cx, cy, half_w, half_h = int(x * w), int(y * h), int(width / 2 * 0.6), int(width / 4 * 0.6)
        assert _red(frame[cy - half_h: cy + half_h, cx - half_w: cx + half_w])
        assert not _red(frame[:int(0.04 * w), :int(0.04 * w)])  # the safe margin stays clear
        assert not _red(frame[cy - half_h: cy + half_h, w - cx - half_w: w - cx + half_w])  # not on the right

        # Turned off in the export panel: no logo, and the saved edit never had one.
        off = _run(client.post(f"/api/clips/{cid}/export", json={"preset": "vertical", "quality": "draft", "watermark": False}).json()["id"])
        assert not _red(_frame(Path(off["path"]))[cy - half_h: cy + half_h, cx - half_w: cx + half_w])
        doc = client.get(f"/api/clips/{cid}/timeline").json()["document"]
        assert all(t["id"] != watermark.TRACK_ID for t in doc["tracks"])

        # Half see-through: the logo is there but mixed with the picture.
        client.put("/api/watermark", json={"enabled": True, "position": "top-left", "size": 0.25, "opacity": 0.5, "margin": 0.05})
        half = _run(client.post(f"/api/clips/{cid}/export", json={"preset": "vertical", "quality": "draft"}).json()["id"])
        patch = _frame(Path(half["path"]))[cy - half_h: cy + half_h, cx - half_w: cx + half_w]
        r = float(patch[..., 2].mean())
        assert 100 < r < 200 and not _red(patch)
    finally:
        client.delete("/api/brand-kit/logo")
        client.put("/api/watermark", json={})
