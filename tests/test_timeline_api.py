"""Timeline routes: reading and saving a clip's document, stale saves, restore points, the old editor staying
in step, and the database moving to version 2 with a backup first."""

import sqlite3

import pytest

from backend import config, db
from backend.models import MediaInfo
from backend.services import storage

STYLE = '{"preset": "box", "text_color": "#FFFFFF", "highlight_color": "#FFD60A", "size": 1.0, "position": "low", "uppercase": false}'


@pytest.fixture()
def clip_id(client):
    now = db.now()
    with db.db() as conn:
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, created_at, updated_at)"
                               " VALUES('file','talk','done','{}',300,?,?)", (now, now)).lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
        cid = int(conn.execute(
            "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode, caption_style,"
            " caption_words, status, created_at, updated_at) VALUES(?,1,'c',20,50,20,50,'9:16','fit',?,'{\"4\": \"fixed\"}','done',?,?)",
            (pid, STYLE, now, now)).lastrowid)
    media = MediaInfo(duration=300, width=1920, height=1080, coded_width=1920, coded_height=1080, fps=25, has_audio=True)
    (pdir / "media.json").write_text(media.model_dump_json(), encoding="utf-8")
    return cid


def _detail(r):
    return r.json()["detail"]


def test_an_old_clip_gets_its_document_once(client, clip_id):
    r = client.get(f"/api/clips/{clip_id}/timeline")
    assert r.status_code == 200
    t = r.json()
    assert t["version"] == 1 and t["clip_id"] == clip_id
    doc = t["document"]
    item = doc["tracks"][0]["items"][0]
    assert (doc["schemaVersion"], doc["canvas"]["fps"], doc["duration"]) == (2, 25, 30)
    assert (item["sourceIn"], item["sourceOut"], item["layout"]["mode"]) == (20, 50, "fit")
    assert doc["tracks"][1]["style"]["preset"] == "box" and doc["tracks"][1]["wordEdits"] == {"4": "fixed"}
    assert client.get(f"/api/clips/{clip_id}/timeline").json()["version"] == 1
    assert client.get("/api/clips/999999/timeline").status_code == 404


def test_saving_mirrors_the_clip_and_refuses_stale_or_broken_edits(client, clip_id):
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    doc["canvas"].update(width=1080, height=1080)
    main = doc["tracks"][0]
    main["items"][0].update(sourceIn=30, sourceOut=45, layout={"mode": "full", "crop": {"track": "manual", "x": 0.3, "y": 0.5}})
    doc["tracks"][1]["style"]["preset"] = "pop"
    r = client.put(f"/api/clips/{clip_id}/timeline", json={"version": 1, "document": doc})
    assert r.status_code == 200 and r.json()["version"] == 2
    clip = client.get(f"/api/clips/{clip_id}").json()
    assert (clip["start"], clip["end"], clip["shape"], clip["framing_mode"]) == (30, 45, "1:1", "manual")
    assert clip["caption_style"]["preset"] == "pop"

    # Another window still on version 1.
    r = client.put(f"/api/clips/{clip_id}/timeline", json={"version": 1, "document": doc})
    assert r.status_code == 409
    assert (_detail(r)["code"], _detail(r)["action"]) == ("edit_conflict", "reload")

    # Overlapping clips on the main track: refused with the reason, nothing saved.
    main["items"].append({**main["items"][0], "id": "v2", "start": 10})
    r = client.put(f"/api/clips/{clip_id}/timeline", json={"version": 2, "document": doc})
    assert r.status_code == 422
    assert _detail(r)["code"] == "timeline_invalid"
    assert _detail(r)["message"] == "The edit can't be saved: main track items 'v1' and 'v2' overlap."
    main["items"].pop()
    for broken in ({**doc, "schemaVersion": 99}, {"hello": 1}, {**doc, "tracks": "none"}):
        r = client.put(f"/api/clips/{clip_id}/timeline", json={"version": 2, "document": broken})
        assert r.status_code in (409, 422)
    assert _detail(client.put(f"/api/clips/{clip_id}/timeline", json={"version": 2, "document": {**doc, "schemaVersion": 99}}))["code"] == "too_new"
    assert client.get(f"/api/clips/{clip_id}/timeline").json()["version"] == 2


