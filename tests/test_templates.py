"""Milestone 12 templates and brand kit: saving a clip's style and using it on any clip of any project (imported
fonts and the logo travel with it), Apply to all (three pictures first, then every clip with a restore point),
and the brand kit (colors, fonts and logo; files checked before they're kept)."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend import db
from backend.models import MediaInfo
from backend.services import brand, storage
from backend.timeline import store, upgrade
from backend.timeline import templates as tpl
from tests.test_assets import png_with_text

STYLE = '{"preset": "bold", "text_color": "#FFFFFF", "highlight_color": "#FFD60A", "size": 1.0, "position": "low", "uppercase": false}'
FONT = Path(__file__).resolve().parent.parent / "backend" / "assets" / "fonts" / "DMSerifDisplay-Regular.ttf"


def _base(text: dict | None = None, music_db: float = -6.0) -> dict:
    d = {"schemaVersion": 1, "canvas": {"width": 1080, "height": 1920, "fps": 30},
         "assets": {"src": {"kind": "video", "source": "project"}, "song": {"kind": "audio", "source": "library", "libraryId": 9}},
         "tracks": [{"id": "t-main", "kind": "video", "main": True, "items": [
             {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 10, "sourceOut": 16},
             {"id": "v2", "assetId": "src", "start": 6, "sourceIn": 30, "sourceOut": 34}]},
             {"id": "t-capt", "kind": "captions", "style": {"preset": "bold"}},
             {"id": "t-music", "kind": "audio", "items": [
                 {"id": "m1", "assetId": "song", "start": 0, "sourceIn": 0, "sourceOut": 10, "volumeDb": music_db}]}]}
    if text is not None:
        d["tracks"].insert(1, {"id": "t-layers", "kind": "overlay", "items": [
            {"id": "x1", "type": "text", "start": 0.5, "duration": 2, "text": "hello", "style": text}]})
    return d


def _styled():
    d = _base({"font": "permanent-marker", "size": 140, "fill": "#FFD60A", "uppercase": True, "width": 0.9,
               "stroke": {"color": "#000000", "width": 8}}, music_db=-18)
    d["canvas"].update(width=1080, height=1080, background={"type": "color", "color": "#112233"})
    for it in d["tracks"][0]["items"]:
        it.update(look={"id": "warm", "strength": 0.7}, adjust={"contrast": 0.2}, layout={"mode": "fit"})
    d["tracks"][3]["items"][0].update(fadeIn=1.5, fadeOut=2.0, duck={"enabled": True, "amountDb": -14})
    d["tracks"][2]["style"] = {"preset": "pop", "highlightColor": "#00E5FF", "size": 1.2}
    d["assets"]["logo"] = {"kind": "image", "source": "library", "libraryId": 7}
    d["tracks"][1]["items"].append({"id": "i1", "type": "image", "assetId": "logo", "start": 0, "duration": 10, "width": 200,
                                    "transform": {"x": 0.1, "y": 0.9, "opacity": 0.8}})
    return upgrade.load(d)


def test_a_style_comes_off_one_clip_and_goes_on_another():
    styled = _styled()
    frag = tpl.extract(styled, tpl.PARTS)
    assert frag.parts() == ["captions", "text", "look", "layout", "logo", "music"]  # no cards were asked for
    plain = upgrade.load(_base({"font": "anton", "size": 80, "width": 0.6}))
    out = tpl.apply(plain, frag)

    assert (out.captions().style.preset, out.captions().style.highlight_color, out.captions().style.size) == ("pop", "#00E5FF", 1.2)
    text = out.tracks[1].items[0]
    assert (text.style.font, text.style.fill, text.style.stroke.width) == ("permanent-marker", "#FFD60A", 8)
    assert (text.style.size, text.style.width, text.text) == (80, 0.6, "hello")  # its own size and words stay
    assert all((i.look.id, i.look.strength, i.adjust) == ("warm", 0.7, {"contrast": 0.2}) for i in out.main().items)
    assert (out.canvas.width, out.canvas.height, out.canvas.background.type) == (1080, 1080, "color")
    assert all(i.layout.mode == "fit" for i in out.main().items)
    assert [(i.source_in, i.source_out) for i in out.main().items] == [(10, 16), (30, 34)]  # the cut is the clip's own
    music = out.tracks[3].items[0]
    assert (music.volume_db, music.fade_in, music.fade_out, music.duck.enabled) == (-18, 1.5, 2.0, True)
    logo_track = next(t for t in out.tracks if t.id == tpl.LOGO_TRACK)
    logo = logo_track.items[0]
    assert (logo.id, logo.width, logo.duration, out.assets[logo.asset_id].library_id) == ("logo", 200, 10, 7)

    again = tpl.apply(out, frag)  # nothing doubles
    assert not tpl.changed_parts(out, again)
    assert sum(1 for t in again.tracks if t.id == tpl.LOGO_TRACK) == 1

    assert tpl.only(frag, ["look", "music"]).parts() == ["look", "music"]
    bare = upgrade.load({**_base(), "tracks": _base()["tracks"][:2]})  # no text layer, no music
    assert tpl.extract(bare, ["text", "music", "look"]).parts() == ["look"]
    assert tpl.apply(bare, tpl.only(frag, ["music", "text"])).model_dump() == bare.model_dump()

    cards = tpl.apply(plain, tpl.Fragment(intro=tpl.CardPart(text="Watch this", duration=1.5), outro=tpl.CardPart(text="Follow")))
    track = next(t for t in cards.tracks if t.id == tpl.CARD_TRACK)
    intro, outro = track.items
    assert (intro.id, intro.start, intro.duration, intro.text) == ("card-intro", 0, 1.5, "Watch this")
    assert (outro.id, outro.start + outro.duration) == ("card-outro", cards.duration)
    assert tpl.extract(cards, ["text"]).text.font == "anton"  # a card isn't one of the clip's text layers


# --- the API ------------------------------------------------------------------------------------------------------


def _project(title: str, n: int) -> tuple[int, list[int]]:
    now = db.now()
    with db.db() as conn:
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, created_at, updated_at)"
                               " VALUES('file',?,'done','{}',120,?,?)", (title, now, now)).lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
        cids = [int(conn.execute(
            "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
            " caption_words, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,'9:16','fit',?,'{}','done',?,?)",
            (pid, k, f"Clip {k}", 10 * k, 10 * k + 8, 10 * k, 10 * k + 8, STYLE, now, now)).lastrowid) for k in range(1, n + 1)]
    media = MediaInfo(duration=120, width=1920, height=1080, coded_width=1920, coded_height=1080, fps=30, has_audio=True)
    (pdir / "media.json").write_text(media.model_dump_json(), encoding="utf-8")
    return pid, cids


def _doc(client, cid: int) -> tuple[dict, int]:
    t = client.get(f"/api/clips/{cid}/timeline").json()
    return t["document"], t["version"]


def _save(client, cid: int, doc: dict, version: int) -> None:
    r = client.put(f"/api/clips/{cid}/timeline", json={"version": version, "document": doc})
    assert r.status_code == 200, r.text


@pytest.fixture()
def projects(client):
    a = _project("talk", 2)
    b = _project("podcast", 3)
    yield a, b
    client.put("/api/brand-kit", json={"colors": [], "fonts": []})
    client.delete("/api/brand-kit/logo")
    for t in client.get("/api/templates").json():
        client.delete(f"/api/templates/{t['id']}")


def _dress(client, pid: int, cid: int) -> dict:
    """Give a clip an imported caption font, a look and an imported logo (as the editor would)."""
    font = client.post(f"/api/assets?project_id={pid}&kind=font&filename=Serif.ttf", content=FONT.read_bytes()).json()
    logo = client.post(f"/api/assets?project_id={pid}&kind=image&filename=logo.png", content=png_with_text()).json()
    doc, version = _doc(client, cid)
    doc["assets"][f"font-{font['id']}"] = {"kind": "font", "source": "library", "libraryId": font["id"]}
    doc["assets"]["logo"] = {"kind": "image", "source": "library", "libraryId": logo["id"]}
    doc["tracks"][1]["style"].update(preset="pop", font=f"font-{font['id']}", highlightColor="#FF5A1F")
    for it in doc["tracks"][0]["items"]:
        it["look"] = {"id": "cool", "strength": 0.5}
    doc["tracks"].append({"id": "t-layers", "kind": "overlay", "items": [
        {"id": "i1", "type": "image", "assetId": "logo", "start": 0, "duration": 8, "width": 180, "transform": {"x": 0.85, "y": 0.1}}]})
    _save(client, cid, doc, version)
    return doc


def _assets(client, pid: int, kind: str) -> list[dict]:
    return client.get(f"/api/assets?project_id={pid}&kind={kind}").json()


def test_a_template_takes_its_fonts_and_logo_to_another_project(client, projects):
    (pa, (a1, _)), (pb, (b1, _, _)) = projects
    _dress(client, pa, a1)
    r = client.post("/api/templates", json={"name": "  Orange talk ", "clip_id": a1, "parts": ["captions", "look", "logo", "intro"],
                                            "intro": {"text": "Watch   this", "duration": 1.5}})
    assert r.status_code == 200, r.text
    t = r.json()
    assert (t["name"], t["parts"]) == ("Orange talk", ["captions", "look", "logo", "intro"])
    assert t["part_labels"] == ["Caption style", "Look", "Logo", "Intro card"]
    # Kept apart from the project: the font and logo are shared files now.
    frag = t["fragment"]
    (key, ref), = frag["assets"].items()
    assert key.startswith("font-") and ref["source"] == "builtin" and ref["name"].startswith("shared:")
    assert frag["captions"]["font"] == key and frag["logo"]["asset"]["name"].startswith("shared:")
    assert frag["intro"]["text"] == "Watch this"
    assert len(list(brand.folder().glob("*.ttf"))) >= 1 and len(list(brand.folder().glob("*.png"))) >= 1

    assert [x["id"] for x in client.get("/api/templates").json()] == [t["id"]]
    assert client.put(f"/api/templates/{t['id']}", json={"name": "Podcast"}).json()["name"] == "Podcast"

    doc, _ = _doc(client, b1)
    out = client.post(f"/api/templates/{t['id']}/apply", json={"clip_id": b1, "document": doc})
    assert out.status_code == 200, out.text
    got = out.json()
    assert got["parts"] == ["captions", "look", "logo", "intro"]
    d = got["document"]
    fonts_b, images_b = _assets(client, pb, "font"), _assets(client, pb, "image")
    assert len(fonts_b) == 1 and len(images_b) == 1  # brought into this project
    style = next(tr for tr in d["tracks"] if tr["kind"] == "captions")["style"]
    assert (style["preset"], style["highlightColor"], style["font"]) == ("pop", "#FF5A1F", f"font-{fonts_b[0]['id']}")
    assert d["assets"][style["font"]]["libraryId"] == fonts_b[0]["id"]
    logo = next(tr for tr in d["tracks"] if tr["id"] == tpl.LOGO_TRACK)["items"][0]
    assert d["assets"][logo["assetId"]]["libraryId"] == images_b[0]["id"]
    assert next(tr for tr in d["tracks"] if tr["id"] == tpl.CARD_TRACK)["items"][0]["text"] == "Watch this"
    assert all(i["look"]["id"] == "cool" for i in d["tracks"][0]["items"])
    assert _doc(client, b1)[1] == 1  # nothing saved: the editor puts it in as one step

    again = client.post(f"/api/templates/{t['id']}/apply", json={"clip_id": b1, "document": doc, "parts": ["look"]}).json()
    assert again["parts"] == ["look"] and len(_assets(client, pb, "font")) == 1  # each file comes in once

    bad = client.post("/api/templates", json={"name": "", "clip_id": a1, "parts": ["look"]})
    assert bad.status_code == 422
    assert client.post("/api/templates", json={"name": "x", "clip_id": a1, "parts": ["sparkles"]}).status_code == 422
    none = client.post("/api/templates", json={"name": "x", "clip_id": b1, "parts": ["music", "text"]})
    assert none.status_code == 422 and "none of those parts" in none.json()["detail"]["message"]
    assert client.post("/api/templates/999999/apply", json={"clip_id": b1, "document": doc}).status_code == 404
    assert client.delete(f"/api/templates/{t['id']}").json() == []


def test_apply_to_all_shows_three_clips_then_changes_each_with_a_restore_point(client, projects):
    (pa, (a1, a2)), (pb, (b1, b2, b3)) = projects
    src = _dress(client, pb, b1)
    before = [_doc(client, c)[1] for c in (b2, b3)]

    r = client.post(f"/api/projects/{pb}/apply", json={"source": "clip", "clip_id": b1, "parts": ["captions", "look"], "preview": True})
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["parts"], p["clips"], p["changed"]) == (["captions", "look"], 2, [])
    assert [x["clip_id"] for x in p["previews"]] == [b2, b3]
    with db.db() as conn:
        rows = [dict(conn.execute("SELECT kind, status, document FROM exports WHERE id=?", (x["export_id"],)).fetchone())
                for x in p["previews"]]
        assert all((row["kind"], row["status"]) == ("still", "queued") for row in rows)
        assert all('"cool"' in row["document"] for row in rows)  # the pictures show the change
        conn.execute("UPDATE exports SET status='cancelled' WHERE kind='still' AND status='queued'")
    assert [_doc(client, c)[1] for c in (b2, b3)] == before  # nothing changed yet

    done = client.post(f"/api/projects/{pb}/apply", json={"source": "clip", "clip_id": b1, "parts": ["captions", "look"],
                                                         "document": src}).json()
    assert done["changed"] == [b2, b3]
    for c in (b2, b3):
        doc, version = _doc(client, c)
        assert version == 2 and doc["tracks"][1]["style"]["preset"] == "pop"
        assert all(i["look"]["id"] == "cool" for i in doc["tracks"][0]["items"])
        assert doc["assets"][doc["tracks"][1]["style"]["font"]]["libraryId"] == src["assets"][src["tracks"][1]["style"]["font"]]["libraryId"]
        with db.db() as conn:
            assert conn.execute("SELECT reason FROM snapshots WHERE clip_id=? ORDER BY id DESC", (c,)).fetchone()[0] == "before apply"
    assert client.post(f"/api/projects/{pb}/apply", json={"source": "clip", "clip_id": b1, "parts": ["captions", "look"]}).json()["changed"] == []

    t = client.post("/api/templates", json={"name": "Cool", "clip_id": b1, "parts": ["look", "logo"]}).json()
    by_template = client.post(f"/api/projects/{pa}/apply", json={"source": "template", "template_id": t["id"], "parts": ["logo"]}).json()
    assert by_template["changed"] == [a1, a2]
    doc_a = _doc(client, a2)[0]
    logo = next(tr for tr in doc_a["tracks"] if tr["id"] == tpl.LOGO_TRACK)["items"][0]
    assert doc_a["assets"][logo["assetId"]]["libraryId"] == _assets(client, pa, "image")[0]["id"]

    elsewhere = client.post(f"/api/projects/{pa}/apply", json={"source": "clip", "clip_id": b1, "parts": ["look"]})
    assert elsewhere.status_code == 422 and "another project" in elsewhere.json()["detail"]["message"]
    assert client.post(f"/api/projects/{pa}/apply", json={"source": "template", "parts": ["look"]}).status_code == 422
    nothing = client.post(f"/api/projects/{pa}/apply", json={"source": "brand", "parts": ["logo"]})
    assert nothing.status_code == 422 and "nothing to apply" in nothing.json()["detail"]["message"]


def test_the_brand_kit_checks_what_it_keeps_and_is_offered_everywhere(client, projects):
    (pa, (a1, a2)), _ = projects
    assert client.get("/api/brand-kit").json() == {"colors": [], "fonts": [], "logo": None}
    kit = client.put("/api/brand-kit", json={"colors": ["#ff5a1f", "#FF5A1F", "#111827"], "fonts": ["anton"]}).json()
    assert kit["colors"] == ["#FF5A1F", "#111827"] and [(f["key"], f["builtin"]) for f in kit["fonts"]] == [("anton", True)]
    bad = client.put("/api/brand-kit", json={"colors": ["red"]})
    assert bad.status_code == 422 and "isn't a color" in bad.json()["detail"]["message"]
    assert client.put("/api/brand-kit", json={"colors": ["#000000"] * 9}).status_code == 422
    unknown = client.put("/api/brand-kit", json={"fonts": ["comic-sans"]})
    assert unknown.status_code == 422 and "Import it first" in unknown.json()["detail"]["message"]

    # A broken font file is refused with a reason, and nothing is kept.
    kept = set(brand.folder().iterdir())
    broken = client.post("/api/brand-kit/font?filename=Broken.ttf", content=b"\x00\x01\x00\x00" + b"\x07" * 400)
    assert broken.status_code == 400 and broken.json()["detail"]["message"][0].isupper()
    assert set(brand.folder().iterdir()) == kept
    assert client.post("/api/brand-kit/font?filename=empty.ttf", content=b"").status_code == 400

    kit = client.post("/api/brand-kit/font?filename=My%20Serif.ttf", content=FONT.read_bytes()).json()
    shared = kit["fonts"][1]
    assert (shared["builtin"], shared["family"], shared["key"].startswith("shared:")) == (False, "DM Serif Display", True)
    served = client.get(shared["url"])
    assert served.status_code == 200 and served.headers["content-type"] == "font/ttf" and served.content == FONT.read_bytes()
    kit = client.put("/api/brand-kit", json={"colors": kit["colors"], "fonts": [shared["key"], "anton"]}).json()
    assert [f["key"] for f in kit["fonts"]] == [shared["key"], "anton"]

    kit = client.post("/api/brand-kit/logo?filename=logo.png", content=png_with_text()).json()
    assert (kit["logo"]["width"], kit["logo"]["height"]) == (64, 32)
    png = client.get(kit["logo"]["url"])
    assert png.headers["content-type"] == "image/png" and b"Secret Street" not in png.content  # cleaned, like any picture
    assert client.post("/api/brand-kit/logo?filename=x.png", content=b"<html>").status_code == 400
    for bad_name in ("x.png", "..%2Fclipmaker.db", "0" * 64 + ".exe"):
        assert client.get(f"/api/shared/{bad_name}").status_code == 404

    first = client.post("/api/brand-kit/use", json={"project_id": pa, "key": "logo"}).json()
    assert client.post("/api/brand-kit/use", json={"project_id": pa, "key": "logo"}).json()["id"] == first["id"]
    font = client.post("/api/brand-kit/use", json={"project_id": pa, "key": shared["key"]}).json()
    assert font["kind"] == "font" and font["family"] == "DM Serif Display"
    assert client.post("/api/brand-kit/use", json={"project_id": pa, "key": "shared:nope.ttf"}).status_code == 404

    # The brand kit as a source for Apply to all: the logo, and captions in its first font and color.
    r = client.post(f"/api/projects/{pa}/apply", json={"source": "brand", "parts": ["captions", "logo"]}).json()
    assert r["changed"] == [a1, a2]
    doc = _doc(client, a1)[0]
    style = doc["tracks"][1]["style"]
    assert style["highlightColor"] == "#FF5A1F" and doc["assets"][style["font"]]["libraryId"] == font["id"]
    assert any(tr["id"] == tpl.LOGO_TRACK for tr in doc["tracks"])

    assert client.delete("/api/brand-kit/logo").json()["logo"] is None
    with db.db() as conn:  # a file removed by hand is dropped from the kit, not shown broken
        doc_font = store.load(conn, a1)[0]
    assert doc_font.captions() is not None
    (brand.folder() / shared["key"].removeprefix("shared:")).unlink()
    assert [f["key"] for f in client.get("/api/brand-kit").json()["fonts"]] == ["anton"]
