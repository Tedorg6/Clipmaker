"""Store the Anthropic API key in the system keychain, or a private file if there is none.

The key is never logged and never sent back to the browser.
"""

from __future__ import annotations

import os
import stat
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
