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
        # posting (milestone 6)
        self.fail = ""  # one-shot failure to inject, e.g. "yt_drop_last" (see the handlers below)
        self.yt_force_private = False  # YouTube locks uploads from unaudited Google projects to private
        self.yt_quiet = False  # upload sessions stop answering status questions
        self.yt_sessions: dict[str, dict] = {}
        self.yt_videos: list[dict] = []  # newest last
        self.yt_thumbnails: list[str] = []
        self.ig_containers: dict[str, dict] = {}
        self.ig_media: list[dict] = []
        self.fb_videos: dict[str, dict] = {}
        self.fb_deleted: list[str] = []
        self.published: list[tuple[str, str]] = []  # (platform, id) of everything that went out
        self.counter = 0
        # stats (milestone 8): remote id -> numbers in ClipMaker's own names (views, likes, comments, shares, saves,
        # reach, engaged_views, avg_watch_s, avg_view_pct, skip_rate); each fake answers in its platform's format
        self.stats: dict[str, dict] = {}
        self.tt_videos: list[dict] = []  # TikTok's latest videos (id, create_time, video_description)
        # trends (milestone 10): other people's public channels and videos, made up (see trends_world)
        self.yt_public_channels: dict[str, dict] = {}
        self.yt_public_videos: list[dict] = []
        self.yt_searches: list[dict] = []  # the query of every search.list call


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

    def _raw(self) -> bytes:
        """The request body as bytes, whether it came with a length or in chunks."""
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            out = bytearray()
            while True:
                size = int(self.rfile.readline().strip().split(b";")[0] or b"0", 16)
                if size == 0:
                    self.rfile.readline()
                    return bytes(out)
                out += self.rfile.read(size)
                self.rfile.readline()
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _drop(self) -> None:
        """Hang up without answering (the request was done, but the caller can't know)."""
        self.close_connection = True
        try:
            self.connection.shutdown(2)
        except OSError:
            pass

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
        if method in ("POST", "PUT") and (path.startswith("/rupload.facebook.com/") or "/upload/youtube/v3/videos" in path
                                           and "upload_id" in query or "/thumbnails/set" in path):
            body = {"_raw": self._raw()}
        else:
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

    def do_PUT(self) -> None:  # noqa: N802
        self._route("PUT")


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
    if q.get("id") or q.get("forHandle"):  # public channels (trends)
        wanted = q.get("id", "").split(",") if q.get("id") else []
        handle = q.get("forHandle", "").lstrip("@").lower()
        items = [_public_channel(c) for c in STATE.yt_public_channels.values()
                 if c["id"] in wanted or (handle and c["handle"].lower() == handle)]
        h._json(200, {"kind": "youtube#channelListResponse", "items": items})
        return
    items = [] if STATE.no_channel else [{"id": "UCfakechannel0001", "snippet": {"title": "Maker Studio"},
                                          "contentDetails": {"relatedPlaylists": {"uploads": "UUfakechannel0001"}}}]
    h._json(200, {"kind": "youtube#channelListResponse", "items": items})


