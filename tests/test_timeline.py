"""The timeline document: what it accepts, what it turns away, reading older documents, moving old clips over."""

import copy

import pytest

from backend import db
from backend.models import MediaInfo
from backend.timeline import migrate, upgrade
from backend.timeline.document import SCHEMA_VERSION, TimelineDoc, problems

MEDIA = MediaInfo(duration=600, width=1920, height=1080, coded_width=1920, coded_height=1080, fps=29.97, has_audio=True)


def doc(**changes):
    d = {
        "schemaVersion": 2,
        "canvas": {"width": 1080, "height": 1920, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}, "song": {"kind": "audio", "source": "library", "libraryId": 3},
                   "logo": {"kind": "image", "source": "library", "libraryId": 4}},
        "tracks": [
            {"id": "t-main", "kind": "video", "main": True, "items": [
                {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 10, "sourceOut": 20, "transitionOut": {"id": "crossfade", "duration": 0.5}},
                {"id": "v2", "assetId": "src", "start": 9.5, "sourceIn": 40, "sourceOut": 46, "speed": 2}]},
            {"id": "t-text", "kind": "overlay", "items": [
                {"id": "x1", "type": "text", "start": 1, "duration": 2, "text": "Wait for it",
                 "keyframes": {"scale": [{"t": 0, "v": 0.5, "ease": "out"}, {"t": 0.3, "v": 1}]},
                 "animation": {"in": {"id": "pop", "duration": 0.25}}},
                {"id": "x2", "type": "sticker", "start": 2, "duration": 1, "emoji": "🔥"},
                {"id": "x3", "type": "image", "start": 0, "duration": 12.5, "assetId": "logo"}]},
            {"id": "t-capt", "kind": "captions", "style": {"preset": "box"}, "wordEdits": {"12": "ClipMaker"}},
            {"id": "t-music", "kind": "audio", "items": [
                {"id": "m1", "assetId": "song", "start": 0, "sourceIn": 0, "sourceOut": 12.5, "fadeOut": 1, "duck": {"enabled": True}}]},
        ],
        "markers": [{"t": 3, "note": "the punchline"}],
    }
    for path, value in changes.items():
        target = d
        keys = path.split(".")
        for k in keys[:-1]:
            target = target[int(k)] if isinstance(target, list) else target[k]
        last = keys[-1]
        if value is DELETE:
            del target[int(last) if isinstance(target, list) else last]
        elif isinstance(target, list):
            target[int(last)] = value
        else:
            target[last] = value
    return d


DELETE = object()


def test_a_full_document_is_read_and_its_length_comes_from_the_main_track():
    d = TimelineDoc.model_validate(doc())
    assert d.duration == 12.5  # 10 s, then 6 s at 2x = 3 s, overlapping by the 0.5 s transition
    assert d.main().items[1].duration == 3
    assert d.captions().word_edits == {"12": "ClipMaker"}
    again = upgrade.load(upgrade.dump(d))
    assert upgrade.dump(again) == upgrade.dump(d)
    assert upgrade.dump(d)["tracks"][1]["items"][0]["animation"]["in"]["id"] == "pop"  # "in" keeps its JSON name


