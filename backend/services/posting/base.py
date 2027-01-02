"""What every publisher shares: how a post is handed to one, what it hands back, and sending big files safely.

The one rule that matters most (brief section 16): an error that might mean the video went out is `Unclear`, never
a failure. Only an error that proves nothing was published (the platform refused before the step that publishes,
or it confirmed the upload isn't there) is `NotPosted`, and only then may the post be tried again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Optional
from urllib.parse import urlsplit

import httpx

from backend.services.accounts import core
from backend.services.accounts.core import AccountError


class NotPosted(Exception):
    """Certainly not published: safe to try again. `message` is in plain words; `reconnect` means the sign-in failed."""

    def __init__(self, message: str, reconnect: bool = False, code: str = "platform_refused"):
        super().__init__(message)
        self.message = message
        self.reconnect = reconnect
        self.code = code


class Unclear(Exception):
    """It may have been published. The platform must be asked before anything else is tried."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class Network(Exception):
    """The platform couldn't be reached, or didn't answer in time."""


@dataclass
class Outcome:
    state: str  # posted | uploaded_private | scheduled | sent_to_drafts | processing
    remote: dict = field(default_factory=dict)
    url: Optional[str] = None
    message: str = ""


@dataclass
class Job:
    post: dict
    file: Path
    title: str
    caption: str
    options: dict
    cover: Optional[Path]
    save_remote: Callable[[dict], None]  # kept at once, so a crash afterwards still knows what the platform made
    progress: Callable[[float], None] = lambda f: None


def not_posted(exc: AccountError) -> NotPosted:
    return NotPosted(exc.friendly.message, reconnect=exc.reconnect, code=exc.code)


def check_host(url: str, hosts: tuple[str, ...]) -> str:
    """An upload address a platform sent back is only used if it is https on one of that platform's own hosts,
    so a token is never sent anywhere else."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in hosts):
        raise NotPosted("The platform answered with an unexpected upload address, so ClipMaker stopped. Nothing was posted.")
    return url


def send(method: str, url: str, *, timeout: float = 60.0, **kwargs) -> httpx.Response:
    """One request to a platform. Raises Network when there is no answer; the caller decides what that means."""
    try:
        with core.client() as c:
            return c.request(method, core.endpoint(url), timeout=httpx.Timeout(timeout, connect=15.0), **kwargs)
    except httpx.HTTPError:
        raise Network() from None


def json_of(resp: httpx.Response, what: str, auth_error=None) -> dict:
    """The answer as JSON, or AccountError with the platform's own words (never the address or what was sent)."""
    try:
        data = resp.json() if resp.content else {}
    except ValueError:
        data = {}
    bad_token = resp.status_code == 401 or bool(auth_error and auth_error(resp, data))
    if resp.status_code >= 400 or bad_token:
        said = core.platform_said(data)
        if bad_token:
            raise AccountError("platform_refused", f"{what} no longer accepts ClipMaker's sign-in."
                               + (f" It said: {said}" if said else ""), reconnect=True, details=said)
        if resp.status_code == 429:
            raise AccountError("platform_refused", f"{what} says ClipMaker is asking too often. Try again later.", details=said)
        raise AccountError("platform_refused", f"{what} said no" + (f": {said}" if said else f" (error {resp.status_code})."),
                           details=said)
    return data if isinstance(data, dict) else {}


def chunks(path: Path, start: int, size: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(start)
        return f.read(size)


def stream(path: Path, progress: Callable[[float], None], piece: int = 1 << 20) -> Iterator[bytes]:
    total = max(1, path.stat().st_size)
    sent = 0
    with open(path, "rb") as f:
        while True:
            data = f.read(piece)
            if not data:
                return
            sent += len(data)
            progress(min(1.0, sent / total))
            yield data


class Publisher:
    """One platform's posting. Subclasses fill these in."""

    id = ""
    name = ""

    def route(self, rec: dict) -> tuple[str, str]:
        """How posting works here for this account: ("auto" | "private" | "drafts" | "manual", in plain words)."""
        raise NotImplementedError

    def publish(self, job: Job) -> Outcome:
        raise NotImplementedError

    def check(self, post: dict) -> Optional[Outcome]:
        """Did this post go out? An Outcome if it did, None if the platform can't tell yet, NotPosted if it didn't."""
        raise NotImplementedError

    def test_upload(self, path: Path) -> str:
        """Upload a short test video without publishing it (or privately), and say what happened."""
        raise NotPosted(f"{self.name} has no way to upload without posting.")
