"""What every platform connection shares: the account records, the tokens in the keychain, calling a platform, and
keeping tokens fresh (brief section 7).

Tokens and app secrets are only ever in the system keychain (services/secrets.py), read here when a call needs them
and never returned to the browser, logged, written to the database or shown to Claude. Errors from a platform are
turned into plain words here without the request's address, which can hold a token.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import httpx

from backend import config, db
from backend.errors import ClipMakerError
from backend.services import notify, secrets

log = logging.getLogger(__name__)

PLATFORMS = ("youtube", "instagram", "facebook", "tiktok")
DAY = 86400.0
REFRESH_AHEAD = 300.0  # an access token is refreshed when it has less than 5 minutes left
WARN_AHEAD = 7 * DAY  # brief section 7.3: warn a week ahead of anything that can't be refreshed automatically
HEALTH_EVERY = 30 * 60.0

# The tests point every platform at a fake one on this computer (tests/fake_platforms.py). Only the test runs set it.
TEST_BASE_ENV = "CLIPMAKER_TEST_PLATFORMS"


def test_base() -> str:
    return os.environ.get(TEST_BASE_ENV, "").rstrip("/")


def endpoint(url: str) -> str:
    """A platform address, or, in the tests, the same address on the fake platform server."""
    base = test_base()
    if not base:
        return url
    parts = urlsplit(url)
    return f"{base}/{parts.netloc}{parts.path}" + (f"?{parts.query}" if parts.query else "")


class AccountError(ClipMakerError):
    """A platform said no or couldn't be reached. `reconnect` means the sign-in itself no longer works."""

    def __init__(self, code: str, message: str, reconnect: bool = False, details: str = ""):
        super().__init__(code, details, message)
        self.reconnect = reconnect


@dataclass
class Tokens:
    access_token: str
    refresh_token: Optional[str] = None
    access_expires_in: Optional[float] = None  # seconds; None: doesn't expire or not known
    refresh_expires_in: Optional[float] = None
    scopes: Optional[list[str]] = None  # None: the platform didn't say
    estimated: bool = False  # the expiry is a guess (a pasted Instagram token) until the first refresh


@dataclass
class Identity:
    account_id: str
    name: str
    kind: str = ""  # account type, in plain words
    problem: str = ""  # the account can't be used as it is (not a professional account, no channel)


@dataclass
class Check:
    id: str
    label: str
    state: str  # ok, warn, fail, info
    detail: str


@dataclass
class Step:
    id: str
    text: str
    links: list[tuple[str, str]] = field(default_factory=list)  # (label, official developer site address)


# --- calling a platform -----------------------------------------------------------------------------------------

def client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(30.0, connect=10.0),
        headers={"User-Agent": f"ClipMaker/{config.APP_VERSION}"},
        follow_redirects=False,
        trust_env=not test_base(),  # the fake platforms are on this computer: never through a proxy
    )


def call(method: str, url: str, *, what: str, auth_error: Callable[[httpx.Response, Any], bool] | None = None,
         **kwargs) -> Any:
    """Call a platform and return its JSON answer. `what` names the platform in messages ("YouTube").

    A refused token (401, or what `auth_error` recognises) raises AccountError with reconnect=True; other refusals
    say what the platform said, without the address or anything sent."""
    try:
        with client() as c:
            resp = c.request(method, endpoint(url), **kwargs)
    except httpx.TimeoutException:
        raise AccountError("platform_unreachable", f"{what} didn't answer in time. Try again in a minute.") from None
    except httpx.HTTPError:
        raise AccountError("platform_unreachable", f"Couldn't reach {what}. Check your internet connection.") from None
    try:
        data = resp.json() if resp.content else {}
    except ValueError:
        data = {}
    if resp.status_code >= 400 or (auth_error and auth_error(resp, data)):
        said = platform_said(data)
        if resp.status_code == 401 or (auth_error and auth_error(resp, data)):
            raise AccountError("platform_refused", f"{what} no longer accepts ClipMaker's sign-in."
                               + (f" It said: {said}" if said else ""), reconnect=True, details=said)
        if resp.status_code == 429:
            raise AccountError("platform_refused", f"{what} says ClipMaker is asking too often. Try again later.",
                               details=said)
        raise AccountError("platform_refused", f"{what} said no" + (f": {said}" if said else f" (error {resp.status_code})."),
                           details=said)
    return data


