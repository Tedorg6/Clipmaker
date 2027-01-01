"""The desktop app's side of the back end: the link to the desktop app, notifications, bringing data over from
the browser version, moving the data folder, updating the downloader, and running as the desktop app's child."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from functools import partial
from pathlib import Path

import pytest

from backend import config, db
from backend.services import datafolder, desktop, notify

TOKEN = "t" * 64


@pytest.fixture()
def in_desktop(monkeypatch):
    monkeypatch.setattr(config, "DESKTOP", True)
    monkeypatch.setenv("CLIPMAKER_SHELL_TOKEN", TOKEN)
    desktop.reset_for_tests()
    datafolder.reset_for_tests()
    yield
    desktop.reset_for_tests()
    datafolder.reset_for_tests()


def shell(client, path: str, body: dict | None = None, token: str = TOKEN):
    headers = {"X-ClipMaker-Shell": token}
    if body is None:
        return client.get(f"/api/desktop/shell/{path}", headers=headers)
    return client.post(f"/api/desktop/shell/{path}", json=body, headers=headers)


# --- paths -------------------------------------------------------------------------------------------

def test_user_data_dir_is_the_usual_place_on_each_system(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert config.user_data_dir() == tmp_path / "Local" / "io.github.tedorg6.clipmaker"  # not the program's folder
    monkeypatch.setattr(sys, "platform", "darwin")
    assert config.user_data_dir() == Path.home() / "Library" / "Application Support" / "ClipMaker"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert config.user_data_dir() == tmp_path / "share" / "ClipMaker"


def test_a_moved_data_folder_is_found_through_location_json(tmp_path):
    assert config.moved_data_dir(tmp_path) is None
    (tmp_path / "location.json").write_text(json.dumps({"data_dir": str(tmp_path / "elsewhere")}))
    assert config.moved_data_dir(tmp_path) == tmp_path / "elsewhere"
    (tmp_path / "location.json").write_text(json.dumps({"data_dir": "relative/path"}))
    assert config.moved_data_dir(tmp_path) is None  # never a relative path
    (tmp_path / "location.json").write_text("not json")
    assert config.moved_data_dir(tmp_path) is None


def test_other_parts_start_through_python_in_the_browser_version():
    assert config.self_command("worker") == [sys.executable, "-m", "backend.worker"]
    assert config.self_command("yt-dlp") == [sys.executable, "-m", "yt_dlp"]


def test_the_app_and_desktop_app_versions_match():
    conf = json.loads((config.ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text())
    assert conf["identifier"] == config.APP_ID
    cargo = (config.ROOT / "desktop" / "src-tauri" / "Cargo.toml").read_text()
    assert conf["version"] == config.APP_VERSION
    assert f'version = "{config.APP_VERSION}"' in cargo
    assert json.loads((config.ROOT / "desktop" / "package.json").read_text())["version"] == config.APP_VERSION
    assert f'version = "{config.APP_VERSION}"' in (config.ROOT / "pyproject.toml").read_text()


# --- the link to the desktop app -------------------------------------------------------------------

def test_the_browser_version_says_it_isnt_the_desktop_app(client):
    desktop.reset_for_tests()
    d = client.get("/api/desktop").json()
    assert d["desktop"] is False and d["connected"] is False and d["version"] == config.APP_VERSION
    r = client.put("/api/desktop/autostart", json={"enabled": True})
    assert r.status_code == 400 and "desktop app" in r.json()["detail"]["message"]
    assert shell(client, "poll").status_code == 403


def test_only_the_desktop_app_can_use_its_endpoints(client, in_desktop):
    assert shell(client, "poll", token="").status_code == 403
    assert shell(client, "poll", token="x" * 64).status_code == 403
    assert shell(client, "report", {"autostart": True}, token="wrong").status_code == 403
    assert shell(client, "poll").status_code == 200


def test_start_at_login_is_passed_on_and_reported_back(client, in_desktop):
    assert client.get("/api/desktop").json()["connected"] is False
    client.put("/api/desktop/autostart", json={"enabled": True})
    client.put("/api/desktop/autostart", json={"enabled": False})
    commands = shell(client, "poll").json()["commands"]
    assert [(c["type"], c["enabled"]) for c in commands] == [("set_autostart", False)]  # only the newest
    assert shell(client, "poll").json()["commands"] == []  # each is handed over once
    shell(client, "report", {"autostart": False, "shell_version": "0.3.0"})
    d = client.get("/api/desktop").json()
    assert d["connected"] is True and d["autostart"] is False


def test_restart_to_update_only_once_an_update_is_found(client, in_desktop):
    client.post("/api/desktop/update/check")
    assert shell(client, "poll").json()["commands"][0]["type"] == "check_update"
    assert client.get("/api/desktop").json()["update"]["state"] == "checking"
    r = client.post("/api/desktop/update/install")
    assert r.status_code == 400 and "no update to install" in r.json()["detail"]["message"]
    shell(client, "report", {"update": {"state": "available", "version": "0.3.1", "notes": "Fixes."}})
    d = client.post("/api/desktop/update/install").json()
    assert d["update"] == {"state": "available", "version": "0.3.1", "notes": "Fixes.", "progress": None, "error": None}
    assert shell(client, "poll").json()["commands"][0]["type"] == "install_update"
    shell(client, "report", {"update": {"state": "made-up"}})  # ignored
    assert client.get("/api/desktop").json()["update"]["state"] == "available"
    # Progress is kept between 0 and 1; a failed download can be tried again, a failed check can't install.
    shell(client, "report", {"update": {"state": "downloading", "version": "0.3.1", "progress": 7}})
    assert client.get("/api/desktop").json()["update"]["progress"] == 1.0
    shell(client, "report", {"update": {"state": "downloading", "version": "0.3.1", "progress": True}})
    assert client.get("/api/desktop").json()["update"]["progress"] is None
    assert client.post("/api/desktop/update/install").status_code == 400
    shell(client, "report", {"update": {"state": "error", "version": "0.3.1", "error": "Couldn't reach GitHub."}})
    assert client.post("/api/desktop/update/install").status_code == 200
    shell(client, "report", {"update": {"state": "error", "error": "Couldn't reach GitHub."}})
    assert client.post("/api/desktop/update/install").status_code == 400


def test_choosing_a_folder_goes_through_the_desktop_app(client, in_desktop, tmp_path):
    pick = client.post("/api/desktop/pick-folder", json={"purpose": "data_folder"}).json()["id"]
    assert client.get(f"/api/desktop/pick-folder/{pick}").json() == {"done": False, "path": None}
    cmd = shell(client, "poll").json()["commands"][0]
    assert cmd["type"] == "pick_folder" and cmd["id"] == pick and "data" in cmd["title"]
    shell(client, "report", {"folder_pick": {"id": pick, "path": str(tmp_path)}})
    assert client.get(f"/api/desktop/pick-folder/{pick}").json() == {"done": True, "path": str(tmp_path)}
    cancelled = client.post("/api/desktop/pick-folder", json={"purpose": "old_data"}).json()["id"]
    shell(client, "report", {"folder_pick": {"id": cancelled, "path": None}})
    assert client.get(f"/api/desktop/pick-folder/{cancelled}").json() == {"done": True, "path": None}


def test_the_tray_says_what_is_running(client, in_desktop):
    assert shell(client, "poll").json()["tray"]["status"] == "Nothing running"
    with db.db() as conn:
        pid = conn.execute("INSERT INTO projects(source_type, title, status, options, created_at, updated_at)"
                           " VALUES('file', 'tray', 'running', '{}', 0, 0)").lastrowid
        conn.execute("INSERT INTO jobs(project_id, kind, status, created_at) VALUES(?, 'process', 'running', 0)", (pid,))
    try:
        assert shell(client, "poll").json()["tray"]["status"] == "Making clips from 1 video"
    finally:
        with db.db() as conn:
            conn.execute("UPDATE jobs SET status='cancelled' WHERE project_id=?", (pid,))


# --- notifications ---------------------------------------------------------------------------------

def test_notifications_are_handed_to_the_desktop_app_once(client, in_desktop):
    notify.take_new(limit=1000)
    notify.add("clips_ready", "Your clips are ready", "3 clips from “A talk”", "/project/7")
    notify.add("failed", "Couldn't make clips", "“B”: No speech.", "/project/8")
    got = shell(client, "poll").json()["notifications"]
    assert [(n["title"], n["link"]) for n in got] == [("Your clips are ready", "/project/7"),
                                                      ("Couldn't make clips", "/project/8")]
    assert shell(client, "poll").json()["notifications"] == []
    with pytest.raises(ValueError):
        notify.add("x", "Outside", link="https://example.com/")
    with pytest.raises(ValueError):
        notify.add("x", "Outside", link="//example.com/")


def test_old_notifications_are_removed(in_desktop, monkeypatch):
    monkeypatch.setattr(notify, "KEEP", 3)
    for i in range(6):
        notify.add("clips_ready", f"n{i}")
    with db.db() as conn:
        titles = [r[0] for r in conn.execute("SELECT title FROM notifications ORDER BY id")]
    assert titles == ["n3", "n4", "n5"]


def test_the_browser_version_keeps_no_notifications(monkeypatch):
    monkeypatch.setattr(config, "DESKTOP", False)
    notify.take_new(limit=1000)
    notify.add("clips_ready", "Nobody would see this")
    assert notify.take_new() == []


def test_finished_and_failed_videos_make_notifications(in_desktop):
    from backend.pipeline import runner

    notify.take_new(limit=1000)
    with db.db() as conn:
        pid = conn.execute("INSERT INTO projects(source_type, title, status, options, created_at, updated_at)"
                           " VALUES('file', 'A long talk about bread', 'done', '{}', 0, 0)").lastrowid
        for rank in (1, 2):
            conn.execute("INSERT INTO clips(project_id, rank, start, end, orig_start, orig_end, title, status, created_at, updated_at)"
                         " VALUES(?, ?, 0, 10, 0, 10, 't', 'done', 0, 0)", (pid, rank))
    runner._notify({"kind": "process", "project_id": pid}, ok=True)
    runner._notify({"kind": "process", "project_id": pid}, ok=False, error={"message": "There's no speech."})
    runner._notify({"kind": "render", "project_id": pid}, ok=True)  # one clip re-made: no notification
    got = notify.take_new()
    assert [(n["title"], n["body"], n["link"]) for n in got] == [
        ("Your clips are ready", "2 clips from “A long talk about bread”", f"/project/{pid}"),
        ("Couldn't make clips", "“A long talk about bread”: There's no speech.", f"/project/{pid}"),
    ]


# --- bringing data over and moving the folder ------------------------------------------------------

def make_data_folder(folder: Path, projects: int = 2) -> Path:
    """A browser-version data folder: a database with projects whose files are inside it."""
    folder.mkdir(parents=True)
    db.migrate(folder / "clipmaker.db")
    with db.db(folder / "clipmaker.db") as conn:
        for i in range(1, projects + 1):
            pdir = folder / "projects" / str(i)
            (pdir / "exports").mkdir(parents=True)
            (pdir / "exports" / "01 - clip.mp4").write_bytes(b"video" * 100)
            conn.execute("INSERT INTO projects(id, source_type, title, status, options, created_at, updated_at, media_dir)"
                         " VALUES(?, 'file', ?, 'done', '{}', 0, 0, ?)", (i, f"video {i}", str(pdir)))
            conn.execute("INSERT INTO clips(project_id, rank, start, end, orig_start, orig_end, title, status, output_path, created_at,"
                         " updated_at) VALUES(?, 1, 0, 10, 0, 10, 't', 'done', ?, 0, 0)",
                         (i, str(pdir / "exports" / "01 - clip.mp4")))
        conn.execute("INSERT INTO settings(key, value) VALUES('projects_dir', ?)", (json.dumps(str(folder / "projects")),))
    (folder / "models" / "whisper-base").mkdir(parents=True)
    (folder / "models" / "whisper-base" / "model.bin").write_bytes(b"m" * 1000)
    (folder / "tools").mkdir()
    (folder / "tools" / "junk").write_text("not copied")
    (folder / "logs").mkdir()
    return folder


def test_paths_are_rewritten_only_inside_the_old_folder(tmp_path):
    src = make_data_folder(tmp_path / "old")
    with db.db(src / "clipmaker.db") as conn:
        conn.execute("UPDATE projects SET media_dir=? WHERE id=2", (str(tmp_path / "old-elsewhere" / "2"),))
    changed = datafolder.rewrite_paths(src / "clipmaker.db", src, tmp_path / "new")
    with db.db(src / "clipmaker.db") as conn:
        dirs = [r[0] for r in conn.execute("SELECT media_dir FROM projects ORDER BY id")]
        outputs = [r[0] for r in conn.execute("SELECT output_path FROM clips ORDER BY id")]
        setting = json.loads(conn.execute("SELECT value FROM settings WHERE key='projects_dir'").fetchone()[0])
    assert dirs == [str(tmp_path / "new" / "projects" / "1"), str(tmp_path / "old-elsewhere" / "2")]
    assert outputs[0] == str(tmp_path / "new" / "projects" / "1" / "exports" / "01 - clip.mp4")
    assert setting == str(tmp_path / "new" / "projects")
    assert changed == 4  # 1 project folder, 2 clip files and the setting; nothing outside the old folder
    # A folder whose name merely starts the same way isn't inside it.
    assert datafolder.rewrite_paths(src / "clipmaker.db", tmp_path / "old-else", tmp_path / "x") == 0


def test_browser_version_folders_are_found_in_the_usual_places(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "Downloads" / "clipmaker-main"
    make_data_folder(project / "data")
    (project / "backend").mkdir()
    (project / "backend" / "main.py").write_text("")
    (home / ".hidden" / "x" / "data").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(config, "user_data_dir", lambda: tmp_path / "appdata")
    assert datafolder.find_browser_folders() == [(project / "data").resolve()]
    info = datafolder.describe(project / "data")
    assert info["projects"] == 2 and info["in_use"] is False and info["size_bytes"] > 2000


def test_the_browser_version_notes_its_folder_for_the_desktop_app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "user_data_dir", lambda: tmp_path / "appdata")
    datafolder.remember_browser_folder()
    assert not (tmp_path / "appdata").exists()  # tests set CLIPMAKER_DATA: never noted
    monkeypatch.delenv("CLIPMAKER_DATA")
    monkeypatch.setattr(config, "DESKTOP", False)
    datafolder.remember_browser_folder()
    datafolder.remember_browser_folder()
    listed = json.loads((tmp_path / "appdata" / "browser-versions.json").read_text())["folders"]
    assert listed == [str(config.DATA_DIR)]


def wait_for_task() -> dict:
    for _ in range(200):
        t = datafolder.current()
        if t and t["state"] != "running":
            return t
        time.sleep(0.05)
    raise AssertionError("still copying")


def test_bringing_over_copies_everything_and_waits_for_a_restart(tmp_path, monkeypatch, in_desktop):
    old = make_data_folder(tmp_path / "old")
    new = tmp_path / "new"
    new.mkdir()
    db.migrate(new / "clipmaker.db")  # the desktop app's own, empty database
    monkeypatch.setattr(config, "DATA_DIR", new)
    restarts = []
    with pytest.raises(ValueError, match="projects here already"):
        datafolder.bring_over(old, project_count=1, then=lambda: restarts.append(1))
    datafolder.bring_over(old, project_count=0, then=lambda: restarts.append(1))
    task = wait_for_task()
    assert task["state"] == "done" and restarts == [1] and task["copied_bytes"] == task["total_bytes"]
    assert (new / "projects" / "1" / "exports" / "01 - clip.mp4").read_bytes() == b"video" * 100
    assert (new / "models" / "whisper-base" / "model.bin").exists()
    assert not (new / "tools").exists() and not (new / "logs").exists()
    assert (old / "projects" / "1").exists()  # the browser version keeps its data
    # The live database is only replaced at the next start, before anything opens it.
    with db.db(new / "clipmaker.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
    assert datafolder.take_incoming() is True
    assert datafolder.take_incoming() is False
    with db.db(new / "clipmaker.db") as conn:
        rows = conn.execute("SELECT media_dir FROM projects ORDER BY id").fetchall()
    assert [r[0] for r in rows] == [str(new / "projects" / "1"), str(new / "projects" / "2")]


def test_bringing_over_waits_until_the_browser_version_is_closed(tmp_path, monkeypatch, in_desktop):
    old = make_data_folder(tmp_path / "old")
    monkeypatch.setattr(datafolder, "in_use", lambda folder: True)
    with pytest.raises(ValueError, match="still running"):
        datafolder.bring_over(old, project_count=0, then=lambda: None)


def test_moving_the_data_folder_and_cleaning_up_after_the_restart(tmp_path, monkeypatch, in_desktop):
    home = tmp_path / "appdata"
    here = make_data_folder(home)
    monkeypatch.setattr(config, "user_data_dir", lambda: home)
    monkeypatch.setattr(config, "DATA_DIR", here)
    target = tmp_path / "Videos" / "ClipMaker data"
    with pytest.raises(ValueError, match="Wait for the clips being made"):
        datafolder.move_to(target, "the clips being made", then=lambda: None)
    with pytest.raises(ValueError, match="outside the current data folder"):
        datafolder.move_to(here / "inside", None, then=lambda: None)
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a.txt").write_text("x")
    with pytest.raises(ValueError, match="empty folder"):
        datafolder.move_to(tmp_path / "full", None, then=lambda: None)
    restarts = []
    datafolder.move_to(target, None, then=lambda: restarts.append(1))
    assert wait_for_task()["state"] == "done" and restarts == [1]
    pointer = json.loads((home / "location.json").read_text())
    assert pointer == {"data_dir": str(target), "moved_from": str(here)}
    assert config.moved_data_dir(home) == target
    assert (target / "projects" / "2" / "exports" / "01 - clip.mp4").exists()
    with db.db(target / "clipmaker.db") as conn:
        assert conn.execute("SELECT media_dir FROM projects WHERE id=1").fetchone()[0] == str(target / "projects" / "1")
    assert (here / "projects").exists()  # nothing deleted before the restart

    # After the restart the back end runs from the new folder, and removes what it copied from the old one.
    monkeypatch.setattr(config, "DATA_DIR", target)
    (here / "notes.txt").write_text("the person's own file")
    datafolder.finish_move()
    assert not (here / "projects").exists() and not (here / "clipmaker.db").exists() and not (here / "tools").exists()
    assert (here / "notes.txt").exists()  # anything else stays
    assert json.loads((home / "location.json").read_text()) == {"data_dir": str(target)}


def test_moving_back_to_the_usual_folder_removes_the_pointer(tmp_path, monkeypatch, in_desktop):
    home = tmp_path / "appdata"
    home.mkdir()
    elsewhere = make_data_folder(tmp_path / "elsewhere")
    (home / "location.json").write_text(json.dumps({"data_dir": str(elsewhere)}))
    monkeypatch.setattr(config, "user_data_dir", lambda: home)
    monkeypatch.setattr(config, "DATA_DIR", elsewhere)
    (home / "location.json").unlink()  # the usual folder must be empty apart from this pointer
    (home / "location.json").write_text(json.dumps({"data_dir": str(elsewhere)}))
    with pytest.raises(ValueError, match="empty folder"):
        datafolder.move_to(home, None, then=lambda: None)
    (home / "location.json").unlink()
    datafolder.move_to(home, None, then=lambda: None)
    assert wait_for_task()["state"] == "done"
    assert json.loads((home / "location.json").read_text()) == {"moved_from": str(elsewhere)}
    monkeypatch.setattr(config, "DATA_DIR", home)
    datafolder.finish_move()
    assert not (home / "location.json").exists() and not elsewhere.exists()


def test_bring_over_and_move_through_the_api(client, in_desktop, monkeypatch, tmp_path):
    monkeypatch.setattr(datafolder, "find_browser_folders", lambda: [])
    with db.db() as conn:
        has_projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] > 0
    d = client.get("/api/desktop/bring-over").json()
    assert d["can_bring_over"] is (not has_projects) and d["folders"] == []
    r = client.post("/api/desktop/bring-over", json={"path": str(tmp_path / "nothing-here")})
    assert r.status_code == 400
    r = client.post("/api/desktop/move", json={"path": "relative"})
    assert r.status_code == 400 and "full folder path" in r.json()["detail"]["message"]


# --- updating the downloader in the desktop app ------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="the stand-in downloader is a shell script")
@pytest.mark.parametrize("case", ["newer", "same", "tampered"])
def test_update_downloader_in_the_desktop_app(tmp_path, monkeypatch, case):
    from backend.pipeline import fetch

    release = tmp_path / "release"
    release.mkdir()
    version = "2099.01.02" if case != "same" else "2026.01.01"
    program = f"#!/bin/sh\necho {version}\n".encode()
    asset = fetch.standalone_asset()
    (release / asset).write_bytes(program)
    digest = hashlib.sha256(program if case != "tampered" else b"something else").hexdigest()
    (release / "SHA2-256SUMS").write_text(f"{'0' * 64}  yt-dlp.tar.gz\n{digest}  {asset}\n")
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(release))
    handler.log_message = lambda *a, **k: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(fetch, "STANDALONE_RELEASE", f"http://127.0.0.1:{server.server_address[1]}/")
    monkeypatch.setattr(fetch, "STANDALONE_DIR", tmp_path / "tools" / "yt-dlp-app")
    monkeypatch.setattr(fetch, "_bundled_version", lambda: "2026.01.01")
    monkeypatch.setattr(config, "FROZEN", True)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    try:
        ok, message = fetch.update_downloader()
    finally:
        server.shutdown()
    if case == "newer":
        assert ok and "2099.01.02" in message
        assert fetch.standalone_active()
        assert fetch.ytdlp_base()[0] == str(tmp_path / "tools" / "yt-dlp-app" / "yt-dlp")
    elif case == "same":
        assert ok and "2026.01.01" in message
        assert not fetch.standalone_active() and not (tmp_path / "tools" / "yt-dlp-app").exists()
    else:
        assert not ok and "checksum" in message
        assert not (tmp_path / "tools").exists() or not any((tmp_path / "tools").iterdir())


# --- running as the desktop app's child ------------------------------------------------------------

def test_desktop_mode_reports_its_address_and_stops_when_the_desktop_app_goes(tmp_path):
    env = {**os.environ, "CLIPMAKER_DATA": str(tmp_path), "CLIPMAKER_DESKTOP": "1", "CLIPMAKER_SHELL_TOKEN": TOKEN,
           "CLIPMAKER_NO_KEYRING": "1", "PYTHONUNBUFFERED": "1"}
    env.pop("CLIPMAKER_PORT", None)
    app = subprocess.Popen([sys.executable, "-m", "backend.main"], cwd=str(config.ROOT), env=env, text=True,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        lines = []
        for line in app.stdout:
            lines.append(line)
            if line.startswith("CLIPMAKER-"):
                break
        assert lines and lines[-1].startswith("CLIPMAKER-READY "), "".join(lines)
        info = json.loads(lines[-1].split(" ", 1)[1])
        assert info["version"] == config.APP_VERSION
        req = urllib.request.Request(info["url"] + "api/desktop/shell/poll", headers={"X-ClipMaker-Shell": TOKEN})
        assert json.loads(urllib.request.urlopen(req, timeout=10).read())["commands"] == []
        assert "Keep this window open" not in "".join(lines)  # no console text meant for people
        started = time.monotonic()
        app.stdin.close()  # the desktop app quits (or crashes)
        out = app.stdout.read()
        app.wait(timeout=20)
    finally:
        if app.poll() is None:
            app.kill()
    assert time.monotonic() - started < 10
    assert "Traceback" not in out, out
    assert not (tmp_path / "running.json").exists()
    log = (tmp_path / "logs" / "app.log").read_text()
    assert "the desktop app closed; stopping" in log
    assert "parent gone; stopping" in (tmp_path / "logs" / "worker.log").read_text()


def test_stopping_does_not_wait_for_a_library_thread_pool(tmp_path):
    """A model download (Hugging Face uses a thread pool) can run for minutes or sleep through a rate limit; a
    normal exit waits for it, so quitting would hang. exit_now leaves once our own cleanup is done."""
    script = ("import concurrent.futures, time\n"
              "pool = concurrent.futures.ThreadPoolExecutor(1)\n"
              "pool.submit(time.sleep, 120)\n"
              "print('busy', flush=True)\n"
              "from backend.services import proc\n"
              "proc.exit_now(0)\n")
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-c", script], cwd=str(config.ROOT), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.strip() == "busy", (done.returncode, done.stdout, done.stderr)
    assert time.monotonic() - started < 15


def test_a_second_desktop_back_end_on_the_same_folder_refuses(tmp_path):
    env = {**os.environ, "CLIPMAKER_DATA": str(tmp_path), "CLIPMAKER_NO_KEYRING": "1", "CLIPMAKER_NO_BROWSER": "1",
           "PYTHONUNBUFFERED": "1", "CLIPMAKER_PORT": "8797"}
    first = subprocess.Popen([sys.executable, "-m", "backend.main"], cwd=str(config.ROOT), env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen("http://127.0.0.1:8797/api/ping", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        second = subprocess.run(
            [sys.executable, "-m", "backend.main"], cwd=str(config.ROOT), capture_output=True, text=True, timeout=60,
            env={**env, "CLIPMAKER_DESKTOP": "1", "CLIPMAKER_SHELL_TOKEN": TOKEN, "CLIPMAKER_PORT": ""}, input="",
        )
    finally:
        first.terminate()
        first.wait(timeout=20)
    assert second.returncode == 3
    assert 'CLIPMAKER-ERROR {"code": "already_running", "port": 8797}' in second.stdout


def test_notifications_follow_the_setting(client, in_desktop):
    """On in the desktop app until switched off; switching off stops new ones."""
    assert client.get("/api/settings").json()["notify_when_done"] is True
    notify.add("clips_ready", "Shown")
    client.put("/api/settings", json={"notify_when_done": False})
    assert client.get("/api/settings").json()["notify_when_done"] is False
    notify.add("clips_ready", "Not shown")
    assert [n["title"] for n in notify.take_new()] == ["Shown"]


def test_notifications_are_off_by_default_in_the_browser_version(client):
    assert client.get("/api/settings").json()["notify_when_done"] is False


# --- About and licenses in the desktop app ----------------------------------------------------------

def test_about_lists_what_the_desktop_app_adds_only_in_the_desktop_app(client, monkeypatch):
    browser = {p["name"]: p for g in client.get("/api/about").json()["groups"] for p in g["parts"]}
    assert "Tauri" not in browser and browser["FFmpeg"]["source"].startswith("Downloaded")

    monkeypatch.setattr(config, "DESKTOP", True)
    groups = client.get("/api/about").json()["groups"]
    parts = {p["name"]: p for g in groups for p in g["parts"]}
    for name in ("Tauri", "Python", "PyInstaller's starter", "Deno", "tauri-plugin-updater", "wry"):
        assert name in parts, name
    assert parts["FFmpeg"]["source"] == "Comes with ClipMaker" and "GPL" in parts["FFmpeg"]["license"]
    crates = next(g for g in groups if g["title"].startswith("Rust libraries"))
    # the list comes from the desktop app's own lock file, so it can't fall behind Cargo.toml
    lock = (config.ROOT / "desktop" / "src-tauri" / "Cargo.lock").read_text()
    for p in crates["parts"]:
        assert f'name = "{p["name"]}"\nversion = "{p["version"]}"' in lock, p["name"]
    # every license link answers with a text, including those whose package ships none
    for p in parts.values():
        if p["license_id"] and p["license_id"] != "ffmpeg":
            r = client.get(f"/api/about/licenses/{p['license_id']}")
            assert r.status_code == 200 and len(r.json()["text"]) > 30, p["name"]
    assert "bootloader" in client.get("/api/about/licenses/file:PyInstaller-GPL-bootloader-exception").json()["text"].lower()
    assert client.get("/api/about/licenses/crate:tauri@0.0.0").status_code == 404
