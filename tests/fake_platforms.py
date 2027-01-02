"""A fake YouTube, Instagram, Facebook and TikTok on this computer, for the tests (brief section 20: the normal test
run never contacts a real platform).

ClipMaker sends every platform call here when CLIPMAKER_TEST_PLATFORMS is set (services/accounts/core.py): the
real address's host becomes the first part of the path, as in http://127.0.0.1:PORT/oauth2.googleapis.com/token.
It behaves like the real APIs where ClipMaker depends on them: PKCE is checked (S256 for Google, hex for TikTok),
client secrets are checked, refresh tokens can be revoked, TikTok's refresh tokens rotate, and Google can act as an
app left in "Testing" (refresh tokens that end in 7 days).
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import json
import secrets
import threading
from typing import Any, Optional
from urllib.parse import parse_qs, urlencode, urlsplit

CLIENT_ID = "1234-fake.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-fake-secret-value"
TIKTOK_KEY = "awfakeclientkey"
TIKTOK_SECRET = "fake-tiktok-secret"
META_APP_ID = "1122334455"
META_SECRET = "fake-meta-app-secret"
IG_TOKEN = "IGAAfakeLongLivedInstagramToken0001"
FB_USER_TOKEN = "EAAfakeShortLivedFacebookUserToken01"


def _tok(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(24)


class State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.auto_approve = False
        self.testing_mode = False  # Google: consent screen in Testing (refresh tokens end in 7 days)
        self.no_channel = False
        self.codes: dict[str, dict] = {}  # code: request
        self.access: dict[str, str] = {}  # access token: platform
        self.refresh: dict[str, str] = {}  # refresh token: platform
        self.revoked: list[str] = []  # tokens revoked through the revoke endpoints
        self.calls: list[str] = []  # "METHOD host/path" of every call
        self.ig_tokens = {IG_TOKEN}
        self.ig_refreshable = False  # Instagram refreshes a token only once it's a day old
        self.ig_quota = (3, 100)
        self.ig_account_type = "MEDIA_CREATOR"
        self.fb_pages = [{"id": "5550001", "name": "Maker's Page"}]
        self.fb_page_tokens: dict[str, str] = {}
        self.fb_user_tokens: set[str] = set()
        self.fb_data_access_days = 90
        self.refresh_fails = False
        self.seen_headers: list[dict] = []


STATE = State()

CONSENT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Fake {name} sign-in</title></head>
<body style="font:16px system-ui;padding:2rem"><h1>Fake {name}</h1><p>ClipMaker Test wants to: {scopes}</p>
<p><a id="allow" href="{allow}">Allow</a> &nbsp; <a id="deny" href="{deny}">Deny</a></p></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    # -- helpers
    def _json(self, status: int, data: Any) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, body: str) -> None:
        raw = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _redirect(self, url: str) -> None:
        self.send_response(302)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _form(self) -> dict[str, str]:
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode() if n else ""
        if "json" in (self.headers.get("Content-Type") or ""):
            try:
                return json.loads(raw or "{}")
            except ValueError:
                return {}
        return {k: v[0] for k, v in parse_qs(raw).items()}

    def _bearer(self) -> Optional[str]:
        auth = self.headers.get("Authorization") or ""
        return auth[7:] if auth.startswith("Bearer ") else None

    def _route(self, method: str) -> None:
        parts = urlsplit(self.path)
        path = parts.path
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        with STATE.lock:
            STATE.calls.append(f"{method} {path.lstrip('/')}")
            STATE.seen_headers.append({k.lower(): v for k, v in self.headers.items()})
        body = self._form() if method in ("POST", "PUT", "DELETE") else {}
        handler = ROUTES.get((method, path))
        if handler is None:
            for (m, prefix), fn in PREFIX_ROUTES.items():
                if m == method and path.startswith(prefix):
                    handler = fn
                    break
        if handler is None:
            self._json(404, {"error": {"message": f"No fake for {method} {path}"}})
            return
        handler(self, path, query, body)

    def do_GET(self) -> None:  # noqa: N802
        self._route("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._route("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._route("DELETE")


# --- consent pages -------------------------------------------------------------------------------------------------

def _consent(h: Handler, q: dict, name: str, client_field: str, expect_client: str, method: str) -> None:
    redirect = q.get("redirect_uri", "")
    if not redirect.startswith("http://127.0.0.1:"):
        h._json(400, {"error": "invalid_request", "error_description": "redirect_uri must be a loopback address"})
        return
    if q.get(client_field) != expect_client:
        h._html(f"<!doctype html><title>Error</title><h1>Fake {name}</h1><p>Unknown app ({html.escape(client_field)}).</p>")
        return
    code = _tok("code-")
    with STATE.lock:
        STATE.codes[code] = {"challenge": q.get("code_challenge", ""), "method": method, "redirect_uri": redirect,
                             "scope": q.get("scope", ""), "platform": name}
    sep = "&" if "?" in redirect else "?"
    allow = redirect + sep + urlencode({"code": code, "state": q.get("state", ""), "scope": q.get("scope", "")})
    deny = redirect + sep + urlencode({"error": "access_denied", "state": q.get("state", "")})
    if STATE.auto_approve:
        h._redirect(allow)
        return
    h._html(CONSENT.format(name=name, scopes=html.escape(q.get("scope", "")), allow=html.escape(allow),
                           deny=html.escape(deny)))


def google_auth(h, path, q, body):
    if q.get("code_challenge_method") != "S256" or q.get("access_type") != "offline":
        h._json(400, {"error": "invalid_request"})
        return
    _consent(h, q, "Google", "client_id", CLIENT_ID, "s256")


def tiktok_auth(h, path, q, body):
    _consent(h, q, "TikTok", "client_key", TIKTOK_KEY, "hex")


def _pkce_ok(req: dict, verifier: str) -> bool:
    digest = hashlib.sha256(verifier.encode()).digest()
    if req["method"] == "s256":
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == req["challenge"]
    return digest.hex() == req["challenge"]


# --- Google --------------------------------------------------------------------------------------------------------

def google_token(h, path, q, f):
    if f.get("client_id") != CLIENT_ID or f.get("client_secret") != CLIENT_SECRET:
        h._json(401, {"error": "invalid_client", "error_description": "The OAuth client was not found."})
        return
    if f.get("grant_type") == "authorization_code":
        with STATE.lock:
            req = STATE.codes.pop(f.get("code", ""), None)
        if not req or req["redirect_uri"] != f.get("redirect_uri") or not _pkce_ok(req, f.get("code_verifier", "")):
            h._json(400, {"error": "invalid_grant", "error_description": "Bad Request"})
            return
        access, refresh = _tok("ya29.fake-"), _tok("1//fake-")
        with STATE.lock:
            STATE.access[access] = "youtube"
            STATE.refresh[refresh] = "youtube"
        out = {"access_token": access, "expires_in": 3599, "refresh_token": refresh, "scope": req["scope"],
               "token_type": "Bearer"}
        if STATE.testing_mode:
            out["refresh_token_expires_in"] = 604799
        h._json(200, out)
        return
    if f.get("grant_type") == "refresh_token":
        if STATE.refresh_fails or STATE.refresh.get(f.get("refresh_token", "")) != "youtube":
            h._json(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            return
        access = _tok("ya29.fake-")
        with STATE.lock:
            STATE.access[access] = "youtube"
        h._json(200, {"access_token": access, "expires_in": 3599, "token_type": "Bearer",
                      "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/yt-analytics.readonly"})
        return
    h._json(400, {"error": "unsupported_grant_type"})


def google_revoke(h, path, q, f):
    token = f.get("token", "")
    with STATE.lock:
        known = STATE.refresh.pop(token, None) or STATE.access.pop(token, None)
        STATE.revoked.append(token)
    h._json(200 if known else 400, {} if known else {"error": "invalid_token"})


def _google_user(h) -> bool:
    if STATE.access.get(h._bearer() or "") != "youtube":
        h._json(401, {"error": {"code": 401, "message": "Request had invalid authentication credentials."}})
        return False
    return True


def youtube_channels(h, path, q, f):
    if not _google_user(h):
        return
    items = [] if STATE.no_channel else [{"id": "UCfakechannel0001", "snippet": {"title": "Maker Studio"}}]
    h._json(200, {"kind": "youtube#channelListResponse", "items": items})


def youtube_analytics(h, path, q, f):
    if not _google_user(h):
        return
    h._json(200, {"columnHeaders": [{"name": "views"}], "rows": [[12]]})


# --- Instagram -----------------------------------------------------------------------------------------------------

def _ig_user(h, q) -> bool:
    if q.get("access_token") not in STATE.ig_tokens:
        h._json(400, {"error": {"message": "Invalid OAuth access token - Cannot parse access token", "type": "OAuthException", "code": 190}})
        return False
    return True


def ig_me(h, path, q, f):
    if not _ig_user(h, q):
        return
    h._json(200, {"user_id": "17841400000000001", "username": "maker.studio", "account_type": STATE.ig_account_type,
                  "id": "17841400000000001"})


def ig_refresh(h, path, q, f):
    if not _ig_user(h, q):
        return
    if not STATE.ig_refreshable:
        h._json(400, {"error": {"message": "The access token is too new to refresh", "type": "OAuthException", "code": 190}})
        return
    new = _tok("IGAAfake-")
    with STATE.lock:
        STATE.ig_tokens.discard(q["access_token"])
        STATE.ig_tokens.add(new)
    h._json(200, {"access_token": new, "token_type": "bearer", "expires_in": 5183944})


def ig_limit(h, path, q, f):
    if not _ig_user(h, q):
        return
    used, total = STATE.ig_quota
    h._json(200, {"data": [{"quota_usage": used, "config": {"quota_total": total, "quota_duration": 86400}}]})


# --- Facebook ------------------------------------------------------------------------------------------------------

def fb_exchange(h, path, q, f):
    if q.get("client_id") != META_APP_ID or q.get("client_secret") != META_SECRET:
        h._json(400, {"error": {"message": "Error validating client secret.", "type": "OAuthException", "code": 1}})
        return
    if q.get("fb_exchange_token") != FB_USER_TOKEN:
        h._json(400, {"error": {"message": "Invalid OAuth access token.", "type": "OAuthException", "code": 190}})
        return
    long_user = _tok("EAAfakeLong-")
    with STATE.lock:
        STATE.fb_user_tokens.add(long_user)
    h._json(200, {"access_token": long_user, "token_type": "bearer", "expires_in": 5183944})


def fb_accounts(h, path, q, f):
    if q.get("access_token") not in STATE.fb_user_tokens:
        h._json(400, {"error": {"message": "Invalid OAuth access token.", "type": "OAuthException", "code": 190}})
        return
    rows = []
    for page in STATE.fb_pages:
        token = STATE.fb_page_tokens.setdefault(page["id"], _tok("EAAfakePage-"))
        rows.append({**page, "access_token": token, "tasks": ["CREATE_CONTENT", "MANAGE"]})
    h._json(200, {"data": rows})


def fb_debug(h, path, q, f):
    if q.get("access_token") != f"{META_APP_ID}|{META_SECRET}":
        h._json(400, {"error": {"message": "Invalid app token", "code": 190}})
        return
    token = q.get("input_token", "")
    valid = token in STATE.fb_page_tokens.values()
    import time

    h._json(200, {"data": {"is_valid": valid, "expires_at": 0, "scopes": ["pages_show_list", "pages_read_engagement", "pages_manage_posts"],
                           "data_access_expires_at": int(time.time() + STATE.fb_data_access_days * 86400) if STATE.fb_data_access_days else 0}})


def fb_me(h, path, q, f):
    token = q.get("access_token", "")
    page = next((p for p in STATE.fb_pages if STATE.fb_page_tokens.get(p["id"]) == token), None)
    if page is None:
        h._json(400, {"error": {"message": "Invalid OAuth access token.", "type": "OAuthException", "code": 190}})
        return
    h._json(200, page)


def fb_permissions_delete(h, path, q, f):
    token = q.get("access_token", "")
    with STATE.lock:
        ok = token in STATE.fb_user_tokens
        STATE.fb_user_tokens.discard(token)
        STATE.revoked.append(token)
        if ok:
            STATE.fb_page_tokens.clear()
    h._json(200 if ok else 400, {"success": True} if ok else {"error": {"message": "Invalid token", "code": 190}})


# --- TikTok --------------------------------------------------------------------------------------------------------

def tiktok_token(h, path, q, f):
    if f.get("client_key") != TIKTOK_KEY or f.get("client_secret") != TIKTOK_SECRET:
        h._json(401, {"error": "invalid_client", "error_description": "Client key or secret is incorrect."})
        return
    if f.get("grant_type") == "authorization_code":
        with STATE.lock:
            req = STATE.codes.pop(f.get("code", ""), None)
        if not req or req["redirect_uri"] != f.get("redirect_uri") or not _pkce_ok(req, f.get("code_verifier", "")):
            h._json(400, {"error": "invalid_grant", "error_description": "Authorization code is expired."})
            return
        scope = req["scope"]
    elif f.get("grant_type") == "refresh_token":
        with STATE.lock:
            ok = STATE.refresh.pop(f.get("refresh_token", ""), None) == "tiktok"  # rotates
        if not ok or STATE.refresh_fails:
            h._json(400, {"error": "invalid_grant", "error_description": "Refresh token is invalid or expired."})
            return
        scope = "user.info.basic,video.list"
    else:
        h._json(400, {"error": "invalid_request"})
        return
    access, refresh = _tok("act.fake-"), _tok("rft.fake-")
    with STATE.lock:
        STATE.access[access] = "tiktok"
        STATE.refresh[refresh] = "tiktok"
    h._json(200, {"access_token": access, "expires_in": 86400, "open_id": "fake-open-id", "refresh_expires_in": 31536000,
                  "refresh_token": refresh, "scope": scope, "token_type": "Bearer"})


def tiktok_revoke(h, path, q, f):
    token = f.get("token", "")
    with STATE.lock:
        ok = STATE.access.pop(token, None) == "tiktok"
        STATE.revoked.append(token)
    h._json(200 if ok else 400, {} if ok else {"error": "invalid_request", "error_description": "token not found"})


def _tiktok_user(h) -> bool:
    if STATE.access.get(h._bearer() or "") != "tiktok":
        h._json(401, {"error": {"code": "access_token_invalid", "message": "The access token is invalid or not found in the request."}})
        return False
    return True


def tiktok_user(h, path, q, f):
    if not _tiktok_user(h):
        return
    h._json(200, {"data": {"user": {"open_id": "fake-open-id", "display_name": "maker"}}, "error": {"code": "ok", "message": ""}})


def tiktok_videos(h, path, q, f):
    if not _tiktok_user(h):
        return
    h._json(200, {"data": {"videos": [{"id": "7300000000000000001"}], "cursor": 0, "has_more": False},
                  "error": {"code": "ok", "message": ""}})


# --- control (tests only) ------------------------------------------------------------------------------------------

def control(h, path, q, f):
    with STATE.lock:
        for key, value in f.items():
            if key == "reset":
                STATE.reset()
            elif key == "revoke_all":
                STATE.refresh.clear()
                STATE.access.clear()
                STATE.ig_tokens.clear()
                STATE.fb_page_tokens.clear()
            elif hasattr(STATE, key):
                setattr(STATE, key, set(value) if isinstance(getattr(STATE, key), set) else value)
    h._json(200, {"ok": True, "calls": STATE.calls[-50:], "revoked": len(STATE.revoked)})


ROUTES = {
    ("GET", "/accounts.google.com/o/oauth2/v2/auth"): google_auth,
    ("POST", "/oauth2.googleapis.com/token"): google_token,
    ("POST", "/oauth2.googleapis.com/revoke"): google_revoke,
    ("GET", "/www.googleapis.com/youtube/v3/channels"): youtube_channels,
    ("GET", "/youtubeanalytics.googleapis.com/v2/reports"): youtube_analytics,
    ("GET", "/graph.instagram.com/v25.0/me"): ig_me,
    ("GET", "/graph.instagram.com/refresh_access_token"): ig_refresh,
    ("GET", "/graph.facebook.com/v25.0/oauth/access_token"): fb_exchange,
    ("GET", "/graph.facebook.com/v25.0/me/accounts"): fb_accounts,
    ("GET", "/graph.facebook.com/v25.0/debug_token"): fb_debug,
    ("GET", "/graph.facebook.com/v25.0/me"): fb_me,
    ("DELETE", "/graph.facebook.com/v25.0/me/permissions"): fb_permissions_delete,
    ("GET", "/www.tiktok.com/v2/auth/authorize/"): tiktok_auth,
    ("POST", "/open.tiktokapis.com/v2/oauth/token/"): tiktok_token,
    ("POST", "/open.tiktokapis.com/v2/oauth/revoke/"): tiktok_revoke,
    ("GET", "/open.tiktokapis.com/v2/user/info/"): tiktok_user,
    ("POST", "/open.tiktokapis.com/v2/video/list/"): tiktok_videos,
    ("POST", "/_control"): control,
}
PREFIX_ROUTES = {
    ("GET", "/graph.instagram.com/v25.0/"): ig_limit,  # /{ig-user-id}/content_publishing_limit
}


class FakePlatforms:
    def __init__(self, port: int = 0) -> None:
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name="fake-platforms", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self) -> "FakePlatforms":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