@pytest.mark.parametrize("changes, reason", [
    ({"tracks.0.items.1.start": 9}, "must start 0.5 s before"),
    ({"tracks.0.items.0.transitionOut": None, "tracks.0.items.1.start": 9}, "overlap"),
    ({"tracks.0.items.0.sourceOut": 9}, "ends before it starts"),
    ({"tracks.0.items.1.speed": 5}, "less than or equal to 4"),
    ({"tracks.0.items.1.speed": 0.1}, "greater than or equal to 0.25"),
    ({"tracks.0.items.1.assetId": "nope"}, "unknown asset 'nope'"),
    ({"tracks.0.items.1.assetId": "logo"}, "needs a video asset"),
    ({"tracks.1.items.2.assetId": "gone"}, "unknown asset 'gone'"),
    ({"tracks.1.items.0.duration": -1}, "greater than 0.001"),
    ({"tracks.1.items.0.start": -2}, "greater than or equal to 0"),
    ({"tracks.0.main": False}, "exactly one main video track"),
    ({"tracks.0.items": []}, "the main video track is empty"),
    ({"tracks.0.items.0.start": 1, "tracks.0.items.1.start": 10.5}, "must start at 0"),
    ({"tracks.0.items.1.transitionOut": {"id": "crossfade", "duration": 0.5}}, "last clip 'v2' can't have a transition"),
    ({"tracks.0.items.0.transitionOut": {"id": "crossfade", "duration": 2}, "tracks.0.items.1.start": 8}, "longer than half"),
    ({"tracks.1.items.1.id": "x1"}, "two items share the id 'x1'"),
    ({"tracks.1.items.0.keyframes": {"x": [{"t": 1, "v": 0}, {"t": 0.5, "v": 1}]}}, "keyframes must be in time order"),
    ({"tracks.2.wordEdits": {"first": "x"}}, "keyed by word number"),
    ({"canvas.width": 1081}, "even numbers"),
    ({"canvas.background": {"type": "image"}}, "background picture is missing"),
    ({"tracks.1.items.0.style": {"fill": "red"}}, "should match pattern"),
    ({"tracks.0.items.0.mystery": 1}, "Extra inputs are not permitted"),
])
def test_impossible_documents_are_turned_away_with_a_reason(changes, reason):
    with pytest.raises(ValueError) as err:
        TimelineDoc.model_validate(doc(**changes))
    assert reason in str(err.value)


def test_problems_lists_everything_at_once():
    d = TimelineDoc.model_validate(doc())
    bad = d.model_copy(deep=True)
    bad.main().items[1].asset_id = "nope"
    bad.tracks[1].items[1].id = "x1"
    assert len(problems(bad)) == 2


def test_a_long_list_of_problems_is_cut_short():
    d = doc()
    d["tracks"][1]["items"] = [{**d["tracks"][1]["items"][0], "id": "same"} for _ in range(8)]
    with pytest.raises(ValueError, match=r"and \d+ more") as e:
        TimelineDoc.model_validate(d)
    assert str(e.value).count("'same'") <= 6


def test_older_and_newer_documents():
    d = doc()
    assert upgrade.upgrade(d) == d and upgrade.upgrade(d) is not d
    with pytest.raises(upgrade.TooNew, match="newer version of ClipMaker"):
        upgrade.load({**d, "schemaVersion": SCHEMA_VERSION + 1})
    for broken in (None, [], {"schemaVersion": "1"}, {"schemaVersion": 0}):
        with pytest.raises(upgrade.Unreadable):
            upgrade.load(broken)
    with pytest.raises(upgrade.Unreadable, match="overlap"):
        upgrade.load(doc(**{"tracks.0.items.0.transitionOut": None}))



def test_upgrade_steps_run_in_order(monkeypatch):
    """As if version 3 existed: a version-1 document goes through both steps, and a gap is an error."""
    monkeypatch.setattr(upgrade, "SCHEMA_VERSION", 3)
    monkeypatch.setitem(upgrade.UPGRADES, 1, lambda old: {**old, "schemaVersion": 2, "steps": ["1 to 2"]})
    monkeypatch.setitem(upgrade.UPGRADES, 2, lambda old: {**old, "schemaVersion": 3, "steps": [*old.get("steps", []), "2 to 3"]})
    out = upgrade.upgrade({**doc(), "schemaVersion": 1})
    assert out["schemaVersion"] == 3 and out["steps"] == ["1 to 2", "2 to 3"]
    assert upgrade.upgrade(doc())["steps"] == ["2 to 3"]
    monkeypatch.delitem(upgrade.UPGRADES, 2)
    with pytest.raises(upgrade.Unreadable, match="no way to read document version 2"):
        upgrade.upgrade(doc())


