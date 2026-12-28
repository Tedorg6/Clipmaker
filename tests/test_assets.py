"""Imported pictures and fonts: checked by their contents, cleaned, stored in the project, used by the export;
the bundled fonts' measurements, emoji pictures, caption emoji suggestions and saved caption looks."""

import json
import struct
import zlib

import cv2
import numpy as np
import pytest

from backend import config, db
from backend.services import assets, fonts, storage
from tests.test_timeline_api import clip_id  # noqa: F401  (fixture)


def png_with_text(w=64, h=32, alpha=True) -> bytes:
    img = np.zeros((h, w, 4 if alpha else 3), np.uint8)
    img[:, : w // 2] = (0, 0, 255, 255) if alpha else (0, 0, 255)
    ok, data = cv2.imencode(".png", img)
    data = data.tobytes()
    # A text chunk with something private in it, before the image data.
    payload = b"Comment\x00taken at 12 Secret Street"
    chunk = struct.pack(">I", len(payload)) + b"tEXt" + payload + struct.pack(">I", zlib.crc32(b"tEXt" + payload))
    at = data.index(b"IDAT") - 4
    return data[:at] + chunk + data[at:]


def test_pictures_are_checked_and_cleaned():
    body, w, h, alpha = assets.clean_image(png_with_text())
    assert (w, h, alpha) == (64, 32, True) and b"Secret Street" not in body and body.startswith(b"\x89PNG")
    _, _, _, alpha = assets.clean_image(png_with_text(alpha=False))
    assert alpha is False
    ok, jpg = cv2.imencode(".jpg", np.full((40, 50, 3), 128, np.uint8))
    assert assets.clean_image(jpg.tobytes())[1:3] == (50, 40)
    ok, webp = cv2.imencode(".webp", np.full((30, 20, 4), 200, np.uint8))
    assert assets.clean_image(webp.tobytes())[1:3] == (20, 30)


@pytest.mark.parametrize("data, reason", [
    (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "isn't a PNG, JPEG or WebP"),
    (b"GIF89a" + b"\x00" * 40, "isn't a PNG, JPEG or WebP"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, "damaged"),
    # A tiny file claiming to be 60000 x 60000: refused from its header, never decoded.
    (b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + struct.pack(">II", 60000, 60000) + b"\x08\x06\x00\x00\x00", "too large"),
    (b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 20, "damaged"),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 6, "damaged"),
])
def test_bad_pictures_are_refused_with_a_reason(data, reason):
    with pytest.raises(assets.AssetError, match=reason):
        assets.clean_image(data)


def test_fonts_are_parsed_before_use():
    good = (config.FONTS_DIR / "Anton-Regular.ttf").read_bytes()
    assert assets.check_font(good).family == "Anton"
    for bad, reason in ((b"hello world, not a font", "isn't a font"), (good[:2000], "damaged|isn't a font"),
                        (b"wOFF" + good[4:], "web fonts"), (b"ttcf" + good[4:], "collections")):
        with pytest.raises(assets.AssetError, match=reason):
            assets.check_font(bad)
    # Every offset is checked: random damage anywhere gives a reason, never a crash.
    rng = np.random.default_rng(7)
    for _ in range(200):
        b = bytearray(good[:60000])
        for i in rng.integers(0, len(b), 30):
            b[i] = int(rng.integers(0, 256))
        try:
            assets.check_font(bytes(b))
        except assets.AssetError:
            pass


def _project_of(clip):
    with db.db() as conn:
        return dict(conn.execute("SELECT project_id FROM clips WHERE id=?", (clip,)).fetchone())["project_id"]


