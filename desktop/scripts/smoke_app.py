"""Installs the desktop app from its installer and checks it works, on Windows, macOS or Linux (made for CI):

    python desktop/scripts/smoke_app.py ClipMaker_0.3.0_x64-setup.exe     (Windows, per-user install)
    python desktop/scripts/smoke_app.py ClipMaker_0.3.0_aarch64.dmg       (macOS)
    python desktop/scripts/smoke_app.py ClipMaker_0.3.0_amd64.AppImage    (Linux; needs a display)
    python desktop/scripts/smoke_app.py ClipMaker_0.3.0_amd64.deb         (Linux; installs with sudo)

It checks that: the app installs; it opens and starts its back end; the back end knows the desktop app is there
(and which version); start at login switches on and off; a second start with --quit stops everything, leaving
nothing running; and, on Windows, uninstalling keeps the projects. The app runs with a throwaway home folder, so
it doesn't touch the computer's own ClipMaker (start at login on Windows is the exception: it's per user in the
registry, so it's switched off again at the end).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

APP_ID = "io.github.tedorg6.clipmaker"


def wait_for(what: str, check, timeout: float = 60, every: float = 0.5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(every)
    raise SystemExit(f"FAILED: waited {timeout:.0f} s for {what}")


def install(installer: Path, tmp: Path) -> tuple[Path, callable]:
    """Installs the app; returns the program to run and how to remove it again."""
    name = installer.name
    if name.endswith(".exe"):
        subprocess.run([str(installer), "/S"], check=True, timeout=600)  # per-user, so no admin rights
        base = Path(os.environ["LOCALAPPDATA"])
        app = base / "ClipMaker" / "clipmaker.exe"
        return app, lambda: subprocess.run([str(app.parent / "uninstall.exe"), "/S"], timeout=300)
    if name.endswith(".dmg"):
        mount = tmp / "mount"
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount), str(installer)],
                       check=True, capture_output=True, timeout=300)
        try:
            apps = tmp / "Applications"
            apps.mkdir()
            subprocess.run(["ditto", str(mount / "ClipMaker.app"), str(apps / "ClipMaker.app")], check=True, timeout=600)
        finally:
            subprocess.run(["hdiutil", "detach", str(mount)], capture_output=True, timeout=120)
        contents = apps / "ClipMaker.app" / "Contents"
        backend = contents / "Resources" / "backend" / "clipmaker-backend"
        listing = sorted(p.name for p in (contents / "Resources").iterdir())
        print(f"app bundle: Resources holds {listing[:12]}; the back end program is "
              f"{'there' if backend.is_file() else 'MISSING'}"
              f"{' and may run' if backend.is_file() and os.access(backend, os.X_OK) else ''}")
        if not backend.is_file() and (contents / "Resources" / "backend").is_dir():
            print("  backend/ holds", sorted(p.name for p in (contents / "Resources" / "backend").iterdir())[:12])
        return contents / "MacOS" / "clipmaker", lambda: None
    if name.endswith(".deb"):
        subprocess.run(["sudo", "dpkg", "-i", str(installer)], check=True, capture_output=True, timeout=600)
        return Path("/usr/bin/clipmaker"), lambda: subprocess.run(["sudo", "dpkg", "-r", "clip-maker"], capture_output=True)
    if name.endswith(".AppImage"):
        installer.chmod(0o755)
        return installer, lambda: None
    raise SystemExit(f"Don't know how to install {name}")


def isolated_env(home: Path) -> dict:
    env = dict(os.environ, HOME=str(home), CLIPMAKER_NO_BROWSER="1")
    if sys.platform == "win32":
        for key, sub in (("USERPROFILE", ""), ("APPDATA", "AppData/Roaming"), ("LOCALAPPDATA", "AppData/Local")):
            (home / sub).mkdir(parents=True, exist_ok=True)
            env[key] = str(home / sub)
    elif sys.platform.startswith("linux"):
        for key, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"), ("XDG_CACHE_HOME", ".cache")):
            (home / sub).mkdir(parents=True, exist_ok=True)
            env[key] = str(home / sub)
    return env


def get(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url), timeout=10) as r:
        return json.loads(r.read())


def put(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="PUT",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def autostart_entry(home: Path) -> str | None:
    """What the system would run at login, or None."""
    if sys.platform == "win32":
        r = subprocess.run(["reg", "query", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run", "/v", "ClipMaker"],
                           capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None
    if sys.platform == "darwin":
        f = home / "Library" / "LaunchAgents" / "ClipMaker.plist"
    else:
        f = home / ".config" / "autostart" / "ClipMaker.desktop"
    return f.read_text() if f.is_file() else None


def main() -> int:
    sys.stdout.reconfigure(errors="replace")  # a log line the console can't show mustn't hide the real failure
    installer = Path(sys.argv[1]).resolve()
    version = re.search(r"_(\d+\.\d+\.\d+)_", installer.name).group(1)
    # resolve(): Windows gives the temporary folder by its short name (RUNNER~1), the app reports the long one.
    tmp = Path(tempfile.mkdtemp(prefix="clipmaker-smoke-")).resolve()
    home = tmp / "home"
    home.mkdir()
    started = time.monotonic()
    app, uninstall = install(installer, tmp)
    assert app.is_file(), f"{app} isn't there after installing"
    print(f"installed: {app} ({time.monotonic() - started:.0f} s)")
    env = isolated_env(home)
    # Where the desktop app's own log goes: under the throwaway home, except on Windows, where the app finds its
    # folders through the system rather than the environment (so it's in the real profile there).
    log_roots = [home]
    if sys.platform == "win32":
        real = Path(os.environ["LOCALAPPDATA"]) / APP_ID
        shutil.rmtree(real / "logs", ignore_errors=True)  # a log from an earlier run mustn't count
        log_roots.append(real)

    t0 = time.monotonic()
    shell = subprocess.Popen([str(app)], env=env, stdout=subprocess.DEVNULL, stderr=open(tmp / "shell-stderr.log", "w"))
    ok = False
    try:
        def log_text() -> str:
            logs = [f for root in log_roots for f in root.rglob("desktop.log")]
            return logs[0].read_text(errors="replace") if logs else ""

        url = wait_for("the back end to be ready", lambda: (m := re.search(r"the back end is ready at (\S+)", log_text()))
                       and m.group(1), timeout=240)
        print(f"opened, back end ready at {url} in {time.monotonic() - t0:.1f} s")
        desk = wait_for("the desktop app to connect", lambda: (d := get(url + "api/desktop"))["connected"] and d, timeout=30)
        assert desk["desktop"] is True and desk["version"] == version, desk  # the back end inside
        assert f"ClipMaker {version} starting" in log_text(), log_text()  # the desktop app itself
        assert Path(desk["data_dir"]).is_relative_to(home), desk["data_dir"]  # the throwaway home, not the runner's
        print(f"connected: ClipMaker {desk['version']}, data in {desk['data_dir']}")
        family = [psutil.Process(shell.pid), *psutil.Process(shell.pid).children(recursive=True)]
        print("running:", sorted({p.name() for p in family}))

        put(url + "api/desktop/autostart", {"enabled": True})
        try:
            entry = wait_for("the start-at-login entry", lambda: autostart_entry(home), timeout=30)
        except SystemExit:
            print("the app says start at login is:", get(url + "api/desktop").get("autostart"))
            if sys.platform == "win32":
                for key in (r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                            r"HKLM\Software\Microsoft\Windows\CurrentVersion\Run"):
                    r = subprocess.run(["reg", "query", key], capture_output=True, text=True)
                    print(f"{key}:\n{r.stdout}{r.stderr}")
            raise
        assert "--autostart" in entry, entry
        if sys.platform == "win32":
            # For this user only, even though the test machine runs it as an administrator.
            machine = subprocess.run(["reg", "query", r"HKLM\Software\Microsoft\Windows\CurrentVersion\Run", "/v", "ClipMaker"],
                                     capture_output=True, text=True)
            assert machine.returncode != 0, f"start at login was set for every user:\n{machine.stdout}"
        put(url + "api/desktop/autostart", {"enabled": False})
        wait_for("the start-at-login entry to go", lambda: autostart_entry(home) is None, timeout=15)
        print("start at login: switched on (runs it with --autostart) and off again")

        family = [psutil.Process(shell.pid), *psutil.Process(shell.pid).children(recursive=True)]
        t1 = time.monotonic()
        code = subprocess.run([str(app), "--quit"], env=env, capture_output=True, timeout=60).returncode
        assert code == 0, f"--quit exited with {code}"
        gone, alive = psutil.wait_procs(family, timeout=40)
        assert not alive, f"still running: {[(p.pid, p.name()) for p in alive]}"
        print(f"quit: all {len(gone)} processes stopped in {time.monotonic() - t1:.1f} s")
        data_dir = Path(desk["data_dir"])
        assert (data_dir / "clipmaker.db").is_file()
        ok = True
    finally:
        if shell.poll() is None:
            for p in [psutil.Process(shell.pid), *psutil.Process(shell.pid).children(recursive=True)]:
                try:
                    p.kill()
                except psutil.NoSuchProcess:
                    pass
        if not ok:
            print("--- desktop.log ---")
            for f in [f for root in log_roots for f in root.rglob("*.log") if "EBWebView" not in f.parts]:
                print(f"== {f}\n{f.read_text(errors='replace')[-3000:]}")
            print((tmp / "shell-stderr.log").read_text(errors="replace")[-3000:])
        if autostart_entry(home) is not None and sys.platform == "win32":
            subprocess.run(["reg", "delete", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run", "/v", "ClipMaker", "/f"],
                           capture_output=True)
        if not ok:
            try:
                uninstall()  # don't leave a failed try installed
            except Exception as e:  # the failure above is the one to report
                print(f"(uninstalling after the failure didn't work either: {e})")

    uninstall()
    if sys.platform == "win32":
        wait_for("the uninstaller to remove the program", lambda: not app.exists(), timeout=120)
        assert (data_dir / "clipmaker.db").is_file(), "uninstalling removed the projects"
        print("uninstalled: the program is gone; the data, kept in its own folder, is still there")
    shutil.rmtree(tmp, ignore_errors=True)
    print("desktop app smoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