def test_the_old_editor_stays_in_step(client, clip_id):
    client.get(f"/api/clips/{clip_id}/timeline")
    r = client.patch(f"/api/clips/{clip_id}", json={"start": 25, "end": 40, "framing_mode": "center",
                                                     "caption_words": {"4": "", "5": "ok"}})
    assert r.status_code == 200
    t = client.get(f"/api/clips/{clip_id}/timeline").json()
    item = t["document"]["tracks"][0]["items"][0]
    assert t["version"] == 2
    assert (item["sourceIn"], item["sourceOut"], item["layout"]["crop"]["track"]) == (25, 40, "center")
    assert t["document"]["tracks"][1]["wordEdits"] == {"4": "", "5": "ok"}
    # A title or a draft doesn't touch the document.
    client.patch(f"/api/clips/{clip_id}", json={"title": "New name", "draft": {"x": 1}})
    assert client.get(f"/api/clips/{clip_id}/timeline").json()["version"] == 2


def test_restore_points(client, clip_id):
    first = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    edited = {**first, "markers": [{"t": 2, "note": "here"}]}
    assert client.put(f"/api/clips/{clip_id}/timeline", json={"version": 1, "document": edited}).status_code == 200
    again = {**first, "markers": [{"t": 3, "note": "there"}]}
    assert client.put(f"/api/clips/{clip_id}/timeline", json={"version": 2, "document": again}).status_code == 200
    snaps = client.get(f"/api/clips/{clip_id}/snapshots").json()
    assert [s["reason"] for s in snaps] == ["autosave"]  # one restore point, from before the first change; the next comes after 5 minutes
    assert snaps[0]["duration"] == 30

    r = client.post(f"/api/clips/{clip_id}/snapshots/{snaps[0]['id']}/restore")
    assert r.status_code == 200
    assert r.json()["version"] == 4 and r.json()["document"]["markers"] == []
    snaps = client.get(f"/api/clips/{clip_id}/snapshots").json()
    assert snaps[0]["reason"] == "before restore"  # so going back can itself be undone
    assert client.post(f"/api/clips/{clip_id}/snapshots/{snaps[0]['id']}/restore").json()["document"]["markers"][0]["note"] == "there"
    assert client.post(f"/api/clips/{clip_id}/snapshots/999999/restore").status_code == 404

    assert client.delete(f"/api/clips/{clip_id}").status_code == 200
    with db.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM timelines WHERE clip_id=?", (clip_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM snapshots WHERE clip_id=?", (clip_id,)).fetchone()[0] == 0


def test_the_registry_lists_transitions(client):
    entries = client.get("/api/registry").json()
    names = {e["id"]: e["name"] for e in entries if e["kind"] == "transition"}
    assert names["crossfade"] == "Crossfade" and "zoom-in" in names


def test_the_database_is_backed_up_before_the_editor_tables_arrive(tmp_path):
    old = tmp_path / "clipmaker.db"
    conn = sqlite3.connect(old)
    for statement in db._split_sql(db.MIGRATIONS[0]):
        conn.execute(statement)
    conn.execute("PRAGMA user_version = 1")
    conn.execute("INSERT INTO settings(key, value) VALUES ('kept', '1')")
    conn.commit()
    conn.close()

    assert db.migrate(old) == len(db.MIGRATIONS)
    backup = tmp_path / "clipmaker-before-editor.db"
    with sqlite3.connect(backup) as b:
        assert b.execute("PRAGMA user_version").fetchone()[0] == 1
        assert b.execute("SELECT value FROM settings WHERE key='kept'").fetchone()[0] == "1"
    with sqlite3.connect(old) as n:
        tables = {r[0] for r in n.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"timelines", "snapshots", "assets", "templates", "exports"} <= tables

    fresh = tmp_path / "new" / "clipmaker.db"
    db.migrate(fresh)
    assert not (fresh.parent / "clipmaker-before-editor.db").exists()  # nothing to keep from an empty start
    assert config.DB_PATH.name == "clipmaker.db"