def test_version_1_documents_are_upgraded():
    """Version 1 text had bold and italic switches and a font name; version 2 uses font ids."""
    old = {**doc(), "schemaVersion": 1}
    old["tracks"] = [*old["tracks"], {"id": "t-old-text", "kind": "overlay", "items": [
        {"id": "x-old", "type": "text", "start": 0, "duration": 2, "text": "Hi",
         "style": {"font": "Anton", "bold": True, "italic": False, "size": 80}}]}]
    d = upgrade.load(old)
    assert d.schema_version == 2
    style = d.tracks[-1].items[0].style
    assert style.font == "anton" and style.size == 80 and not hasattr(style, "bold")


def _clip(**kw):
    c = {"id": 7, "start": 12.5, "end": 41.0, "shape": "9:16", "framing_mode": "auto", "manual_crop": None,
         "caption_style": '{"preset": "pop", "text_color": "#FFFFFF", "highlight_color": "#00E5FF", "size": 1.2, "position": "middle", "uppercase": true}',
         "caption_words": '{"40": "Kubernetes", "41": ""}'}
    c.update(kw)
    return c


@pytest.mark.parametrize("framing, manual, layout, track", [
    ("auto", None, "auto", "face"),
    ("face", None, "full", "face"),
    ("center", None, "full", "center"),
    ("manual", '{"x": 0.25, "y": 0.6}', "full", "manual"),
    ("fit", None, "fit", "face"),
    ("split", None, "split", "face"),
])
def test_old_clips_become_documents_and_keep_every_setting(framing, manual, layout, track):
    c = _clip(framing_mode=framing, manual_crop=manual)
    d = migrate.from_clip(c, MEDIA)
    item = d.main().items[0]
    assert (item.source_in, item.source_out, item.speed, d.duration) == (12.5, 41.0, 1.0, 28.5)
    assert (item.layout.mode, item.layout.crop.track) == (layout, track)
    assert (d.canvas.width, d.canvas.height, d.canvas.fps) == (1080, 1920, 29.97)
    assert d.captions().style.preset == "pop" and d.captions().style.highlight_color == "#00E5FF"
    assert d.captions().word_edits == {"40": "Kubernetes", "41": ""}

    back = migrate.clip_fields(upgrade.load(upgrade.dump(d)))
    assert (back["start"], back["end"], back["shape"], back["framing_mode"]) == (12.5, 41.0, "9:16", framing)
    assert db.loads(back["manual_crop"]) == db.loads(manual)
    assert db.loads(back["caption_style"]) == db.loads(c["caption_style"])
    assert db.loads(back["caption_words"]) == db.loads(c["caption_words"])


def test_moving_over_details():
    # Every shape, a variable frame rate steadied the way clips always were, and a clip past the video's end.
    for shape, size in (("1:1", (1080, 1080)), ("4:5", (1080, 1350)), ("16:9", (1920, 1080))):
        d = migrate.from_clip(_clip(shape=shape), MEDIA)
        assert (d.canvas.width, d.canvas.height) == size
    vfr = MEDIA.model_copy(update={"fps": 29.4, "vfr": True})
    assert migrate.from_clip(_clip(), vfr).canvas.fps == 29
    fast = MEDIA.model_copy(update={"fps": 120})
    assert migrate.from_clip(_clip(), fast).canvas.fps == 60
    short = MEDIA.model_copy(update={"duration": 30})
    assert migrate.from_clip(_clip(), short).main().items[0].source_out == 30
    # Hidden captions are "none" for the old fields; no captions style at all reads as the default.
    d = migrate.from_clip(_clip(caption_style="{}", caption_words=None), MEDIA)
    assert d.captions().style.preset == "bold" and d.captions().word_edits == {}
    d.captions().hidden = True
    assert db.loads(migrate.clip_fields(d)["caption_style"])["preset"] == "none"
