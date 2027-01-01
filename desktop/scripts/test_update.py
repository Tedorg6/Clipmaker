"""Checks the updater end to end on Linux, with builds made with a throwaway test key (never the real one):

    python desktop/scripts/test_update.py OLD.AppImage NEW.AppImage [--shots DIR]
    python desktop/scripts/test_update.py OLD.deb NEW.deb [--shots DIR]    (installs OLD.deb; needs root)

NEW's .sig must sit next to it, and both builds must have been made with an updater endpoint of
http://127.0.0.1:8799/latest.json (see desktop/README.md). A local server plays the part of GitHub Releases.

It checks that: with no newer version, Settings says so; a newer version whose signature doesn't match is refused
and nothing changes; the genuine one downloads (with progress), installs over the AppImage, and the app restarts
into the new version; quitting then stops everything."""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from test_shell import Failed, Run, wait_for

PORT = 8799


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def copyfile(self, source, outputfile):
        # About 100 MB a second, so the download takes a few seconds and its progress shows, as from GitHub.
        while chunk := source.read(1 << 20):
            outputfile.write(chunk)
            time.sleep(0.01)


def serve(folder: Path) -> http.server.ThreadingHTTPServer:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def offer(folder: Path, version: str, file_name: str, signature: str) -> None:
    """latest.json as the release workflow writes it: one entry per kind of install, so each gets its own file."""
    entry = {"signature": signature, "url": f"http://127.0.0.1:{PORT}/{file_name}"}
    kind = "deb" if file_name.endswith(".deb") else "appimage"
    (folder / "latest.json").write_text(json.dumps({
        "version": version, "notes": "A test update.", "pub_date": "2027-01-01T00:00:00Z",
        "platforms": {f"linux-x86_64-{kind}": entry},
    }))


def installed_version() -> str:
    r = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", PACKAGE], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