def test_preview_captions_follow_the_unsaved_edit(client, clip_id):
    from backend.models import Transcript, Word

    with db.db() as conn:
        pdir = storage.project_dir(dict(conn.execute("SELECT p.* FROM projects p JOIN clips c ON c.project_id=p.id WHERE c.id=?", (clip_id,)).fetchone()))
    words = [Word(text=f"w{i}", start=20 + i * 0.5, end=20 + i * 0.5 + 0.4) for i in range(60)]
    (pdir / "transcript.json").write_text(Transcript(language="en", words=words).model_dump_json(), encoding="utf-8")
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    # Cut out 25 s to 40 s: what's left is 20-25 and 40-50 of the video, so 15 s of timeline.
    first = doc["tracks"][0]["items"][0]
    doc["tracks"][0]["items"] = [{**first, "sourceOut": 25}, {**first, "id": "v2", "start": 5, "sourceIn": 40}]
    lay = client.post(f"/api/clips/{clip_id}/timeline-captions", json={"document": doc}).json()
    times = [t for g in lay["groups"] for t in g["word_times"]]
    assert lay["groups"][-1]["end"] <= 15.0 + 1e-6
    assert lay["texts"]["4"] == "fixed"  # the edit made to word 4 of the video
    # Word 40 (40.0-40.4 s in the video) is the first word after the cut, at 5 s on the timeline.
    after_cut = next(t for t in times if t[1] >= 5 - 1e-6)
    assert lay["texts"][str(after_cut[0])] == "w40" and abs(after_cut[1] - 5.0) < 1e-3
    # Every word on the timeline says which transcript word it is, so the editor can fix and retime it.
    assert lay["sources"][str(after_cut[0])] == 40
    assert all(lay["texts"][n] == ("fixed" if i == 4 else f"w{i}") for n, i in lay["sources"].items())
    doc["tracks"][1]["hidden"] = True
    assert client.post(f"/api/clips/{clip_id}/timeline-captions", json={"document": doc}).json() is None
    r = client.post(f"/api/clips/{clip_id}/timeline-captions", json={"document": {"schemaVersion": 1}})
    assert r.status_code == 422 and _detail(r)["code"] == "timeline_invalid"


def test_export_refuses_unfinished_features_and_keeps_a_restore_point(client, clip_id, monkeypatch):
    from backend.pipeline import runner

    queued = []
    monkeypatch.setattr(runner, "enqueue", lambda pid, kind, clip_id=None: queued.append((kind, clip_id)))
    with db.db() as conn:
        row = dict(conn.execute("SELECT p.* FROM projects p JOIN clips c ON c.project_id=p.id WHERE c.id=?", (clip_id,)).fetchone())
    (storage.project_dir(row) / "source").mkdir(exist_ok=True)
    (storage.project_dir(row) / "source" / "video.mp4").write_bytes(b"\0" * 64)
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    doc["tracks"][0]["items"][0]["effects"] = [{"id": "mystery"}]  # not one this version knows
    doc["tracks"][0]["items"][0]["speed"] = 2
    assert client.put(f"/api/clips/{clip_id}/timeline", json={"version": 1, "document": doc}).status_code == 200
    r = client.post(f"/api/clips/{clip_id}/render")
    assert r.status_code == 422 and _detail(r)["code"] == "cant_export"
    assert "mystery" in _detail(r)["message"] and not queued

    doc["tracks"][0]["items"][0]["effects"] = []
    assert client.put(f"/api/clips/{clip_id}/timeline", json={"version": 2, "document": doc}).status_code == 200
    assert client.post(f"/api/clips/{clip_id}/render").status_code == 200
    assert client.post(f"/api/clips/{clip_id}/render").status_code == 200
    assert queued == [("render", clip_id), ("render", clip_id)]
    reasons = [s["reason"] for s in client.get(f"/api/clips/{clip_id}/snapshots").json()]
    assert reasons.count("export") == 1  # the same edit exported twice keeps one restore point
