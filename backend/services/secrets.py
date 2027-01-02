"""Store secrets in the system keychain, or a private file if there is none: the Anthropic API key, and the
tokens and app secrets of connected accounts (brief section 7.2).

Secrets are never logged, never written to the database and never sent back to the browser or to Claude.
"""

from __future__ import annotations

import json
import os
import re
import stat
import threading
from pathlib import Path

from backend import config

SERVICE = "ClipMaker"
ACCOUNT = "anthropic_api_key"


def _key_file() -> Path:
    return config.DATA_DIR / ".api_key"


def _keyring():
    if os.environ.get("CLIPMAKER_NO_KEYRING") == "1":
        return None
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return None
    try:
        backend = keyring.get_keyring()
    except Exception:
        return None
    name = type(backend).__name__.lower()
    if isinstance(backend, fail.Keyring) or "fail" in name or "null" in name:
        return None
    if "chainer" in name and not getattr(backend, "backends", None):
        return None
    return keyring


def storage_kind() -> str:
    return "keychain" if _keyring() is not None else "file"


def get_api_key() -> str | None:
    env = os.environ.get("ANTHROPIC_API_KEY")
    kr = _keyring()
    if kr is not None:
        try:
            value = kr.get_password(SERVICE, ACCOUNT)
            if value:
                return value
        except Exception:
            pass
    path = _key_file()
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    return env or None


def set_api_key(key: str) -> str:
    key = key.strip()
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(SERVICE, ACCOUNT, key)
            _key_file().unlink(missing_ok=True)
            return "keychain"
        except Exception:
            pass
    path = _key_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Create with owner-only permissions before writing the secret.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return "file"


def delete_api_key() -> None:
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, ACCOUNT)
        except Exception:
            pass
    _key_file().unlink(missing_ok=True)


def has_api_key() -> bool:
    return bool(get_api_key())


# --- named secrets (accounts) -------------------------------------------------------------------------------------
# One keychain entry per secret, named like "youtube.refresh_token": small entries fit every keychain (Windows
# Credential Manager holds at most 2,560 bytes each). Without a keychain they go in one owner-only file.

_NAME = re.compile(r"[a-z0-9_.:-]{1,80}")
_file_lock = threading.Lock()


def _secrets_file() -> Path:
    return config.DATA_DIR / ".secrets.json"


def _check(name: str) -> None:
    if not _NAME.fullmatch(name):
        raise ValueError("a secret's name is a few lowercase letters, digits and dots")


def _read_file() -> dict[str, str]:
    path = _secrets_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}


def _write_file(data: dict[str, str]) -> None:
    path = _secrets_file()
    if not data:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.unlink(missing_ok=True)
    # Created with owner-only permissions before anything is written, then swapped in whole.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def get(name: str) -> str | None:
    _check(name)
    kr = _keyring()
    if kr is not None:
        try:
            value = kr.get_password(SERVICE, name)
            if value:
                return value
        except Exception:
            pass
    with _file_lock:
        return _read_file().get(name) or None


def put(name: str, value: str) -> str:
    """Keep a secret; returns where it went ("keychain" or "file")."""
    _check(name)
    if not value:
        delete(name)
        return storage_kind()
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(SERVICE, name, value)
            with _file_lock:
                data = _read_file()
                if data.pop(name, None) is not None:
                    _write_file(data)
            return "keychain"
        except Exception:
            pass
    with _file_lock:
        data = _read_file()
        data[name] = value
        _write_file(data)
    return "file"


def delete(name: str) -> None:
    _check(name)
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:
            pass
    with _file_lock:
        data = _read_file()
        if data.pop(name, None) is not None:
            _write_file(data)


def has(name: str) -> bool:
    return bool(get(name))
