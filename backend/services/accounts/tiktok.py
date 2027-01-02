"""TikTok: Login Kit for Desktop, only to read the user's own videos' statistics (Display API `video.list`).

Posting to TikTok stays manual (the user's choice, CLAUDE.md): an unaudited app can only post privately, and
TikTok's guidelines rule out a personal upload tool, so ClipMaker prepares the file and caption and the user posts.

Docs (checked 2027-01-02, through web searches; developers.tiktok.com can't be fetched from the build machine):
desktop redirect URIs use 127.0.0.1 with a port, http allowed, a wildcard port allowed; PKCE is required, with
the challenge written as hex SHA-256 (TikTok's own form); the token endpoint needs the client key, the client
secret and the code verifier; refresh tokens rotate; lifetimes come from each answer's `expires_in` and
`refresh_expires_in` (the docs disagree: 24 h/365 d or 2 h/180 d). One docs page says redirect URIs must be https;
if TikTok refuses the loopback address, the card says what TikTok said.
"""

from __future__ import annotations

from urllib.parse import urlencode

from backend.services.accounts.base import Platform
from backend.services.accounts.core import AccountError, Check, Identity, Step, Tokens, call, endpoint, scopes_from, when

AUTH = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN = "https://open.tiktokapis.com/v2/oauth/token/"
REVOKE = "https://open.tiktokapis.com/v2/oauth/revoke/"
USER = "https://open.tiktokapis.com/v2/user/info/"
VIDEOS = "https://open.tiktokapis.com/v2/video/list/"


def _bad_token(resp, data) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("error") in ("invalid_grant", "access_token_invalid", "invalid_request") and resp.status_code in (400, 401):
        return data.get("error") != "invalid_request" or "token" in str(data.get("error_description", "")).lower()
    err = data.get("error")
    return isinstance(err, dict) and err.get("code") in ("access_token_invalid", "scope_not_authorized_token_expired")