def test_import_list_serve_and_delete(client, clip_id):  # noqa: F811
    pid = _project_of(clip_id)
    r = client.post(f"/api/assets?project_id={pid}&kind=image&filename=my%20logo.png", content=png_with_text())
    assert r.status_code == 200, r.text
    img = r.json()
    assert (img["kind"], img["name"], img["width"], img["height"], img["transparent"]) == ("image", "my logo", 64, 32, True)
    again = client.post(f"/api/assets?project_id={pid}&kind=image&filename=copy.png", content=png_with_text()).json()
    assert again["id"] == img["id"]  # the same picture twice is kept once
    stored = client.get(img["url"])
    assert stored.headers["content-type"] == "image/png" and b"Secret Street" not in stored.content
    with db.db() as conn:
        path = assets.get(conn, img["id"]).path
        root = storage.project_dir(dict(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()))
    assert path.parent == root / "assets"

    font = client.post(f"/api/assets?project_id={pid}&kind=font&filename=Marker.ttf",
                       content=(config.FONTS_DIR / "PermanentMarker-Regular.ttf").read_bytes()).json()
    assert font["family"] == "Permanent Marker" and "license" in font["license_note"]
    m = client.get(f"/api/assets/{font['id']}/metrics").json()
    assert m["complete"] and m["advances"][str(ord("A"))] > 0 and m["url"] == font["url"]
    assert [a["id"] for a in client.get(f"/api/assets?project_id={pid}").json()] == [font["id"], img["id"]]
    assert [a["id"] for a in client.get(f"/api/assets?project_id={pid}&kind=image").json()] == [img["id"]]

    bad = client.post(f"/api/assets?project_id={pid}&kind=image&filename=x.png", content=b"<html>not a picture</html>")
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "bad_asset"
    assert "isn't a PNG" in bad.json()["detail"]["message"]
    big = client.post(f"/api/assets?project_id={pid}&kind=image&filename=x.png", content=b"\x00" * (assets.MAX_IMAGE_BYTES + 1))
    assert big.status_code == 413 and big.json()["detail"]["code"] == "too_big"

    # Used by a clip's saved edit: not removed unless asked again with force.
    t = client.get(f"/api/clips/{clip_id}/timeline").json()
    doc = t["document"]
    doc["assets"]["logo"] = {"kind": "image", "source": "library", "libraryId": img["id"]}
    doc["tracks"].append({"id": "t-layers", "kind": "overlay", "items": [
        {"id": "i1", "type": "image", "assetId": "logo", "start": 0, "duration": 2}]})
    assert client.put(f"/api/clips/{clip_id}/timeline", json={"version": t["version"], "document": doc}).status_code == 200
    kept = client.delete(f"/api/assets/{img['id']}").json()
    assert kept["used_by"] == [clip_id] and path.exists()
    assert client.delete(f"/api/assets/{img['id']}?force=true").json() is None
    assert not path.exists() and client.get(img["url"]).status_code == 404


def test_assets_resolve_for_the_export(client, clip_id):  # noqa: F811
    from backend.timeline import upgrade

    pid = _project_of(clip_id)
    img = client.post(f"/api/assets?project_id={pid}&kind=image&filename=a.png", content=png_with_text()).json()
    font = client.post(f"/api/assets?project_id={pid}&kind=font&filename=b.ttf",
                       content=(config.FONTS_DIR / "DMSerifDisplay-Regular.ttf").read_bytes()).json()
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    doc["assets"].update({"pic": {"kind": "image", "source": "library", "libraryId": img["id"]},
                          "serif": {"kind": "font", "source": "library", "libraryId": font["id"]},
                          "gone": {"kind": "image", "source": "library", "libraryId": 9999}})
    with db.db() as conn:
        found = assets.resolve(conn, upgrade.load(doc), pid)
    assert set(found.files) == {"pic"} and found.sizes["pic"] == (64, 32)
    f = found.fonts["serif"]
    assert f.family == "DM Serif Display" and f.path.is_file() and fonts.metrics(f).family == "DM Serif Display"
    # Another project can't reach them.
    with db.db() as conn:
        assert assets.get(conn, img["id"], project_id=pid + 1000) is None


def test_bundled_font_metrics_and_emoji_files(client):
    m = client.get("/api/fonts/Anton-Regular.ttf/metrics").json()
    assert m["family"] == "Anton" and m["complete"] and m["url"] == "/fonts/Anton-Regular.ttf"
    jp = client.get("/api/fonts/NotoSansJP-Bold.ttf/metrics").json()
    assert not jp["complete"] and str(ord("あ")) not in jp["advances"]
    some = client.get("/api/fonts/NotoSansJP-Bold.ttf/metrics", params={"chars": "あい"}).json()
    assert set(some["advances"]) == {str(ord("あ")), str(ord("い"))}
    assert client.get("/api/fonts/..%2Fclipmaker.db/metrics").status_code == 404
    assert client.get("/api/fonts/secret.ttf/metrics").status_code == 404
    r = client.get("/api/emoji/1f525.webp")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert client.get("/api/emoji/..%2Findex.json.webp").status_code == 404


def test_callouts_are_stickers_of_our_own(client):
    """Follow, Like and Comment: pictures drawn for ClipMaker, placed and exported like emoji."""
    import cv2

    from backend.services import emoji

    for c in emoji.CALLOUTS:
        assert emoji.known(c["char"]) and 0xE000 <= ord(c["char"]) <= 0xF8FF  # a private use character
        path = emoji.file_for(c["char"])
        assert path == emoji.CALLOUTS_DIR / f"{c['cp']}.webp" and path.exists()
        picture = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        assert picture.shape == (512, 512, 4)
        assert picture[0, 0, 3] == 0 and picture[:, :, 3].max() == 255  # see-through around the button
        r = client.get(f"/api/emoji/{c['cp']}.webp")
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert emoji.file_for_cp("callout-nope") is None
    assert client.get("/api/emoji/callout-..%2F..%2Femoji%2Findex.json.webp").status_code == 404