def _public_channel(c: dict) -> dict:
    return {"kind": "youtube#channel", "id": c["id"], "snippet": {"title": c["title"], "customUrl": "@" + c["handle"]},
            "statistics": {"viewCount": str(c["views"]), "videoCount": str(c["videos"]), "hiddenSubscriberCount": False},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU" + c["id"][2:]}}}


def _public_video(v: dict, parts: str) -> dict:
    c = STATE.yt_public_channels[v["channel"]]
    item: dict = {"kind": "youtube#video", "id": v["id"]}
    if "snippet" in parts:
        item["snippet"] = {"publishedAt": _iso(v["at"]), "channelId": c["id"], "channelTitle": c["title"],
                           "title": v["title"], "description": v["description"], "tags": v["tags"]}
    if "contentDetails" in parts:
        secs = int(v["seconds"])
        item["contentDetails"] = {"duration": f"PT{secs // 60}M{secs % 60}S" if secs >= 60 else f"PT{secs}S"}
    if "statistics" in parts:
        item["statistics"] = {"viewCount": str(int(v["views"])), "likeCount": str(int(v["views"] * 0.04)),
                              "commentCount": str(int(v["views"] * 0.002))}
    return item


def yt_search(h, path, q, f):
    """search.list: the public videos whose title, description or tags have every word of q, published after
    publishedAfter, by view count."""
    if not _google_user(h):
        return
    if _take_fail("yt_search_quota"):
        h._json(403, {"error": {"code": 403, "message": "The request cannot be completed because you have exceeded "
                                "your quota.", "errors": [{"reason": "quotaExceeded", "domain": "youtube.quota"}]}})
        return
    import calendar
    import time as _t

    STATE.yt_searches.append(dict(q))
    words = [w for w in q.get("q", "").lower().split() if w]
    after = q.get("publishedAfter")
    since = calendar.timegm(_t.strptime(after, "%Y-%m-%dT%H:%M:%SZ")) if after else 0
    hits = [v for v in STATE.yt_public_videos if v["at"] >= since
            and all(w in " ".join([v["title"], v["description"], *v["tags"]]).lower() for w in words)]
    hits.sort(key=lambda v: -v["views"])
    items = [{"kind": "youtube#searchResult", "id": {"kind": "youtube#video", "videoId": v["id"]},
              "snippet": {"publishedAt": _iso(v["at"]), "channelId": v["channel"], "title": v["title"],
                          "description": v["description"][:160],
                          "channelTitle": STATE.yt_public_channels[v["channel"]]["title"]}}
             for v in hits[: int(q.get("maxResults") or 5)]]
    h._json(200, {"kind": "youtube#searchListResponse", "items": items, "regionCode": q.get("regionCode", "")})


def trends_world() -> None:
    """A made-up cooking niche for the trends tests: six channels, their last month of uploads, and three topics
    rising this week ("stew", "air fryer potatoes", "miso butter") among ordinary videos. Fixed, relative to now."""
    import random
    import time as _t

    now = _t.time()
    rng = random.Random(7)
    chans = [("UCstewstreet000000000001", "Stew Street Kitchen", "stewstreet", 40_000),
             ("UCweeknightpots000000002", "Weeknight Pots", "weeknightpots", 25_000),
             ("UCcrumbandco000000000003", "Crumb & Co", "crumbandco", 60_000),
             ("UCsaucelabhome0000000004", "Sauce Lab Home", "saucelabhome", 18_000),
             ("UCtinyovenclub0000000005", "Tiny Oven Club", "tinyovenclub", 32_000),
             ("UCpantoplate000000000006", "Pan to Plate", "pantoplate", 50_000)]
    STATE.yt_public_channels = {cid: {"id": cid, "title": t, "handle": hd, "views": usual * 120, "videos": 120,
                                      "usual": usual} for cid, t, hd, usual in chans}
    ids = iter(f"pub{n:08d}" for n in range(1, 10_000))
    vids: list[dict] = []

    def add(ch: int, title: str, days: float, times: float, seconds: int, tags: tuple = ()) -> None:
        cid = chans[ch][0]
        vids.append({"id": next(ids), "channel": cid, "title": title, "at": now - days * 86400,
                     "views": STATE.yt_public_channels[cid]["usual"] * times, "seconds": seconds,
                     "description": f"{title}. Easy home cooking for busy evenings.",
                     "tags": ["cooking", "dinner", *tags]})

    # rising this week
    add(0, "One-pot stew in 45 seconds", 1.5, 5.5, 45, ("stew",))
    add(1, "Is this the easiest stew ever?", 2.2, 4.8, 52, ("stew",))
    add(2, "I tried a 3-ingredient stew", 3.0, 3.6, 38, ("stew",))
    add(4, "Winter stew that costs $5", 0.8, 4.1, 41, ("stew",))
    add(0, "Why your stew is watery", 4.5, 3.0, 49, ("stew",))
    add(3, "Crispy air fryer potatoes (no oil?)", 1.2, 3.9, 35, ("air fryer",))
    add(5, "Air fryer potatoes 3 ways", 2.8, 3.1, 58, ("air fryer",))
    add(1, "I tested air fryer potatoes vs oven", 3.6, 2.7, 55, ("air fryer",))
    add(4, "Air fryer potatoes in 60 seconds", 5.0, 2.4, 60, ("air fryer",))
    add(2, "Miso butter pasta", 2.0, 2.9, 44)
    add(5, "Miso butter on everything?", 3.3, 2.6, 39)
    add(3, "Miso butter noodles in 5 minutes", 4.1, 2.5, 47)
    # ordinary this week
    for ch, title in enumerate(["Knife skills basics", "Sunday meal prep plan", "Lemon drizzle cake", "Breakfast burrito hack",
                                "Pancake flipping tips", "Fridge clean-out soup", "Garlic bread upgrade", "Homemade pizza dough",
                                "Chicken thigh marinade", "Quick pickled onions", "Rice cooker tricks", "Chocolate mug cake"]):
        add(ch % 6, title, rng.uniform(0.5, 6.5), rng.uniform(0.5, 1.3), rng.choice([30, 45, 58, 240, 600]))
    # earlier uploads (the channels' usual level and how often they post)
    for ch in range(6):
        for k in range(10):
            add(ch, f"{['Roast', 'Salad', 'Curry', 'Tacos', 'Soup'][k % 5]} night #{k + 1}", 8 + k * 2.2 + rng.uniform(0, 1),
                rng.uniform(0.7, 1.3), rng.choice([40, 55, 300]))
    STATE.yt_public_videos = vids


def youtube_analytics(h, path, q, f):
    if not _google_user(h):
        return
    if q.get("dimensions") != "video":  # Test connection's small question
        h._json(200, {"columnHeaders": [{"name": "views"}], "rows": [[12]]})
        return
    if q.get("ids") != "channel==MINE" or not q.get("startDate") or not q.get("endDate") or not q.get("sort"):
        h._json(400, {"error": {"code": 400, "message": "Required parameter missing."}})
        return
    names = ["video"] + q.get("metrics", "").split(",")
    key = {"views": "views", "engagedViews": "engaged_views", "likes": "likes", "comments": "comments", "shares": "shares",
           "averageViewDuration": "avg_watch_s", "averageViewPercentage": "avg_view_pct"}
    wanted = q.get("filters", "").removeprefix("video==").split(",")
    rows = []
    for vid in wanted:
        st = STATE.stats.get(vid)
        if st and st.get("analytics", True):
            rows.append([vid] + [st.get(key.get(n, ""), 0) for n in names[1:]])
    h._json(200, {"kind": "youtubeAnalytics#resultTable", "columnHeaders": [{"name": n} for n in names], "rows": rows})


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

    h._json(200, {"data": {"is_valid": valid, "expires_at": 0, "scopes": ["pages_show_list", "pages_read_engagement", "read_insights", "pages_manage_posts"],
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
    videos = STATE.tt_videos or [{"id": "7300000000000000001"}]
    h._json(200, {"data": {"videos": videos, "cursor": 0, "has_more": False}, "error": {"code": "ok", "message": ""}})


def tiktok_query(h, path, q, f):
    if not _tiktok_user(h):
        return
    ids = (f.get("filters") or {}).get("video_ids") or [] if isinstance(f.get("filters"), dict) else []
    if not q.get("fields") or not ids or len(ids) > 20:
        h._json(400, {"data": {}, "error": {"code": "invalid_params", "message": "fields and 1 to 20 video_ids are required"}})
        return
    out = []
    for vid in ids:
        st = STATE.stats.get(vid)
        if st is not None:
            out.append({"id": vid, "view_count": st.get("views", 0), "like_count": st.get("likes", 0),
                        "comment_count": st.get("comments", 0), "share_count": st.get("shares", 0)})
    h._json(200, {"data": {"videos": out, "cursor": 0, "has_more": False}, "error": {"code": "ok", "message": ""}})


# --- posting (milestone 6) -----------------------------------------------------------------------------------------

def _next_id(prefix: str) -> str:
    STATE.counter += 1
    return f"{prefix}{STATE.counter:06d}"


def _take_fail(name: str) -> bool:
    with STATE.lock:
        if STATE.fail == name:
            STATE.fail = ""
            return True
    return False


def _iso(t: float) -> str:
    import time

    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def yt_upload_start(h, path, q, f):
    if not _google_user(h):
        return
    if q.get("uploadType") != "resumable" or "status" not in q.get("part", ""):
        h._json(400, {"error": {"code": 400, "message": "Bad upload request"}})
        return
    if _take_fail("yt_refuse_start"):
        h._json(403, {"error": {"code": 403, "message": "The request cannot be completed because you have exceeded your quota."}})
        return
    size = int(h.headers.get("X-Upload-Content-Length") or 0)
    sid = secrets.token_urlsafe(12)
    with STATE.lock:
        STATE.yt_sessions[sid] = {"size": size, "got": 0, "meta": f, "video": None}
    h.send_response(200)
    h.send_header("Location", f"https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id={sid}")
    h.send_header("Content-Length", "0")
    h.end_headers()


def _yt_video(v: dict) -> dict:
    return {"kind": "youtube#video", "id": v["id"], "snippet": {"title": v["title"], "description": v["description"],
            "publishedAt": _iso(v["at"])}, "status": {"uploadStatus": "uploaded", "privacyStatus": v["privacy"],
            **({"publishAt": v["publish_at"]} if v.get("publish_at") else {})}}


def yt_upload_put(h, path, q, f):
    if not _google_user(h):
        return
    import time

    sess = STATE.yt_sessions.get(q.get("upload_id", ""))
    if sess is None:
        h._json(404, {"error": {"code": 404, "message": "Upload session not found"}})
        return
    rng = h.headers.get("Content-Range") or ""
    data = f.get("_raw", b"")
    if rng.startswith("bytes */"):
        if STATE.yt_quiet:
            h._drop()
            return
        if sess["video"]:
            h._json(200, _yt_video(sess["video"]))
            return
        h.send_response(308)
        if sess["got"]:
            h.send_header("Range", f"bytes=0-{sess['got'] - 1}")
        h.send_header("Content-Length", "0")
        h.end_headers()
        return
    first = int(rng.split(" ")[1].split("-")[0])
    if first != sess["got"]:
        h._json(400, {"error": {"code": 400, "message": "Wrong offset"}})
        return
    last = sess["got"] + len(data) >= sess["size"]
    if not last and _take_fail("yt_drop_middle"):
        h._drop()
        return
    sess["got"] += len(data)
    if not last:
        h.send_response(308)
        h.send_header("Range", f"bytes=0-{sess['got'] - 1}")
        h.send_header("Content-Length", "0")
        h.end_headers()
        return
    meta = sess["meta"]
    status = meta.get("status") or {}
    privacy = "private" if STATE.yt_force_private else status.get("privacyStatus", "public")
    v = {"id": _next_id("vid"), "title": (meta.get("snippet") or {}).get("title", ""), "at": time.time(),
         "description": (meta.get("snippet") or {}).get("description", ""), "privacy": privacy,
         "publish_at": status.get("publishAt"), "status": status,
         "paid": (meta.get("paidProductPlacementDetails") or {}).get("hasPaidProductPlacement")}
    with STATE.lock:
        sess["video"] = v
        STATE.yt_videos.append(v)
        if not v["publish_at"]:  # a scheduled one goes out at its time (control: publish_scheduled)
            STATE.published.append(("youtube", v["id"]))
    if _take_fail("yt_drop_last"):  # it went out, but the answer never arrives
        h._drop()
        return
    if _take_fail("yt_drop_last_quiet"):  # ...and the upload session stops answering too
        STATE.yt_quiet = True
        h._drop()
        return
    if _take_fail("yt_error_last"):
        h._json(503, {"error": {"code": 503, "message": "Backend Error"}})
        return
    h._json(200, _yt_video(v))


def yt_videos(h, path, q, f):
    if not _google_user(h):
        return
    ids = q.get("id", "").split(",")
    if len(ids) > 50:
        h._json(400, {"error": {"code": 400, "message": "Too many ids."}})
        return
    items = [_public_video(v, q.get("part", "")) for v in STATE.yt_public_videos if v["id"] in ids]
    for v in STATE.yt_videos:
        if v["id"] in ids:
            item = _yt_video(v)
            if "statistics" in q.get("part", ""):
                st = STATE.stats.get(v["id"], {})
                item["statistics"] = {"viewCount": str(int(st.get("views", 0))), "likeCount": str(int(st.get("likes", 0))),
                                      "favoriteCount": "0", "commentCount": str(int(st.get("comments", 0)))}
            items.append(item)
    h._json(200, {"items": items})


def yt_playlist_items(h, path, q, f):
    if not _google_user(h):
        return
    public = "UC" + q.get("playlistId", "")[2:]
    if public in STATE.yt_public_channels:
        mine = sorted((v for v in STATE.yt_public_videos if v["channel"] == public), key=lambda v: -v["at"])
        items = [{"kind": "youtube#playlistItem", "snippet": {"title": v["title"], "publishedAt": _iso(v["at"]),
                  "channelId": public, "resourceId": {"kind": "youtube#video", "videoId": v["id"]}},
                  "contentDetails": {"videoId": v["id"], "videoPublishedAt": _iso(v["at"])}}
                 for v in mine[: int(q.get("maxResults") or 5)]]
        h._json(200, {"items": items})
        return
    if q.get("playlistId") != "UUfakechannel0001":
        h._json(404, {"error": {"code": 404, "message": "Playlist not found"}})
        return
    items = [{"snippet": {"title": v["title"], "publishedAt": _iso(v["at"]), "resourceId": {"kind": "youtube#video", "videoId": v["id"]}},
              "status": {"privacyStatus": v["privacy"]}} for v in reversed(STATE.yt_videos)]
    h._json(200, {"items": items[: int(q.get("maxResults") or 5)]})


def yt_thumbnail(h, path, q, f):
    if not _google_user(h):
        return
    if not any(v["id"] == q.get("videoId") for v in STATE.yt_videos):
        h._json(404, {"error": {"code": 404, "message": "Video not found"}})
        return
    with STATE.lock:
        STATE.yt_thumbnails.append(q.get("videoId", ""))
    h._json(200, {"items": [{"default": {"url": "https://i.ytimg.com/vi/x/default.jpg"}}]})


def yt_playlists(h, path, q, f):
    if not _google_user(h):
        return
    h._json(200, {"items": [{"id": "PLfake01", "snippet": {"title": "Shorts"}}]})


# Instagram: containers, the upload server, publishing

IG_USER = "17841400000000001"


def _ig_post(h, path, q, f):
    if f.get("access_token") not in STATE.ig_tokens:
        h._json(400, {"error": {"message": "Invalid OAuth access token", "type": "OAuthException", "code": 190}})
        return
    rest = path[len("/graph.instagram.com/v25.0/"):]
    if rest == f"{IG_USER}/media":
        if f.get("media_type") != "REELS" or f.get("upload_type") != "resumable":
            h._json(400, {"error": {"message": "Invalid parameter", "code": 100}})
            return
        cid = _next_id("1790")
        with STATE.lock:
            STATE.ig_containers[cid] = {"status": "IN_PROGRESS", "caption": f.get("caption", ""), "uploaded": 0,
                                        "share_to_feed": f.get("share_to_feed"), "thumb_offset": f.get("thumb_offset"),
                                        "polls": 0, "media": None}
        h._json(200, {"id": cid})
        return
    if rest == f"{IG_USER}/media_publish":
        c = STATE.ig_containers.get(f.get("creation_id", ""))
        if c is None or c["status"] not in ("FINISHED",):
            h._json(400, {"error": {"message": "Media ID is not available", "code": 9007}})
            return
        import time

        mid = _next_id("1800")
        with STATE.lock:
            c["status"] = "PUBLISHED"
            c["media"] = mid
            STATE.ig_media.append({"id": mid, "caption": c["caption"], "at": time.time(), "comments": True})
            STATE.published.append(("instagram", mid))
        if _take_fail("ig_drop_publish"):
            h._drop()
            return
        h._json(200, {"id": mid})
        return
    m = next((x for x in STATE.ig_media if x["id"] == rest), None)
    if m is not None and "comment_enabled" in f:
        m["comments"] = f["comment_enabled"] == "true"
        h._json(200, {"success": True})
        return
    h._json(404, {"error": {"message": f"No fake for POST {rest}", "code": 100}})


def _ig_get(h, path, q, f):
    if not _ig_user(h, q):
        return
    rest = path[len("/graph.instagram.com/v25.0/"):]
    if rest.endswith("/content_publishing_limit"):
        ig_limit(h, path, q, f)
        return
    if rest == f"{IG_USER}/media":
        h._json(200, {"data": [{"id": m["id"], "caption": m["caption"], "timestamp": _iso(m["at"])} for m in reversed(STATE.ig_media)]})
        return
    c = STATE.ig_containers.get(rest)
    if c is not None:
        if c["status"] == "IN_PROGRESS" and c["uploaded"]:
            c["polls"] += 1
            if c["polls"] >= 2:
                c["status"] = "FINISHED"
        h._json(200, {"id": rest, "status_code": c["status"]})
        return
    if rest.endswith("/insights"):
        media = rest.removesuffix("/insights")
        if not any(x["id"] == media for x in STATE.ig_media):
            h._json(400, {"error": {"message": "Unsupported get request.", "code": 100}})
            return
        metrics = q.get("metric", "").split(",")
        if "reels_skip_rate" in metrics and _take_fail("ig_metric"):
            h._json(400, {"error": {"message": "(#100) metric[7] must be one of the following values: ...", "code": 100}})
            return
        st = STATE.stats.get(media, {})
        key = {"views": "views", "reach": "reach", "likes": "likes", "comments": "comments", "shares": "shares",
               "saved": "saves", "reels_skip_rate": "skip_rate"}
        data = []
        for name in metrics:
            if name == "ig_reels_avg_watch_time":
                value = int(st.get("avg_watch_s", 0) * 1000)
            elif name in key:
                value = st.get(key[name], 0)
            else:
                h._json(400, {"error": {"message": f"(#100) Unknown metric {name}", "code": 100}})
                return
            data.append({"name": name, "period": "lifetime", "values": [{"value": value}], "id": f"{media}/insights/{name}/lifetime"})
        h._json(200, {"data": data})
        return
    m = next((x for x in STATE.ig_media if x["id"] == rest), None)
    if m is not None:
        h._json(200, {"id": rest, "permalink": f"https://www.instagram.com/reel/FAKE{rest}/"})
        return
    h._json(404, {"error": {"message": f"No fake for GET {rest}", "code": 100}})


def ig_rupload(h, path, q, f):
    token = (h.headers.get("Authorization") or "").removeprefix("OAuth ")
    if token not in STATE.ig_tokens:
        h._json(400, {"error": {"message": "Invalid OAuth access token", "code": 190}})
        return
    cid = path.rsplit("/", 1)[1]
    c = STATE.ig_containers.get(cid)
    data = f.get("_raw", b"")
    if c is None or int(h.headers.get("file_size") or -1) != len(data) or h.headers.get("offset") != "0":
        h._json(400, {"debug_info": {"type": "ProcessingFailedError", "message": "Bad upload"}, "success": False})
        return
    c["uploaded"] = len(data)
    h._json(200, {"success": True, "message": "Upload successful."})


# Facebook Page Reels

def _fb_page_of(token: str) -> Optional[str]:
    return next((pid for pid, t in STATE.fb_page_tokens.items() if t == token), None)


def _fb_post(h, path, q, f):
    rest = path[len("/graph.facebook.com/v25.0/"):]
    page = _fb_page_of(f.get("access_token", ""))
    if page is None:
        h._json(400, {"error": {"message": "Invalid OAuth access token.", "type": "OAuthException", "code": 190}})
        return
    if rest != f"{page}/video_reels":
        h._json(404, {"error": {"message": f"No fake for POST {rest}", "code": 100}})
        return
    if f.get("upload_phase") == "start":
        vid = _next_id("9100")
        with STATE.lock:
            STATE.fb_videos[vid] = {"page": page, "uploaded": 0, "phase": "not_started", "description": ""}
        h._json(200, {"video_id": vid, "upload_url": f"https://rupload.facebook.com/video-upload/v25.0/{vid}"})
        return
    if f.get("upload_phase") == "finish":
        v = STATE.fb_videos.get(f.get("video_id", ""))
        state = f.get("video_state")
        if v is None or not v["uploaded"] or state not in ("PUBLISHED", "SCHEDULED"):
            h._json(400, {"error": {"message": "The video wasn't uploaded", "code": 100}})
            return
        if state == "SCHEDULED" and not (f.get("scheduled_publish_time") or "").isdigit():
            h._json(400, {"error": {"message": "scheduled_publish_time is required", "code": 100}})
            return
        with STATE.lock:
            v["description"] = f.get("description", "")
            if state == "SCHEDULED":  # published later, by the test (control: publish_scheduled)
                v["scheduled"] = int(f["scheduled_publish_time"])
            else:
                v["phase"] = "complete"
                STATE.published.append(("facebook", f["video_id"]))
        if _take_fail("fb_drop_finish"):
            h._drop()
            return
        h._json(200, {"success": True})
        return
    h._json(400, {"error": {"message": "Unknown upload_phase", "code": 100}})


def _fb_get(h, path, q, f):
    rest = path[len("/graph.facebook.com/v25.0/"):]
    if rest.endswith("/video_insights"):
        vid = rest.removesuffix("/video_insights")
        v = STATE.fb_videos.get(vid)
        if v is None or _fb_page_of(q.get("access_token", "")) != v["page"]:
            h._json(400, {"error": {"message": "Unsupported get request.", "code": 100}})
            return
        if _take_fail("fb_no_insights"):
            h._json(403, {"error": {"message": "(#200) Requires read_insights permission", "code": 200}})
            return
        st = STATE.stats.get(vid, {})
        values = {"blue_reels_play_count": st.get("views", 0), "post_impressions_unique": st.get("reach", 0),
                  "post_video_avg_time_watched": int(st.get("avg_watch_s", 0) * 1000),
                  "post_video_social_actions": {"COMMENT": st.get("comments", 0), "SHARE": st.get("shares", 0)},
                  "post_video_likes_by_reaction_type": {"REACTION_LIKE": st.get("likes", 0)}}
        data = []
        for name in q.get("metric", "").split(","):
            if name not in values:
                h._json(400, {"error": {"message": f"(#100) The value must be a valid insights metric: {name}", "code": 100}})
                return
            data.append({"name": name, "period": "lifetime", "values": [{"value": values[name]}]})
        h._json(200, {"data": data})
        return
    v = STATE.fb_videos.get(rest)
    if v is None or _fb_page_of(q.get("access_token", "")) != v["page"]:
        h._json(400, {"error": {"message": "Unsupported get request.", "code": 100}})
        return
    if "permalink_url" in q.get("fields", ""):
        h._json(200, {"id": rest, "permalink_url": f"/reel/{rest}"})
        return
    h._json(200, {"id": rest, "status": {"video_status": "ready", "uploading_phase": {"status": "complete" if v["uploaded"] else "not_started"},
                                         "publishing_phase": {"status": v["phase"]}}})


def fb_rupload(h, path, q, f):
    token = (h.headers.get("Authorization") or "").removeprefix("OAuth ")
    vid = path.rsplit("/", 1)[1]
    v = STATE.fb_videos.get(vid)
    data = f.get("_raw", b"")
    if v is None or _fb_page_of(token) != v["page"] or int(h.headers.get("file_size") or -1) != len(data):
        h._json(400, {"success": False, "debug_info": {"message": "Bad upload"}})
        return
    v["uploaded"] = len(data)
    h._json(200, {"success": True})


# --- control (tests only) ------------------------------------------------------------------------------------------

def publish_scheduled() -> None:
    """What YouTube and Facebook do at a scheduled time: publish the video. (Call with STATE.lock held, or from a
    test that isn't running requests at the same time.)"""
    for v in STATE.yt_videos:
        if v.get("publish_at"):
            v["privacy"] = "public"
            v["publish_at"] = None
            STATE.published.append(("youtube", v["id"]))
    for vid, v in STATE.fb_videos.items():
        if v.get("scheduled") and v["phase"] != "complete":
            v["phase"] = "complete"
            STATE.published.append(("facebook", vid))

def control(h, path, q, f):
    with STATE.lock:
        for key, value in f.items():
            if key == "reset":
                STATE.reset()
            elif key == "publish_scheduled":  # the platforms' own scheduled publishing, done now
                publish_scheduled()
            elif key == "trends_world":
                trends_world()
            elif key == "revoke_all":
                STATE.refresh.clear()
                STATE.access.clear()
                STATE.ig_tokens.clear()
                STATE.fb_page_tokens.clear()
            elif hasattr(STATE, key):
                setattr(STATE, key, set(value) if isinstance(getattr(STATE, key), set) else value)
    h._json(200, {"ok": True, "calls": STATE.calls[-50:], "revoked": len(STATE.revoked),
                  "published": [list(p) for p in STATE.published], "yt_thumbnails": STATE.yt_thumbnails,
                  "yt_videos": [{k: v for k, v in x.items() if k != "at"} for x in STATE.yt_videos],
                  "ig_media": [{k: v for k, v in x.items() if k != "at"} for x in STATE.ig_media]})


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
    ("POST", "/open.tiktokapis.com/v2/video/query/"): tiktok_query,
    ("POST", "/_control"): control,
    ("POST", "/www.googleapis.com/upload/youtube/v3/videos"): yt_upload_start,
    ("PUT", "/www.googleapis.com/upload/youtube/v3/videos"): yt_upload_put,
    ("GET", "/www.googleapis.com/youtube/v3/videos"): yt_videos,
    ("GET", "/www.googleapis.com/youtube/v3/playlistItems"): yt_playlist_items,
    ("GET", "/www.googleapis.com/youtube/v3/search"): yt_search,
    ("GET", "/www.googleapis.com/youtube/v3/playlists"): yt_playlists,
    ("POST", "/www.googleapis.com/upload/youtube/v3/thumbnails/set"): yt_thumbnail,
}
def _fb_delete(h, path, q, f):
    vid = path[len("/graph.facebook.com/v25.0/"):]
    token = q.get("access_token") or f.get("access_token", "")
    page = _fb_page_of(token)
    v = STATE.fb_videos.get(vid)
    if page is None or v is None or v["page"] != page:
        h._json(400, {"error": {"message": f"Can't delete {vid}", "code": 100}})
        return
    with STATE.lock:
        STATE.fb_videos.pop(vid, None)
        STATE.fb_deleted.append(vid)
    h._json(200, {"success": True})


PREFIX_ROUTES = {
    ("DELETE", "/graph.facebook.com/v25.0/"): _fb_delete,
    ("GET", "/graph.instagram.com/v25.0/"): _ig_get,  # limits, containers, media
    ("POST", "/graph.instagram.com/v25.0/"): _ig_post,
    ("POST", "/rupload.facebook.com/ig-api-upload/v25.0/"): ig_rupload,
    ("POST", "/rupload.facebook.com/video-upload/v25.0/"): fb_rupload,
    ("POST", "/graph.facebook.com/v25.0/"): _fb_post,
    ("GET", "/graph.facebook.com/v25.0/"): _fb_get,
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