def platform_said(data: Any) -> str:
    """The platform's own explanation from an error answer, shortened, never including tokens."""
    from backend.logsetup import redact

    if not isinstance(data, dict):
        return ""
    err = data.get("error")
    text = ""
    if isinstance(err, dict):
        text = str(err.get("message") or err.get("error_user_msg") or err.get("status") or err.get("code") or "")
    elif isinstance(err, str):
        text = str(data.get("error_description") or err)
    elif isinstance(data.get("error_message"), str):
        text = data["error_message"]
    text = redact(" ".join(text.split()))
    return text[:300]


def scopes_from(value: Any, sep: str = " ") -> Optional[list[str]]:
    if isinstance(value, list):
        return sorted({str(v) for v in value if v})
    if isinstance(value, str) and value.strip():
        return sorted({s for s in value.replace(",", " ").split() if s}) if sep == " " else sorted({s for s in value.split(sep) if s})
    return None


# --- records ----------------------------------------------------------------------------------------------------

def record(platform: str) -> dict:
    with db.db() as conn:
        row = conn.execute("SELECT * FROM accounts WHERE platform=?", (platform,)).fetchone()
    if row is None:
        return {"platform": platform, "client_id": "", "status": "off", "account_id": "", "account_name": "",
                "account_type": "", "scopes": [], "access_expires_at": None, "refresh_expires_at": None,
                "expiry_estimated": 0, "token_made_at": None, "connected_at": None, "last_refresh_at": None,
                "last_check_at": None, "last_check": None, "problem": "", "problem_notified": 0,
                "expiry_warned_at": None, "autopilot_paused": 0, "steps": []}
    rec = dict(row)
    rec["scopes"] = json.loads(rec["scopes"] or "[]")
    rec["steps"] = json.loads(rec["steps"] or "[]")
    rec["last_check"] = json.loads(rec["last_check"]) if rec["last_check"] else None
    return rec


_COLUMNS = {"client_id", "status", "account_id", "account_name", "account_type", "scopes", "access_expires_at",
            "refresh_expires_at", "expiry_estimated", "token_made_at", "connected_at", "last_refresh_at",
            "last_check_at", "last_check", "problem", "problem_notified", "expiry_warned_at", "autopilot_paused", "steps"}
_lock = threading.RLock()


def save(platform: str, **fields: Any) -> dict:
    assert platform in PLATFORMS and set(fields) <= _COLUMNS, fields
    for key in ("scopes", "steps", "last_check"):
        if key in fields and fields[key] is not None and not isinstance(fields[key], str):
            fields[key] = json.dumps(fields[key])
    with _lock, db.db() as conn:
        conn.execute("INSERT OR IGNORE INTO accounts(platform) VALUES(?)", (platform,))
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE accounts SET {sets} WHERE platform=?", (*fields.values(), platform))
    return record(platform)


# --- secrets ------------------------------------------------------------------------------------------------------

def secret_name(platform: str, part: str) -> str:
    return f"{platform}.{part}"


def get_secret(platform: str, part: str) -> Optional[str]:
    return secrets.get(secret_name(platform, part))


def put_secret(platform: str, part: str, value: Optional[str]) -> None:
    if value:
        secrets.put(secret_name(platform, part), value)
    else:
        secrets.delete(secret_name(platform, part))


TOKEN_PARTS = ("access_token", "refresh_token", "user_token")


