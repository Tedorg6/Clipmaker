"""YouTube: Google's OAuth for installed apps, with a loopback redirect and PKCE (brief section 7.2).

Docs (checked 2027-01-01): developers.google.com/identity/protocols/oauth2/native-app (loopback 127.0.0.1 with any
port for Desktop clients, PKCE S256, offline access for a refresh token), the YouTube Data API v3 and the YouTube
Analytics API. A consent screen left in "Testing" gives refresh tokens that end after 7 days: Google then returns
`refresh_token_expires_in`, which the card shows with what to do.
"""

from __future__ import annotations

import time
from urllib.parse import urlencode

from backend.services.accounts.base import Platform
from backend.services.accounts.core import AccountError, Check, Identity, Step, Tokens, call, endpoint, scopes_from, when

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
CHANNELS = "https://www.googleapis.com/youtube/v3/channels"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"

UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
READ = "https://www.googleapis.com/auth/youtube.readonly"
STATS = "https://www.googleapis.com/auth/yt-analytics.readonly"


def _bad_grant(resp, data) -> bool:
    return isinstance(data, dict) and data.get("error") in ("invalid_grant", "unauthorized_client")


class YouTube(Platform):
    id = "youtube"
    name = "YouTube"
    method = "sign_in"
    client_id_label = "Client ID"
    client_secret_label = "Client secret"
    redirect_path = "/"
    redirect_hint = ("Nothing to register: Google lets Desktop app clients sign in through http://127.0.0.1 on any "
                     "port, which is what ClipMaker uses.")
    console = ("Google Cloud Console", "https://console.cloud.google.com/")
    scopes_needed = {UPLOAD: "upload videos", READ: "read your channel", STATS: "read your channel's statistics"}
    steps = [
        Step("project", "Open Google Cloud Console and create a project for ClipMaker (or choose one you have).",
             [("Create a project", "https://console.cloud.google.com/projectcreate")]),
        Step("apis", "Turn on the YouTube Data API v3 and the YouTube Analytics API for that project.",
             [("YouTube Data API v3", "https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
              ("YouTube Analytics API", "https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com")]),
        Step("consent", "Set up the Google Auth Platform (OAuth consent screen): choose External, give the app a name "
                        "and your email address.",
             [("Google Auth Platform", "https://console.cloud.google.com/auth/overview")]),
        Step("scopes", "Under Data access, add these three scopes: youtube.upload, youtube.readonly and "
                       "yt-analytics.readonly. ClipMaker asks for nothing else.",
             [("Data access", "https://console.cloud.google.com/auth/scopes")]),
        Step("publish", "Under Audience, press Publish app. While the app is in Testing, Google ends every sign-in "
                        "after 7 days. You don't need Google's verification for your own use: when you sign in, "
                        "Google warns that the app isn't verified. That's expected for an app you made yourself.",
             [("Audience", "https://console.cloud.google.com/auth/audience")]),
        Step("client", "Under Clients, create a client of type Desktop app, then copy its Client ID and Client secret "
                       "into the boxes below.",
             [("Clients", "https://console.cloud.google.com/auth/clients")]),
    ]
    allowed = [
        "Uploads Shorts automatically. YouTube decides whether a new upload starts as public or private (your "
        "channel's settings can keep uploads private): ClipMaker reads back what YouTube chose and tells you.",
        "YouTube can publish at the planned time by itself, even when your computer is off.",
        "Reads your videos' statistics (views, engaged views, watch time) for Insights.",
    ]

    def auth_url(self, client_id: str, redirect_uri: str, state: str, verifier: str) -> str:
        from backend.services.accounts.signin import challenge_s256

        query = {
            "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": " ".join(self.scopes_needed), "state": state, "code_challenge": challenge_s256(verifier),
            "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        }
        return endpoint(AUTH) + "?" + urlencode(query)

    def _tokens(self, data: dict) -> Tokens:
        if not data.get("access_token"):
            raise AccountError("platform_refused", "Google didn't send a token back.")
        return Tokens(
            access_token=data["access_token"], refresh_token=data.get("refresh_token"),
            access_expires_in=float(data["expires_in"]) if data.get("expires_in") else None,
            refresh_expires_in=float(data["refresh_token_expires_in"]) if data.get("refresh_token_expires_in") else None,
            scopes=scopes_from(data.get("scope")),
        )

    def exchange(self, code: str, redirect_uri: str, verifier: str, client_id: str, secret: str) -> Tokens:
        data = call("POST", TOKEN, what="Google", data={
            "code": code, "client_id": client_id, "client_secret": secret, "redirect_uri": redirect_uri,
            "grant_type": "authorization_code", "code_verifier": verifier,
        })
        tokens = self._tokens(data)
        if not tokens.refresh_token:
            raise AccountError("platform_refused", "Google didn't give ClipMaker a lasting sign-in. Remove ClipMaker's "
                               "access in your Google account's security settings, then connect again.")
        return tokens

    def refresh(self, rec, refresh_token, access_token, client_id, secret) -> Tokens:
        if not refresh_token or not secret:
            raise AccountError("platform_refused", "ClipMaker no longer has what it needs to renew the sign-in.",
                               reconnect=True)
        data = call("POST", TOKEN, what="Google", auth_error=_bad_grant, data={
            "client_id": client_id, "client_secret": secret, "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        })
        return self._tokens(data)

    def revoke(self, rec, access_token, refresh_token, user_token, client_id, secret) -> tuple[bool, str]:
        token = refresh_token or access_token
        if not token:
            return False, "There was no sign-in to cancel at Google."
        try:
            call("POST", REVOKE, what="Google", data={"token": token})
        except AccountError as exc:
            return False, ("Google didn't confirm that it cancelled ClipMaker's access (" + exc.friendly.message.rstrip(".")
                           + "). To be sure, remove it in your Google account: Security, Your connections to "
                             "third-party apps and services.")
        return True, "Google has cancelled ClipMaker's access to your channel."

    def identity(self, access_token: str) -> Identity:
        data = call("GET", CHANNELS, what="YouTube", params={"part": "snippet", "mine": "true"},
                    headers={"Authorization": f"Bearer {access_token}"})
        items = data.get("items") or []
        if not items:
            return Identity("", "", "No channel", problem="This Google account has no YouTube channel yet. Create "
                                                          "one on YouTube, then connect again.")
        snippet = items[0].get("snippet") or {}
        return Identity(str(items[0].get("id", "")), str(snippet.get("title") or "Your channel")[:100], "YouTube channel")

    def checks(self, rec: dict, access_token: str) -> list[Check]:
        out = [self.scope_check(rec.get("scopes") or None)]
        who = self.identity(access_token)
        out.append(Check("account", "Channel", "fail" if who.problem else "ok", who.problem or f"Found \"{who.name}\"."))
        granted = rec.get("scopes") or []
        if STATS in granted:
            today = time.strftime("%Y-%m-%d")
            try:
                call("GET", ANALYTICS, what="YouTube Analytics", headers={"Authorization": f"Bearer {access_token}"},
                     params={"ids": "channel==MINE", "startDate": today, "endDate": today, "metrics": "views"})
                out.append(Check("stats", "Statistics", "ok", "Can read your channel's statistics."))
            except AccountError as exc:
                if exc.reconnect:
                    raise
                out.append(Check("stats", "Statistics", "warn", "Couldn't read statistics: " + exc.friendly.message +
                                 " Check that the YouTube Analytics API is turned on for your Google project."))
        per_day = self.limits_text()
        out.append(Check("limit", "Posting limit", "info", "YouTube doesn't report what's left of the day's quota. "
                         "By default a Google project can upload about 100 videos a day; ClipMaker counts its own "
                         "uploads and stays under that." if per_day else "YouTube doesn't report what's left."))
        if rec.get("refresh_expires_at"):
            out.append(Check("lifetime", "Sign-in", "warn", self.lifetime_text(rec)))
        return out

    def lifetime_text(self, rec: dict) -> str:
        if rec.get("refresh_expires_at"):
            return (f"Google ends this sign-in {when(rec['refresh_expires_at'])} because your Google app is in "
                    "Testing. Press Publish app under Audience in Google Cloud, then reconnect, to keep it.")
        return ("Renews itself. Google ends it only if you remove ClipMaker's access, change your password, or "
                "ClipMaker isn't used for 6 months.")

    def refresh_due(self, rec: dict) -> bool:
        return False  # Google's access tokens last an hour and are renewed just before each use


PLATFORM = YouTube()
