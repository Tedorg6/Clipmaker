"""Checks the desktop app itself on Linux, under a virtual screen: it starts and shows the interface, start at
login switches on and off, a second start only brings the first to the front, the folder picker answers, the
back end is started again once after a crash (and the window explains a second crash), Try again works, and
quitting stops everything with nothing left running.

    python desktop/scripts/test_shell.py desktop/src-tauri/target/debug/clipmaker-desktop [--shots DIR]
    python desktop/scripts/test_shell.py /path/to/ClipMaker.AppImage --shots DIR

It uses a throwaway home folder, so it never touches real settings or data. It needs Xvfb, dbus-launch and
xdotool (and dunst, if present, for the notification check)."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

IDENTIFIER = "io.github.tedorg6.clipmaker"


class Failed(Exception):
    pass


def wait_for(what: str, check, timeout: float = 30, every: float = 0.25):
    end = time.time() + timeout
    while time.time() < end:
        value = check()
        if value:
            return value
        time.sleep(every)
    raise Failed(f"waited {timeout:.0f} s for {what}")


class Run:
    def __init__(self, app: Path, shots: Path | None):
        self.app = app
        self.shots = shots
        self.tmp = Path(tempfile.mkdtemp(prefix="clipmaker-shell-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("CLIPMAKER_", "XDG_"))},
            "HOME": str(self.home),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "NO_AT_BRIDGE": "1",
        }
        if not Path("/dev/fuse").exists():
            self.env["APPIMAGE_EXTRACT_AND_RUN"] = "1"  # an AppImage can't mount itself here: it unpacks instead
        self.procs: list[subprocess.Popen] = []
        self.log_dir = self.home / ".local/share" / IDENTIFIER / "logs"
        self.shell: subprocess.Popen | None = None

    # --- the virtual screen and a session bus (for notifications and the tray) -----------------------
    def start_display(self):
        if not self.env.get("DISPLAY"):
            display = ":" + str(90 + os.getpid() % 9)
            xvfb = subprocess.Popen(["Xvfb", display, "-screen", "0", "1440x900x24"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.procs.append(xvfb)
            self.env["DISPLAY"] = display
            time.sleep(1)
        out = subprocess.run(["dbus-launch", "--sh-syntax"], env=self.env, capture_output=True, text=True).stdout
        for key in ("DBUS_SESSION_BUS_ADDRESS", "DBUS_SESSION_BUS_PID"):
            m = re.search(rf"{key}='?([^';]+)'?;", out)
            if m:
                self.env[key] = m.group(1)

    def stop_display(self):
        pid = self.env.get("DBUS_SESSION_BUS_PID")
        if pid:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except (ProcessLookupError, ValueError):
                pass
        for p in self.procs:
            p.terminate()

    # --- helpers ---------------------------------------------------------------------------------------
    def log(self) -> str:
        p = self.log_dir / "desktop.log"
        return p.read_text() if p.exists() else ""

    def backend_pids(self) -> list[int]:
        return [int(m) for m in re.findall(r"started the back end \(pid (\d+)\)", self.log())]

    def ready_urls(self) -> list[str]:
        return re.findall(r"the back end is ready at (http://127\.0\.0\.1:\d+/)", self.log())

    def api(self, method: str, path: str, body: dict | None = None) -> dict:
        url = self.ready_urls()[-1].rstrip("/") + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def shot(self, name: str):
        if self.shots:
            self.shots.mkdir(parents=True, exist_ok=True)
            subprocess.run(["import", "-window", "root", str(self.shots / f"{name}.png")], env=self.env, check=False)

    def main_window(self) -> str:
        """The id of ClipMaker's window. xdotool's name search ignores case, and GTK also makes a hidden 10x10
        "leader" window named after the program (clipmaker), so match the title exactly and only real windows."""
        for wid in self.xdotool("search", "--name", "^ClipMaker$").splitlines():
            info = subprocess.run(["xwininfo", "-id", wid], env=self.env, capture_output=True, text=True).stdout
            if self.xdotool("getwindowname", wid) == "ClipMaker" and "Class: InputOutput" in info:
                return wid
        return ""

    def xdotool(self, *args: str) -> str:
        return subprocess.run(["xdotool", *args], env=self.env, capture_output=True, text=True).stdout.strip()

    def family(self) -> list[psutil.Process]:
        """The desktop app and everything it started (back end, worker, ffmpeg ...)."""
        try:
            root = psutil.Process(self.shell.pid)
            return [root, *root.children(recursive=True)]
        except psutil.NoSuchProcess:
            return []

    def launch(self, *args: str) -> subprocess.Popen:
        return subprocess.Popen([str(self.app), *args], env=self.env, stdout=subprocess.DEVNULL,
                                stderr=open(self.tmp / "shell-stderr.log", "ab"))

    # --- the checks ------------------------------------------------------------------------------------
    def run(self):
        # A finished project, so a screen with video can be opened (the notification below leads to it).
        made = subprocess.run([sys.executable, str(Path(__file__).with_name("make_sample_project.py")),
                               str(self.home / ".local" / "share" / "ClipMaker")], capture_output=True, text=True, timeout=600)
        assert made.returncode == 0, made.stderr[-2000:]
        self.sample = json.loads(made.stdout.strip().splitlines()[-1])["project"]
        self.start_display()
        t0 = time.time()
        self.shell = self.launch()
        wait_for("the back end to be ready", self.ready_urls, timeout=180)
        print(f"started and ready in {time.time() - t0:.1f} s")
        desk = wait_for("the desktop app to connect", lambda: (d := self.api("GET", "/api/desktop"))["connected"] and d,
                        timeout=15)
        assert desk["desktop"] is True and desk["autostart"] is False, desk
        assert desk["data_dir"].startswith(str(self.home)), desk["data_dir"]
        health = self.api("GET", "/api/health")
        items = {i["id"]: i for i in health["items"]}
        for tool in ("ffmpeg", "deno", "ytdlp"):  # they come with the app
            assert items[tool]["ok"], items[tool]
        assert "came with ClipMaker" in items["ffmpeg"]["message"], items["ffmpeg"]
        missing = [i["id"] for i in health["items"] if not (i["ok"] or i.get("optional"))]
        print(f"setup check: ffmpeg {items['ffmpeg']['message']}; still to download: {missing or 'nothing'}")
        time.sleep(3)  # let the page draw
        self.shot("1-window")
        self.check_window_title()
        self.check_autostart()
        self.check_second_start()
        self.check_folder_picker()
        self.check_notification(desk["data_dir"])
        self.check_download()
        self.check_crash_restart()
        self.check_quit()

    def check_window_title(self):
        wid = wait_for("the window", self.main_window, timeout=10)
        print("window:", wid, self.xdotool("getwindowname", wid))

    def check_autostart(self):
        entry_dir = self.home / ".config/autostart"
        self.api("PUT", "/api/desktop/autostart", {"enabled": True})
        wait_for("start at login to switch on", lambda: self.api("GET", "/api/desktop")["autostart"] is True, timeout=10)
        entries = list(entry_dir.glob("*.desktop"))
        assert len(entries) == 1, entries
        text = entries[0].read_text()
        assert "--autostart" in text, text
        print(f"start at login on: {entries[0].name} runs {re.search(r'Exec=(.*)', text).group(1)}")
        self.api("PUT", "/api/desktop/autostart", {"enabled": False})
        wait_for("start at login to switch off", lambda: self.api("GET", "/api/desktop")["autostart"] is False, timeout=10)
        assert not list(entry_dir.glob("*.desktop")), list(entry_dir.glob("*.desktop"))
        print("start at login off: entry removed")

    def check_second_start(self):
        before = self.backend_pids()
        second = self.launch()
        code = second.wait(timeout=20)
        assert code == 0, code
        assert self.shell.poll() is None, "the first one stopped"
        assert self.backend_pids() == before, "a second back end was started"
        print("second start: it only brought the first to the front, and stopped")

    def check_folder_picker(self):
        pick = self.api("POST", "/api/desktop/pick-folder", {"purpose": "data_folder"})
        dialog = wait_for("the folder picker", lambda: self.xdotool("search", "--name", "Choose where ClipMaker keeps its data"),
                          timeout=15)
        time.sleep(1)
        self.shot("2-folder-picker")
        self.xdotool("windowfocus", "--sync", dialog.splitlines()[0])
        self.xdotool("key", "--clearmodifiers", "Escape")
        result = wait_for("the cancelled pick to come back",
                          lambda: (r := self.api("GET", f"/api/desktop/pick-folder/{pick['id']}"))["done"] and r, timeout=15)
        assert result["path"] is None, result
        print("folder picker: opened with its title, and cancelling came back as no folder")

    def check_notification(self, data_dir: str):
        """A notification while the window is away appears; clicking it brings the window back on its screen."""
        if not shutil.which("dunst"):
            print("notifications: skipped (no notification server here)")
            return
        dunst_out = open(self.tmp / "dunst.log", "wb")
        dunst = subprocess.Popen(["dunst"], env=self.env, stdout=dunst_out, stderr=subprocess.STDOUT)
        self.procs.append(dunst)
        owner = lambda: subprocess.run(
            ["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
             "org.freedesktop.DBus.GetNameOwner", "string:org.freedesktop.Notifications"],
            env=self.env, capture_output=True, text=True)
        wait_for("dunst to take the notifications' name", lambda: owner().returncode == 0 or dunst.poll() is not None,
                 timeout=10)
        time.sleep(0.5)
        wid = self.main_window()
        # Send it to the background as clicking into another app would: move the pointer off it and the keyboard
        # focus away (there's no window manager here to do either), then hide it.
        info = subprocess.run(["xwininfo", "-root"], env=self.env, capture_output=True, text=True).stdout
        self.xdotool("mousemove", "--sync", "0", "0")
        self.xdotool("windowfocus", "--sync", info.split("Window id: ")[1].split()[0])
        self.xdotool("windowunmap", "--sync", wid)
        time.sleep(1)
        with sqlite3.connect(Path(data_dir) / "clipmaker.db") as conn:
            conn.execute("INSERT INTO notifications(kind, title, body, link, created_at) VALUES(?, ?, ?, ?, ?)",
                         ("test", "Your clips are ready", "2 clips from “sample talk”", f"/project/{self.sample}", time.time()))
        ctl = lambda *a: subprocess.run(["dunstctl", *a], env=self.env, capture_output=True, text=True).stdout.strip()
        def shown() -> bool:
            n = ctl("count", "displayed")
            if n.isdigit():
                return n != "0"
            # dunst before 1.9 (Ubuntu 22.04's) can't count them: look for the window it shows them in instead.
            return bool(subprocess.run(["xdotool", "search", "--onlyvisible", "--class", "Dunst"], env=self.env,
                                       capture_output=True, text=True).stdout.strip())

        try:
            wait_for("the notification to appear", shown, timeout=15)
        except Failed:
            dunst_out.flush()
            found = owner()
            who = found.stdout.split()[-1].strip('"') if found.returncode == 0 else found.stderr.strip()
            pid = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus",
                                  "/org/freedesktop/DBus", "org.freedesktop.DBus.GetConnectionUnixProcessID",
                                  f"string:{who}"], env=self.env, capture_output=True, text=True).stdout.split()
            print(f"dunst: {'running' if dunst.poll() is None else f'stopped with {dunst.returncode}'} (pid {dunst.pid});"
                  f" the notifications' name belongs to {who}, pid {pid[-1] if pid else '?'}")
            print(f"dunstctl: displayed {ctl('count', 'displayed')!r}, waiting {ctl('count', 'waiting')!r},"
                  f" history {ctl('count', 'history')!r}, paused {ctl('is-paused')!r}")
            print("dunst's output:", (self.tmp / "dunst.log").read_text(errors="replace")[-2000:] or "(none)")
            raise
        time.sleep(1)
        self.shot("3-notification")
        ctl("action", "0")  # what clicking it does
        wait_for("the window to come back", lambda: "IsViewable" in subprocess.run(
            ["xwininfo", "-id", wid], env=self.env, capture_output=True, text=True).stdout, timeout=10)
        # It opened the project, whose clips are videos: the part of the window that draws pages (and plays them)
        # must still be running. Without its video plug-ins it stopped, and the window stayed blank.
        time.sleep(5)
        self.shot("4-after-click")
        assert "page stopped" not in self.log(), self.log()
        drawing = [p for p in self.family() if p.name().startswith("WebKitWebProces")]  # names are cut to 15 letters
        assert drawing, f"the window's page stopped: {[p.name() for p in self.family()]}"
        dunst.terminate()
        print("notification: shown while the window was away; clicking it brought the window back, on the project "
              "and its clips")

    def check_download(self):
        """Download all, on the sample project the notification opened: the file lands in the Downloads folder.
        This home has no XDG user folders (as on some systems), so that's ~/Downloads, which doesn't exist yet."""
        downloads = self.home / "Downloads"
        assert not downloads.exists()
        wid = self.main_window()
        x, y = map(int, re.search(r"Position: (\d+),(\d+)", self.xdotool("getwindowgeometry", wid)).groups())
        # The sample project's page always looks the same: "Download all" sits under its title.
        self.xdotool("mousemove", "--sync", str(x + 158), str(y + 201))
        self.xdotool("click", "1")
        done = lambda: [f for f in downloads.glob("*") if f.suffix in (".zip", ".mp4") and f.stat().st_size > 10_000]
        try:
            files = wait_for("the download", done, timeout=30)
        except Failed:
            self.shot("download-failed")
            raise
        assert "didn't finish" not in self.log()
        print(f"download: Download all saved {files[0].name} ({files[0].stat().st_size // 1024} KB) in ~/Downloads")

    def check_crash_restart(self):
        first = self.backend_pids()[-1]
        os.kill(first, signal.SIGKILL)
        wait_for("a new back end", lambda: len(self.backend_pids()) == 2, timeout=30)
        wait_for("the new back end to be ready", lambda: len(self.ready_urls()) == 2, timeout=180)
        print(f"crash: the back end (pid {first}) was started again (pid {self.backend_pids()[-1]})")
        time.sleep(2)
        os.kill(self.backend_pids()[-1], signal.SIGKILL)
        wait_for("the second crash to be noticed", lambda: self.log().count("stopped by itself") == 2, timeout=30)
        time.sleep(3)
        assert len(self.backend_pids()) == 2, "it was started a third time"
        self.shot("5-stopped-twice")
        print("second crash: not started again; the window explains it")
        # No orphans from the two crashed back ends (their workers stop when the back end's pipe closes).
        time.sleep(2)
        strays = [p for p in psutil.process_iter(["cmdline", "environ"])
                  if "backend.worker" in " ".join(p.info["cmdline"] or []) and (p.info["environ"] or {}).get("HOME") == str(self.home)]
        assert not strays, [p.pid for p in strays]
        # Try again, with the keyboard: the button has the focus.
        wid = self.main_window()
        self.xdotool("windowfocus", "--sync", wid)
        self.xdotool("key", "--clearmodifiers", "Return")
        wait_for("Try again to start it", lambda: len(self.ready_urls()) == 3, timeout=180)
        print("Try again: started and ready again")

    def check_quit(self):
        family = self.family()
        names = sorted({p.name() for p in family})
        t0 = time.time()
        code = self.launch("--quit").wait(timeout=20)
        assert code == 0, code
        self.shell.wait(timeout=30)
        gone, alive = psutil.wait_procs(family, timeout=20)
        assert not alive, [p.pid for p in alive]
        print(f"quit: everything stopped in {time.time() - t0:.1f} s ({', '.join(names)})")
        assert "the back end stopped" in self.log(), self.log()[-500:]
        tracebacks = [p for p in self.log_dir.glob("*.log") if "Traceback" in p.read_text(errors="replace")]
        assert not tracebacks, tracebacks

    def cleanup(self, keep: bool):
        if self.shell and self.shell.poll() is None:
            for p in self.family():
                try:
                    p.kill()
                except psutil.NoSuchProcess:
                    pass
        self.stop_display()
        # The folder picker's file portal (started by the test's own D-Bus session) mounts ~/.cache/doc and can
        # outlive it: unmount before removing the folder.
        with open("/proc/mounts") as mounts:
            inside = [line.split()[1] for line in mounts if line.split()[1].startswith(str(self.tmp) + "/")]
        for point in inside:
            subprocess.run(["fusermount", "-u", "-z", point], capture_output=True)
        if not keep:
            shutil.rmtree(self.tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("app", type=Path)
    ap.add_argument("--shots", type=Path)
    args = ap.parse_args()
    run = Run(args.app.resolve(), args.shots)
    ok = False
    try:
        run.run()
        ok = True
        print("desktop app test passed")
    except (Failed, AssertionError) as exc:
        print(f"FAILED: {exc}")
        print("--- desktop.log ---\n" + run.log()[-3000:])
    finally:
        run.cleanup(keep=not ok)
        if not ok:
            print(f"kept {run.tmp} for a look")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
