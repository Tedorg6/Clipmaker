"""Signing in through the browser (brief section 7.2): the installed-app OAuth flow with PKCE and a loopback redirect.

ClipMaker opens a one-time listener on 127.0.0.1 with a random port, sends the browser to the platform's consent
page, and waits for the platform to send the browser back with a code. The listener answers only that one address
and the random `state` it made; it stops as soon as it has the code, when the user cancels, or after 10 minutes.
The code is then swapped for tokens using the PKCE verifier, which never leaves this computer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import http.server
import logging
import secrets as pysecrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from urllib.parse import parse_qs, urlsplit

from backend import config

log = logging.getLogger(__name__)

WAIT = 600.0  # seconds the listener waits for the browser to come back


def new_verifier() -> str:
    """A PKCE code verifier: 64 characters from the unreserved set (RFC 7636 allows 43 to 128)."""
    return pysecrets.token_urlsafe(48)[:64]


def challenge_s256(verifier: str) -> str:
    """The standard PKCE challenge: base64url(SHA-256), without padding (Google)."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def challenge_hex(verifier: str) -> str:
    """TikTok's desktop challenge: the SHA-256 written as hex (TikTok's documented, non-standard form)."""
    return hashlib.sha256(verifier.encode("ascii")).hexdigest()


@dataclass
class Flow:
    platform: str
    state: str
    verifier: str
    redirect_uri: str
    auth_url: str = ""
    status: str = "waiting"  # waiting, finishing, done, failed, cancelled, expired
    message: str = ""
    started: float = field(default_factory=time.time)
    server: Optional[http.server.HTTPServer] = None

    @property
    def expires_at(self) -> float:
        return self.started + WAIT


_flows: dict[str, Flow] = {}
_lock = threading.Lock()

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font:18px/1.5 system-ui,sans-serif;background:#15171c;color:#f3efe6;display:grid;place-items:center;
min-height:100vh;margin:0}}main{{max-width:32rem;padding:2rem}}h1{{font-size:1.5rem}}</style></head>
<body><main><h1>{title}</h1><p>{body}</p></main></body></html>"""


def _page(title: str, body: str) -> bytes:
    return PAGE.format(title=html.escape(title, quote=False), body=html.escape(body, quote=False)).encode("utf-8")


def start(platform: str, *, path: str, build_url: Callable[[str, str, str], str],
          finish: Callable[[str, str, str], str], port: int = 0) -> Flow:
    """Open the listener and return the flow. `build_url(redirect_uri, state, verifier)` makes the consent page's
    address; `finish(code, redirect_uri, verifier)` swaps the code for tokens and returns the account's name, or
    raises with a friendly message."""
    cancel(platform)
    state = pysecrets.token_urlsafe(32)
    verifier = new_verifier()
    holder: dict[str, Flow] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # the address holds the code: never log it
            pass

        def _send(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 (the standard library's name)
            flow = holder.get("flow")
            parts = urlsplit(self.path)
            if flow is None or parts.path != path:
                self._send(404, _page("Not found", "This address is only for signing in to ClipMaker."))
                return
            query = parse_qs(parts.query)
            got_state = (query.get("state") or [""])[0]
            if not hmac.compare_digest(got_state.encode(), flow.state.encode()):
                self._send(400, _page("This sign-in doesn't match", "Start signing in again from ClipMaker."))
                return
            if flow.status != "waiting":
                self._send(409, _page("Already done", "You can close this tab and go back to ClipMaker."))
                return
            error = (query.get("error") or [""])[0]
            code = (query.get("code") or [""])[0].removesuffix("#_")
            if error or not code:
                denied = error in ("access_denied", "user_denied", "denied")
                flow.status = "failed"
                flow.message = ("You didn't allow access, so nothing was connected." if denied else
                                "The platform didn't finish signing in" + (f" ({error[:80]})." if error else "."))
                self._send(200, _page("Not connected", flow.message + " You can close this tab."))
                _stop_later(flow)
                return
            flow.status = "finishing"
            try:
                name = finish(code, flow.redirect_uri, flow.verifier)
            except Exception as exc:  # shown to the user; the friendly message never holds a token
                flow.status = "failed"
                flow.message = getattr(getattr(exc, "friendly", None), "message", "") or "Signing in didn't work."
                if not getattr(exc, "friendly", None):
                    log.exception("finishing a sign-in failed")
                self._send(200, _page("Not connected", flow.message + " Go back to ClipMaker to try again."))
            else:
                flow.status = "done"
                flow.message = f"Connected as {name}." if name else "Connected."
                self._send(200, _page("Connected", flow.message + " You can close this tab and go back to ClipMaker."))
            _stop_later(flow)

    server = http.server.HTTPServer((config.HOST, port), Handler)
    server.timeout = 1
    redirect_uri = f"http://{config.HOST}:{server.server_address[1]}{path if path != '/' else ''}"
    flow = Flow(platform=platform, state=state, verifier=verifier, redirect_uri=redirect_uri, server=server)
    flow.auth_url = build_url(redirect_uri, state, verifier)
    holder["flow"] = flow
    with _lock:
        _flows[platform] = flow

    def serve() -> None:
        try:
            while flow.server is not None and flow.status in ("waiting", "finishing"):
                if time.time() > flow.expires_at and flow.status == "waiting":
                    flow.status = "expired"
                    flow.message = "Signing in took more than 10 minutes. Start again."
                    break
                server.handle_request()
        finally:
            server.server_close()
            flow.server = None

    threading.Thread(target=serve, name=f"signin-{platform}", daemon=True).start()
    return flow


def _stop_later(flow: Flow) -> None:
    flow.server = None  # the serving loop ends after this request


def get(platform: str) -> Optional[Flow]:
    with _lock:
        return _flows.get(platform)


def cancel(platform: str) -> None:
    with _lock:
        flow = _flows.pop(platform, None)
    if flow and flow.status in ("waiting", "finishing"):
        flow.status = "cancelled"
        flow.message = "Signing in was cancelled."
        flow.server = None


def forget(platform: str) -> None:
    with _lock:
        _flows.pop(platform, None)
