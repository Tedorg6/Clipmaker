"""The link between the app and the desktop app around it (desktop/src-tauri).

The desktop app starts us with a secret (CLIPMAKER_SHELL_TOKEN). Every couple of seconds it asks for work
(GET /api/desktop/shell/poll, with the secret) and tells us its state (POST /api/desktop/shell/report). The
page never talks to the desktop app: it asks us, and we pass the request on. So the page has no way to reach
the operating system that the browser version doesn't also have.

Nothing here is saved: the desktop app reports its state again after a restart. Notifications are kept in the
database instead (services/notify.py).
"""

from __future__ import annotations

import hmac
import itertools
import os
import threading
import time
from typing import Any, Optional

from backend import config

_lock = threading.Lock()
_ids = itertools.count(1)
_commands: list[dict] = []
_picks: dict[int, Optional[str]] = {}  # folder picker requests: id -> chosen folder ("" if cancelled)
_state: dict[str, Any] = {
    "last_seen": 0.0,
    "autostart": None,  # True/False once the desktop app has said
    # idle | checking | none | available | downloading | installing | error | off (+ version, notes, progress, error)
    "update": {"state": "idle"},
    "shell_version": None,
    "focused": None,
}

COMMANDS = {"set_autostart", "check_update", "install_update", "pick_folder", "restart"}
UPDATE_STATES = {"idle", "checking", "none", "available", "downloading", "installing", "error", "off"}


def token() -> str:
    return os.environ.get("CLIPMAKER_SHELL_TOKEN", "")


def enabled() -> bool:
    """True when a desktop app started us (and so can show notifications, start at login, update ...)."""
    return config.DESKTOP and len(token()) >= 32


def token_ok(given: str | None) -> bool:
    return enabled() and hmac.compare_digest((given or "").encode(), token().encode())


def connected() -> bool:
    return time.time() - _state["last_seen"] < 15


def queue(kind: str, **args) -> int:
    if kind not in COMMANDS:
        raise ValueError(kind)
    with _lock:
        cid = next(_ids)
        # Only the newest of some requests matters (switching start-at-login on and off quickly, say).
        if kind in ("set_autostart", "check_update", "restart"):
            _commands[:] = [c for c in _commands if c["type"] != kind]
        _commands.append({"id": cid, "type": kind, **args})
        if kind == "pick_folder":
            _picks[cid] = None
        if kind == "check_update":
            _state["update"] = {**_state["update"], "state": "checking"}
    return cid


def take_commands() -> list[dict]:
    with _lock:
        out, _commands[:] = list(_commands), []
        _state["last_seen"] = time.time()
    return out


def report(data: dict) -> None:
    with _lock:
        _state["last_seen"] = time.time()
        if isinstance(data.get("autostart"), bool):
            _state["autostart"] = data["autostart"]
        if isinstance(data.get("focused"), bool):
            _state["focused"] = data["focused"]
        if isinstance(data.get("shell_version"), str):
            _state["shell_version"] = data["shell_version"][:40]
        upd = data.get("update")
        if isinstance(upd, dict) and upd.get("state") in UPDATE_STATES:
            progress = upd.get("progress")
            ok_number = isinstance(progress, (int, float)) and not isinstance(progress, bool)
            _state["update"] = {
                "state": upd["state"],
                "version": str(upd.get("version") or "")[:40] or None,
                "notes": str(upd.get("notes") or "")[:4000] or None,
                "progress": min(1.0, max(0.0, float(progress))) if ok_number else None,
                "error": str(upd.get("error") or "")[:500] or None,
            }
        pick = data.get("folder_pick")
        if isinstance(pick, dict) and isinstance(pick.get("id"), int) and pick["id"] in _picks:
            _picks[pick["id"]] = pick.get("path") if isinstance(pick.get("path"), str) else ""


def can_install() -> bool:
    """An update has been found (or its download failed and can be tried again)."""
    with _lock:
        upd = _state["update"]
        return upd["state"] == "available" or (upd["state"] == "error" and bool(upd.get("version")))


def pick_result(request_id: int) -> tuple[bool, Optional[str]]:
    """(done, folder): folder is None if the person cancelled."""
    with _lock:
        if request_id not in _picks:
            return True, None
        value = _picks[request_id]
        if value is None:
            return False, None
        del _picks[request_id]
        return True, value or None


def status() -> dict:
    with _lock:
        return {
            "desktop": enabled(),
            "connected": enabled() and connected(),
            "autostart": _state["autostart"],
            "update": dict(_state["update"]),
            "shell_version": _state["shell_version"],
        }


def reset_for_tests() -> None:
    with _lock:
        _commands.clear()
        _picks.clear()
        _state.update(last_seen=0.0, autostart=None, update={"state": "idle"}, shell_version=None, focused=None)
