"""Use ClipMaker from a phone on the home network (brief section 5.6).

Off by default. Turned on, a second server listens on this computer's home network address only (never on every
address, never on a public one) and serves the same app with stricter rules: the phone must be on a private
network address, pair once with a 6-digit PIN shown on the computer, and then carries a session cookie for 7 days.
It reaches only the simple parts of the app (PHONE_ROUTES); settings, keys, the computer's folders and deleting
projects stay on the computer. Turning it off closes the server and every open connection at once.

The main server (127.0.0.1) is not changed by any of this: its own Host and Origin checks still refuse anything
that isn't this computer."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import socket
import threading
import time
from typing import Optional

from backend import db
from backend.errors import ClipMakerError, friendly

log = logging.getLogger(__name__)

SESSION_DAYS = 7
COOKIE = "clipmaker_phone"
MAX_WRONG = 5  # wrong PINs in a row before pairing pauses until the computer asks for a new PIN
HOME_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
# Where a phone may connect from: the home network ranges, link-local, and (only when the server is bound to a
# loopback address for tests) this computer.
CLIENT_NETS = HOME_NETS + [ipaddress.ip_network(n) for n in ("169.254.0.0/16", "127.0.0.0/8")]
PAIR_OPEN = {"/api/ping", "/api/phone/me", "/api/phone/pair"}

# What a paired phone may do: the simple parts (Home, Results, Simple mode editing, post text, exports, the Plan
# approving or skipping planned posts, and reading Insights). Anything not listed is refused.
# Nothing can be deleted from a phone.
_ID = r"\d+"
PHONE_ROUTES: list[tuple[set[str], re.Pattern[str]]] = [
    ({m}, re.compile(p)) for m, ps in {
        "GET": [
            r"/api/(ping|setup|settings|health|budget|storage|watermark|clean-language|platforms|registry|sounds|caption-looks|templates|brand-kit|hashtag-sets|about)",
            r"/api/about/licenses/[^/]+", r"/api/sounds/[^/]+\.wav", r"/api/emoji/[^/]+\.webp", r"/api/fonts/[^/]+/metrics",
            r"/api/phone/me", r"/api/projects", rf"/api/projects/{_ID}(/(events|transcript|words|zip))?",
            rf"/api/clips/{_ID}(/(download|original|captions\.srt|translation\.srt|timeline|snapshots|exports|translate|why))?",
            rf"/api/clips/{_ID}/post-text/[a-z_]+", r"/api/queue", r"/api/exports", r"/api/exports/(events|speed)",
            rf"/api/exports/{_ID}(/(events|download))?", r"/api/assets", rf"/api/assets/{_ID}/(file|metrics|sound)",
            rf"/api/media/{_ID}/.+", r"/api/translate/models/[a-z]{2,3}/[a-z]{2,3}",
            r"/api/plan", r"/api/plan/attention", rf"/api/posts/{_ID}/approval",
            r"/api/insights/(summary|posts|findings|best-times|learning)", r"/api/trends",
        ],
        "POST": [
            r"/api/phone/(pair|signout)", r"/api/inspect", r"/api/projects", r"/api/projects/upload", r"/api/queue/links",
            r"/api/queue/order", rf"/api/queue/{_ID}/(pause|resume)",
            rf"/api/projects/{_ID}/(cancel|resume|more|refind|estimate-length|export-all|apply|moment)",
            rf"/api/clips/{_ID}/(render|export|export-estimate|preview-render|cover|caption-layout|caption-emoji|framing-preview"
            r"|timeline-captions|timeline-speech|timeline-swears|timeline-translation|translate|hook-titles|keywords|emphasis|find-fillers"
            r"|find-pauses|fit-length|reversed|voice-sample|teaser)",
            rf"/api/clips/{_ID}/snapshots/{_ID}/restore", rf"/api/clips/{_ID}/post-text/[a-z_]+/suggest",
            rf"/api/exports/{_ID}/cancel", r"/api/assets", r"/api/assets/video", rf"/api/assets/{_ID}/still",
            rf"/api/templates/{_ID}/apply", r"/api/brand-kit/use", r"/api/caption-looks", r"/api/hashtag-sets",
            r"/api/translate/models/[a-z]{2,3}/[a-z]{2,3}", rf"/api/posts/{_ID}/(approve|skip)",
        ],
        "PUT": [rf"/api/clips/{_ID}/(timeline|rating)", rf"/api/clips/{_ID}/post-text/[a-z_]+"],
        "PATCH": [rf"/api/projects/{_ID}", rf"/api/clips/{_ID}"],
    }.items() for p in ps
]


def allowed(method: str, path: str) -> bool:
    method = "GET" if method == "HEAD" else method
    return any(method in ms and pat.fullmatch(path) for ms, pat in PHONE_ROUTES)


def _home(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and any(a in n for n in HOME_NETS)


def client_ok(ip: Optional[str]) -> bool:
    try:
        a = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.version == 4 and any(a in n for n in CLIENT_NETS)


def lan_address() -> Optional[str]:
    """This computer's address on the home network (10.x, 172.16-31.x or 192.168.x), or None. Finding it sends
    nothing: connecting a UDP socket only asks the system which address it would use."""
    override = os.environ.get("CLIPMAKER_PHONE_ADDRESS")
    if override:  # for the browser tests: only a loopback address is accepted, so it can't widen anything
        try:
            return override if ipaddress.ip_address(override).is_loopback else None
        except ValueError:
            return None
    for probe in ("192.168.0.1", "10.0.0.1", "172.16.0.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 9))
                ip = s.getsockname()[0]
        except OSError:
            continue
        if _home(ip):
            return ip
    return None


# --- the server ------------------------------------------------------------------------------------------------

_lock = threading.RLock()
_server = None  # uvicorn.Server while running
_thread: Optional[threading.Thread] = None
_address: Optional[tuple[str, int]] = None
_pin = ""
_wrong = 0
_paused = False
_error = ""


def address() -> Optional[tuple[str, int]]:
    return _address


def url() -> str:
    return f"http://{_address[0]}:{_address[1]}" if _address else ""


def _free_port(ip: str, wanted: int) -> int:
    for port in ([wanted] if wanted else []) + [0]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                if os.name != "nt":
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((ip, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise ClipMakerError("unexpected", "no free port for the phone server", message="No free network port was found.")


def _new_pin() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


def start(app) -> None:
    """Serve `app` on the home network address. Raises a ClipMakerError with a plain message if it can't."""
    global _server, _thread, _address, _pin, _wrong, _paused, _error
    import uvicorn

    with _lock:
        if _server is not None:
            return
        ip = lan_address()
        if not ip:
            _error = "This computer doesn't seem to be on a home network (Wi-Fi or a cable to your router), so a phone can't reach it."
            raise ClipMakerError("unexpected", "no home network address", message=_error)
        port = _free_port(ip, int(db.get_setting("phone_port") or 0))
        server = _server_class(uvicorn)(uvicorn.Config(app, host=ip, port=port, lifespan="off", log_level="warning",
                                                          access_log=False, timeout_graceful_shutdown=0))
        thread = threading.Thread(target=server.run, name="phone-server", daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            server.should_exit = True
            _error = "The network server couldn't start. Another program may be using the port, or a firewall blocked it."
            raise ClipMakerError("unexpected", "phone server didn't start", message=_error)
        _server, _thread, _address, _error = server, thread, (ip, port), ""
        _pin, _wrong, _paused = _new_pin(), 0, False
        db.set_setting("phone_port", port)
        log.info("phone access on at %s", url())


def _server_class(uvicorn):
    class _PhoneServer(uvicorn.Server):
        """Stopping cuts every connection at once, idle or busy (a page's live updates, a keep-alive socket the
        phone would reuse), before the listening socket goes: a phone can't keep talking to a server that is off."""

        async def shutdown(self, sockets=None):
            for conn in list(self.server_state.connections):
                transport = getattr(conn, "transport", None)
                if transport is not None:
                    transport.abort()
            await super().shutdown(sockets=sockets)
            await asyncio.sleep(0)  # let the aborted sockets close before the loop ends

    return _PhoneServer


class _QuietStop(logging.Filter):
    """Turning phone access off cuts open connections (a page's live updates) on purpose; their cancellation isn't an
    error worth a traceback in the log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not _stopping:
            return True
        if record.exc_info and isinstance(record.exc_info[1], asyncio.CancelledError):
            return False
        return not str(record.msg).startswith("Cancel %s running task(s)")


_stopping = False
logging.getLogger("uvicorn.error").addFilter(_QuietStop())


def stop() -> None:
    """Close the network server and every connection to it, now."""
    global _server, _thread, _address, _pin, _stopping
    with _lock:
        server, thread = _server, _thread
        _server, _thread, _address, _pin = None, None, None, ""  # from here the middleware refuses its requests
    if server is not None:
        _stopping = True
        try:
            server.should_exit = True
            server.force_exit = True
            if thread is not None:
                thread.join(15)
                if thread.is_alive():
                    log.warning("the phone server took more than 15 seconds to stop")
        finally:
            _stopping = False
        log.info("phone access off")


def running() -> bool:
    return _server is not None


def is_phone_listener(scope: dict) -> bool:
    """Whether a request came in on the phone server (by the socket it arrived on, which headers can't fake)."""
    a = _address
    server = scope.get("server")
    return bool(a and server and tuple(server) == a)


# --- pairing and sessions --------------------------------------------------------------------------------------


def pin() -> str:
    return _pin


def pairing_paused() -> bool:
    return _paused


def error() -> str:
    return _error


def new_pin() -> str:
    global _pin, _wrong, _paused
    with _lock:
        if _server is not None:
            _pin, _wrong, _paused = _new_pin(), 0, False
        return _pin


class PairError(Exception):
    def __init__(self, message: str, paused: bool = False):
        super().__init__(message)
        self.message = message
        self.paused = paused


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pair(code: str, name: str) -> str:
    """Check the PIN and make a session for the phone. Returns the token for its cookie. One PIN pairs one phone;
    after MAX_WRONG wrong tries pairing stops until the computer shows a new PIN."""
    global _pin, _wrong, _paused
    with _lock:
        if _server is None:
            raise PairError("Phone access is off on the computer.")
        if _paused:
            raise PairError("Too many wrong PINs. On the computer, open Settings and press New PIN.", paused=True)
        if not (len(code) == 6 and code.isdigit() and hmac.compare_digest(code, _pin)):
            _wrong += 1
            if _wrong >= MAX_WRONG:
                _paused = True
                raise PairError("Too many wrong PINs. On the computer, open Settings and press New PIN.", paused=True)
            left = MAX_WRONG - _wrong
            raise PairError(f"That PIN isn't right. {left} {'try' if left == 1 else 'tries'} left.")
        _pin, _wrong = _new_pin(), 0
    token = secrets.token_urlsafe(32)
    now = time.time()
    with db.db() as conn:
        conn.execute("INSERT INTO phone_devices(token_hash, name, created_at, last_seen, expires_at) VALUES(?,?,?,?,?)",
                     (_hash(token), (name.strip() or "Phone")[:40], now, now, now + SESSION_DAYS * 86400))
    return token


def device(token: Optional[str]) -> Optional[dict]:
    """The paired phone a cookie belongs to, if its session hasn't expired."""
    if not token or len(token) > 100:
        return None
    now = time.time()
    with db.db() as conn:
        conn.execute("DELETE FROM phone_devices WHERE expires_at <= ?", (now,))
        row = conn.execute("SELECT * FROM phone_devices WHERE token_hash=?", (_hash(token),)).fetchone()
        if row is None:
            return None
        if now - row["last_seen"] > 60:
            conn.execute("UPDATE phone_devices SET last_seen=? WHERE id=?", (now, row["id"]))
    return dict(row)


def devices() -> list[dict]:
    now = time.time()
    with db.db() as conn:
        conn.execute("DELETE FROM phone_devices WHERE expires_at <= ?", (now,))
        rows = conn.execute("SELECT id, name, created_at, last_seen, expires_at FROM phone_devices ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def sign_out(device_id: int) -> bool:
    with db.db() as conn:
        return conn.execute("DELETE FROM phone_devices WHERE id=?", (device_id,)).rowcount > 0


# --- the gate every request on the phone server passes --------------------------------------------------------


def gate(request):
    """None if the request may go on, otherwise the refusal to send. Used by the app's middleware for requests
    that arrived on the phone server."""
    from fastapi.responses import JSONResponse

    a = _address
    host = (request.headers.get("host") or "").lower()
    if not a or host != f"{a[0]}:{a[1]}" or not client_ok(request.client.host if request.client else None):
        return JSONResponse({"detail": "Forbidden"}, status_code=403)
    origin = request.headers.get("origin")
    if origin and origin.lower().rstrip("/") != url():
        return JSONResponse({"detail": "Forbidden origin"}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        fetch_site = request.headers.get("sec-fetch-site")
        if fetch_site and fetch_site not in ("same-origin", "none"):
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
    path = request.url.path
    if path == "/openapi.json":
        return JSONResponse({"detail": "Not found"}, status_code=404)
    if not path.startswith("/api/") or path in PAIR_OPEN:
        return None  # the app's page, scripts and fonts, so the phone can show the pairing page
    dev = device(request.cookies.get(COOKIE))
    if dev is None:
        return JSONResponse({"detail": friendly("phone_pair").model_dump()}, status_code=401)
    if not allowed(request.method, path):
        return JSONResponse({"detail": friendly("phone_refused").model_dump()}, status_code=403)
    request.state.phone_device = dev
    return None