def forget_tokens(platform: str) -> None:
    for part in TOKEN_PARTS:
        put_secret(platform, part, None)


def store_tokens(platform: str, tokens: Tokens, *, refreshed: bool = False) -> dict:
    now = db.now()
    put_secret(platform, "access_token", tokens.access_token)
    if tokens.refresh_token:
        put_secret(platform, "refresh_token", tokens.refresh_token)  # refresh tokens can rotate (TikTok)
    fields: dict[str, Any] = {
        "access_expires_at": now + tokens.access_expires_in if tokens.access_expires_in else None,
        "expiry_estimated": int(tokens.estimated),
        "token_made_at": now,
    }
    if tokens.refresh_expires_in:
        fields["refresh_expires_at"] = now + tokens.refresh_expires_in
    elif not refreshed:
        fields["refresh_expires_at"] = None
    if tokens.scopes is not None:
        fields["scopes"] = tokens.scopes
    if refreshed:
        fields["last_refresh_at"] = now
    return save(platform, **fields)


# --- health -------------------------------------------------------------------------------------------------------

def mark_reconnect(platform: str, message: str, name: str) -> None:
    """The sign-in no longer works: show Reconnect on the card, pause this platform's Autopilot and tell the user
    once (brief section 7.3)."""
    rec = record(platform)
    save(platform, status="reconnect", problem=message, autopilot_paused=1)
    if not rec["problem_notified"] or rec["status"] != "reconnect":
        notify.add("account", f"Reconnect {name}", message, "/accounts")
        save(platform, problem_notified=1)
    log.warning("%s needs reconnecting: %s", platform, message)


def clear_problem(platform: str) -> None:
    save(platform, status="connected", problem="", problem_notified=0)


@dataclass
class Health:
    state: str  # ok, expiring, reconnect, off
    text: str


def health(rec: dict, refreshable: bool, lifetime_text: Callable[[dict], str]) -> Health:
    if rec["status"] == "off":
        return Health("off", "Not connected.")
    if rec["status"] == "reconnect":
        return Health("reconnect", rec["problem"] or "The sign-in stopped working. Reconnect to carry on.")
    now = db.now()
    ends = _hard_end(rec, refreshable)
    if ends is not None and ends - now < WARN_AHEAD:
        return Health("expiring", f"The sign-in ends {when(ends)}. {lifetime_text(rec)}")
    return Health("ok", lifetime_text(rec))


def _hard_end(rec: dict, refreshable: bool) -> Optional[float]:
    """When the sign-in ends for good unless the user does something (None: it renews itself)."""
    if rec.get("refresh_expires_at"):
        return rec["refresh_expires_at"]
    if not refreshable and rec.get("access_expires_at"):
        return rec["access_expires_at"]
    return None


def when(ts: float) -> str:
    left = ts - db.now()
    if left <= 0:
        return "now"
    days = left / DAY
    if days < 1:
        hours = max(1, round(left / 3600))
        return f"in {hours} hour{'s' if hours != 1 else ''}"
    date = time.strftime("%d %B %Y", time.localtime(ts)).lstrip("0")
    return f"on {date} (in {round(days)} day{'s' if round(days) != 1 else ''})"


class Stopper:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.thread: Optional[threading.Thread] = None


_health = Stopper()


def start_health(tick: Callable[[], None], first_after: float = 20.0) -> None:
    """Check every connected account now and then (in the server process, so it works while the app is open)."""
    if _health.thread and _health.thread.is_alive():
        return
    _health.event.clear()

    def loop() -> None:
        if _health.event.wait(first_after):
            return
        while True:
            try:
                tick()
            except Exception:
                log.exception("checking the connected accounts failed")
            if _health.event.wait(HEALTH_EVERY):
                return

    _health.thread = threading.Thread(target=loop, name="account-health", daemon=True)
    _health.thread.start()


def stop_health() -> None:
    _health.event.set()