PACKAGE = "clip-maker"  # the .deb's package name, which Tauri makes from the product name


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("old", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--shots", type=Path)
    args = ap.parse_args()
    old_sig = Path(str(args.old) + ".sig").read_text().strip()
    new_sig = Path(str(args.new) + ".sig").read_text().strip()
    new_version = args.new.name.split("_")[1]

    deb = args.old.suffix == ".deb"
    run = Run(args.old, args.shots)
    if deb:
        subprocess.run(["dpkg", "-i", str(args.old)], check=True, capture_output=True)
        assert installed_version() == args.old.name.split("_")[1], installed_version()
        app = Path("/usr/bin/clipmaker")
    else:
        app = run.tmp / "ClipMaker.AppImage"  # a copy the update can replace
        shutil.copy2(args.old, app)
    run.app = app
    site = run.tmp / "site"
    site.mkdir()
    shutil.copy2(args.new, site / args.new.name)
    server = serve(site)
    ok = False

    def update() -> dict:
        return run.api("GET", "/api/desktop")["update"]

    def mine(everything: bool = False) -> list[psutil.Process]:
        """Processes of this test's session; without `everything`, only the app's own (not the display, the
        notification server, or the services the session bus starts on its own, like the desktop portals)."""
        out = []
        for p in psutil.process_iter(["environ", "name"]):
            try:
                environ = p.info["environ"] or {}
                if environ.get("HOME") != str(run.home):
                    continue
                # D-Bus marks the services it starts (and so their children) with DBUS_STARTER_BUS_TYPE.
                if not everything and (p.info["name"] in ("dbus-daemon", "Xvfb", "dunst")
                                       or "DBUS_STARTER_BUS_TYPE" in environ):
                    continue
                out.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return out

    try:
        run.start_display()
        run.shell = run.launch()
        wait_for("the back end", run.ready_urls, timeout=180)
        wait_for("the desktop app to connect", lambda: run.api("GET", "/api/desktop")["connected"], timeout=15)

        # 1. Nothing newer.
        offer(site, "0.3.0", args.new.name, new_sig)
        run.api("POST", "/api/desktop/update/check")
        u = wait_for("the check", lambda: (u := update())["state"] in ("none", "error", "available") and u, timeout=30)
        assert u["state"] == "none", u
        print("no newer version: Settings says this is the newest version")

        # 2. A newer version with a signature that doesn't match the file (a real signature, of another file).
        offer(site, new_version, args.new.name, old_sig)
        run.api("POST", "/api/desktop/update/check")
        u = wait_for("the check", lambda: (u := update())["state"] in ("available", "error") and u, timeout=30)
        assert u["state"] == "available" and u["version"] == new_version, u
        before = sha(app)
        run.api("POST", "/api/desktop/update/install")
        u = wait_for("the refusal", lambda: (u := update())["state"] == "error" and u, timeout=120)
        assert "signature" in (u["error"] or ""), u
        assert sha(app) == before and run.shell.poll() is None
        if deb:
            assert installed_version() == args.old.name.split("_")[1]
        print(f"tampered update: refused ({u['error']}); nothing changed")

        # 3. The genuine update.
        offer(site, new_version, args.new.name, new_sig)
        run.api("POST", "/api/desktop/update/check")
        wait_for("the check", lambda: update()["state"] == "available", timeout=30)
        run.api("POST", "/api/desktop/update/install")
        seen = set()
        progress = []
        installing_shot = []

        def restarted() -> bool:
            try:
                u = update()
                seen.add(u["state"])
                if u.get("progress") is not None:
                    progress.append(u["progress"])
            except OSError:
                seen.add("(restarting)")
            log = run.log()
            if f"installing version {new_version}" in log and not installing_shot:
                installing_shot.append(True)
                time.sleep(0.5)
                run.shot("update-installing")  # the splash says what's happening (and, for .deb, the password)
            return f"ClipMaker {new_version} starting" in log

        wait_for("the restart into the new version", restarted, timeout=300, every=0.2)
        wait_for("the new back end", lambda: len(run.ready_urls()) >= 2, timeout=180)
        if deb:
            assert installed_version() == new_version, f"installed: {installed_version()}"
        else:
            assert sha(app) == sha(args.new), "the AppImage wasn't replaced"
        # "installing" lasts only until the back end stops (half a second), so the page may not catch it in its
        # poll; the shell logs that the back end had it before stopping. The splash shows it from then on.
        assert "downloading" in seen, seen
        log = run.log()
        assert f"installing version {new_version}\n" in log, "the page wasn't told about the install in time"
        assert log.index(f"installing version {new_version}") < log.rindex("the back end stopped"), log
        assert "didn't stop in time" not in log, "the back end had to be ended instead of stopping cleanly"
        stop_line = next(l for l in log.splitlines() if "the back end stopped" in l)
        print("before installing:", stop_line.split(" ", 1)[1])
        assert max(progress or [0]) > 0.2, f"progress seen: {progress}"
        print(f"genuine update: states seen {sorted(seen)}, progress up to {max(progress or [0]):.0%}; "
              f"installed, restarted into {new_version}")
        wait_for("the desktop app to connect again", lambda: run.api("GET", "/api/desktop")["connected"], timeout=15)
        time.sleep(2)
        run.shot("update-restarted")

        # Quit the updated app; nothing of ours may be left running.
        family = mine()
        assert any(p.name() == "clipmaker-backend" for p in family), [p.name() for p in family]
        code = subprocess.run([str(app), "--quit"], env=run.env, capture_output=True, timeout=60).returncode
        assert code == 0, code
        gone, alive = psutil.wait_procs(family, timeout=30)
        assert not alive, [(p.pid, p.name()) for p in alive]
        print(f"quit: everything stopped ({len(gone)} processes)")
        ok = True
        print("update test passed")
    except (Failed, AssertionError) as exc:
        print(f"FAILED: {exc}")
        print("--- desktop.log ---\n" + run.log()[-3000:])
    finally:
        server.shutdown()
        for p in mine(everything=True):
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
        run.stop_display()
        if deb:
            subprocess.run(["dpkg", "-r", PACKAGE], capture_output=True)
        if ok:
            shutil.rmtree(run.tmp, ignore_errors=True)
        else:
            print(f"kept {run.tmp} for a look")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