class TikTok(Platform):
    id = "tiktok"
    name = "TikTok"
    method = "sign_in"
    client_id_label = "Client key"
    client_secret_label = "Client secret"
    redirect_path = "/callback"
    redirect_hint = "http://127.0.0.1:*/callback"
    console = ("TikTok for Developers", "https://developers.tiktok.com/apps/")
    scopes_needed = {"user.info.basic": "see your profile name", "video.list": "read your videos' statistics"}
    steps = [
        Step("app", "Create an app at TikTok for Developers.", [("TikTok for Developers: Apps", "https://developers.tiktok.com/apps/")]),
        Step("login", "Add Login Kit, choose Desktop, and register this redirect URI: http://127.0.0.1:*/callback "
                      "(the * lets ClipMaker use any free port).",
             [("Login Kit for Desktop", "https://developers.tiktok.com/doc/login-kit-desktop")]),
        Step("scopes", "Add the scopes user.info.basic and video.list (Display API). ClipMaker asks for nothing else: "
                       "it only reads your videos' statistics."),
        Step("sandbox", "Open your app's Sandbox and add your own TikTok account as a target user. A personal app "
                        "stays in the sandbox; that's enough for your own account."),
        Step("keys", "Copy the Client key and Client secret into the boxes below."),
    ]
    allowed = [
        "Posting stays manual: ClipMaker prepares the video and caption, opens TikTok's upload page, and you post. "
        "TikTok allows automatic posts only from apps it has audited for public use.",
        "Connecting only reads your videos' statistics (views, likes, comments, shares) for Insights.",
        "ClipMaker never adds logos or watermarks to TikTok videos (TikTok's rule).",
    ]

    def auth_url(self, client_id: str, redirect_uri: str, state: str, verifier: str) -> str:
        from backend.services.accounts.signin import challenge_hex

        query = {
            "client_key": client_id, "scope": ",".join(self.scopes_needed), "response_type": "code",
            "redirect_uri": redirect_uri, "state": state, "code_challenge": challenge_hex(verifier),
            "code_challenge_method": "S256",
        }
        return endpoint(AUTH) + "?" + urlencode(query)

    def _tokens(self, data: dict) -> Tokens:
        if not data.get("access_token"):
            said = data.get("error_description") or data.get("error") or ""
            raise AccountError("platform_refused", "TikTok didn't send a token back" + (f": {str(said)[:200]}" if said else "."))
        return Tokens(
            access_token=data["access_token"], refresh_token=data.get("refresh_token"),
            access_expires_in=float(data["expires_in"]) if data.get("expires_in") else None,
            refresh_expires_in=float(data["refresh_expires_in"]) if data.get("refresh_expires_in") else None,
            scopes=scopes_from(data.get("scope")),
        )

    def exchange(self, code: str, redirect_uri: str, verifier: str, client_id: str, secret: str) -> Tokens:
        data = call("POST", TOKEN, what="TikTok", data={
            "client_key": client_id, "client_secret": secret, "code": code, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri, "code_verifier": verifier,
        })
        return self._tokens(data)

    def refresh(self, rec, refresh_token, access_token, client_id, secret) -> Tokens:
        if not refresh_token or not secret:
            raise AccountError("platform_refused", "ClipMaker no longer has what it needs to renew the sign-in.",
                               reconnect=True)
        data = call("POST", TOKEN, what="TikTok", auth_error=_bad_token, data={
            "client_key": client_id, "client_secret": secret, "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        })
        return self._tokens(data)

    def revoke(self, rec, access_token, refresh_token, user_token, client_id, secret) -> tuple[bool, str]:
        if not access_token or not secret:
            return False, "ClipMaker has deleted the sign-in from this computer."
        try:
            call("POST", REVOKE, what="TikTok", data={"client_key": client_id, "client_secret": secret,
                                                       "token": access_token})
        except AccountError as exc:
            return False, ("TikTok didn't confirm that it cancelled ClipMaker's access (" + exc.friendly.message.rstrip(".")
                           + "). Remove it in TikTok: Settings and privacy, Security, Apps and services permissions.")
        return True, "TikTok has cancelled ClipMaker's access."

    def identity(self, access_token: str) -> Identity:
        data = call("GET", USER, what="TikTok", auth_error=_bad_token, params={"fields": "open_id,display_name"},
                    headers={"Authorization": f"Bearer {access_token}"})
        err = data.get("error") or {}
        if isinstance(err, dict) and err.get("code") not in (None, "", "ok"):
            raise AccountError("platform_refused", "TikTok said no: " + str(err.get("message") or err.get("code"))[:200])
        user = (data.get("data") or {}).get("user") or {}
        return Identity(str(user.get("open_id") or ""), str(user.get("display_name") or "Your TikTok account")[:100],
                        "TikTok account")

    def checks(self, rec: dict, access_token: str) -> list[Check]:
        out = [self.scope_check(rec.get("scopes") or None)]
        who = self.identity(access_token)
        out.append(Check("account", "Account", "ok", f"Signed in as {who.name}."))
        if "video.list" in (rec.get("scopes") or []):
            try:
                call("POST", VIDEOS, what="TikTok", auth_error=_bad_token, params={"fields": "id"},
                     json={"max_count": 1}, headers={"Authorization": f"Bearer {access_token}"})
                out.append(Check("stats", "Statistics", "ok", "Can read your videos' statistics."))
            except AccountError as exc:
                if exc.reconnect:
                    raise
                out.append(Check("stats", "Statistics", "warn", "Couldn't read your videos: " + exc.friendly.message))
        out.append(Check("posting", "Posting", "info", "Manual: ClipMaker prepares each post and you finish it in TikTok."))
        out.append(Check("lifetime", "Sign-in", "ok" if not rec.get("refresh_expires_at") else "info", self.lifetime_text(rec)))
        return out

    def lifetime_text(self, rec: dict) -> str:
        if rec.get("refresh_expires_at"):
            return (f"Renews itself; TikTok ends the sign-in {when(rec['refresh_expires_at'])} unless it's renewed "
                    "before then, which ClipMaker does while it's running.")
        return "Renews itself while ClipMaker is running."

    def limits_text(self) -> str:
        return "Posting is manual, so TikTok's daily limit applies in the TikTok app."


PLATFORM = TikTok()