def test_registry_lists_everything_and_hides_unmeasured(client, monkeypatch):
    from backend.timeline import registry

    entries = client.get("/api/registry").json()
    kinds = {e["kind"] for e in entries}
    assert {"transition", "animation", "caption", "font", "sticker"} <= kinds
    stickers = [e for e in entries if e["kind"] == "sticker"]
    assert len(stickers) == 503 and stickers[0]["meta"]["char"]  # 500 emoji, then the 3 callouts
    assert [e["name"] for e in stickers if e["meta"]["group"] == "Callouts"] == ["Follow", "Like", "Comment"]
    fonts_ = {e["id"]: e for e in entries if e["kind"] == "font"}
    assert fonts_["anton"]["meta"]["file"] == "Anton-Regular.ttf"
    monkeypatch.setattr(registry, "_results", lambda: {
        "animation:pop": (0.95, 1.0), "animation:wiggle": (0.5, 1.0), "animation:fade": (0.95, registry.COLOUR_LIMIT + 1)})
    by_id = {(e.kind, e.id): e for e in registry.public()}
    assert not by_id[("animation", "pop")].hidden and by_id[("animation", "wiggle")].hidden
    assert by_id[("animation", "pop")].measured == 0.95
    assert by_id[("animation", "fade")].hidden  # the right shapes in the wrong colours
    assert by_id[("animation", "bounce")].hidden  # not measured yet
    assert not by_id[("caption", "none")].hidden and not by_id[("font", "anton")].hidden


def test_caption_emoji_suggestions_and_saved_looks(client, clip_id, monkeypatch):  # noqa: F811
    from backend.models import Transcript, Word
    from backend.pipeline import runner

    words = ["we", "made", "money", "and", "it", "was", "fire", "honestly", "then", "the", "dog", "laughed"]
    t = Transcript(language="en", words=[Word(text=w, start=20 + i, end=20.5 + i) for i, w in enumerate(words)])
    monkeypatch.setattr(runner, "load_transcript", lambda pdir: t)
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    got = client.post(f"/api/clips/{clip_id}/caption-emoji", json={"document": doc}).json()
    assert [(s["word"], s["emoji"]) for s in got] == [(2, "💰"), (6, "🔥"), (10, "🐶")]

    style = {"preset": "karaoke", "highlightColor": "#00E5FF", "font": "anton", "y": 0.6}
    looks = client.post("/api/caption-looks", json={"name": "Loud", "style": style}).json()
    assert looks[-1]["name"] == "Loud" and looks[-1]["style"]["highlightColor"] == "#00E5FF"
    assert client.post("/api/caption-looks", json={"name": "Bad", "style": {"preset": "nope"}}).status_code == 422
    assert client.get("/api/caption-looks").json()[-1]["style"]["y"] == 0.6
    assert client.delete("/api/caption-looks/Loud").json() == []


def test_caption_layout_includes_emoji_and_custom_fonts(client, clip_id, monkeypatch):  # noqa: F811
    from backend.models import Transcript, Word
    from backend.pipeline import runner

    t = Transcript(language="en", words=[Word(text=w, start=20 + i * 0.5, end=20.4 + i * 0.5)
                                         for i, w in enumerate("this is the best pizza in town".split())])
    monkeypatch.setattr(runner, "load_transcript", lambda pdir: t)
    pid = _project_of(clip_id)
    font = client.post(f"/api/assets?project_id={pid}&kind=font&filename=b.ttf",
                       content=(config.FONTS_DIR / "DMSerifDisplay-Regular.ttf").read_bytes()).json()
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    doc["assets"]["serif"] = {"kind": "font", "source": "library", "libraryId": font["id"]}
    capt = next(tr for tr in doc["tracks"] if tr["kind"] == "captions")
    capt["style"].update({"preset": "karaoke", "font": "serif"})
    capt["emoji"] = {"4": "🍕"}
    capt["breaks"] = [3]
    lay = client.post(f"/api/clips/{clip_id}/timeline-captions", json={"document": doc}).json()
    assert lay["font_family"] == "DM Serif Display" and lay["font_asset"] == "serif"
    assert lay["look"]["mode"] == "karaoke"
    assert [e["char"] for e in lay["emoji"]] == ["🍕"] and lay["emoji"][0]["cp"] == "1f355"
    firsts = [g["lines"][0]["words"][0] for g in lay["groups"]]
    assert 3 in firsts  # "best" starts a caption because of the break
    assert json.dumps(lay)  # plain JSON for the preview
