"""Facebook Reels, optional and only for a Facebook Page (brief section 3.1; the user's choice, CLAUDE.md).

Docs (checked 2027-01-02, through web searches): the Graph API Explorer gives a user token for the user's own app;
`oauth/access_token?grant_type=fb_exchange_token` makes it long-lived (about 60 days) with the app secret; a Page
token taken with a long-lived user token doesn't expire. `debug_token` (with the app's own token) tells the
permissions, whether it's valid and when data access ends. `DELETE /me/permissions` cancels the app's access.
Facebook Login's redirect has the same https rule as Instagram's, so this is a pasted token too.
"""

from __future__ import annotations

from typing import Optional

from backend.services.accounts.base import Platform
from backend.services.accounts.core import AccountError, Check, Identity, Step, Tokens, call, scopes_from, when

GRAPH = "https://graph.facebook.com"
VERSION = "v25.0"  # checked 2027-01-02
# read_insights: Meta's pages disagree on whether Reels statistics need it besides pages_read_engagement, so the
# safer reading asks for it (checked 2027-01-02).
NEEDED = ("pages_show_list", "pages_read_engagement", "read_insights", "pages_manage_posts")


def _bad_token(resp, data) -> bool:
    err = data.get("error") if isinstance(data, dict) else None
    return isinstance(err, dict) and err.get("code") in (190, 102)


class Facebook(Platform):
    id = "facebook"
    name = "Facebook Page"
    method = "paste"
    client_id_label = "App ID"
    client_secret_label = "App secret"
    paste_label = "User access token"
    redirect_hint = ("Nothing to register: Facebook, like Instagram, sends sign-ins only to https web addresses, so you "
                     "make a token in the Graph API Explorer and paste it once.")
    console = ("Meta for Developers", "https://developers.facebook.com/apps/")
    refreshable = False
    scopes_needed = {"pages_show_list": "see your Pages", "pages_read_engagement": "read your Page's statistics",
                     "read_insights": "read your Reels' statistics", "pages_manage_posts": "post Reels to your Page"}
    steps = [
        Step("page", "You need a Facebook Page: Reels made through an app go to Pages, not personal profiles."),
        Step("app", "Create an app at Meta for Developers, or use the one you made for Instagram.",
             [("Meta for Developers: Apps", "https://developers.facebook.com/apps/")]),
        Step("ids", "In your app, open App settings, Basic, and copy the App ID and App secret into the boxes below.",
             [("Your apps", "https://developers.facebook.com/apps/")]),
        Step("token", "Open the Graph API Explorer, choose your app, add the permissions pages_show_list, "
                      "pages_read_engagement, read_insights and pages_manage_posts, press Generate Access Token and "
                      "allow your Page.",
             [("Graph API Explorer", "https://developers.facebook.com/tools/explorer/")]),
        Step("paste", "Copy the user access token and paste it below. ClipMaker turns it into a Page token that "
                      "doesn't run out, and keeps it in your system's keychain."),
    ]
    allowed = [
        "Posts Reels to your Facebook Page (not to a personal profile).",
        "Facebook can publish at the planned time by itself (10 minutes to 29 days ahead).",
        "Reads your Page's Reels statistics for Insights.",
    ]

    def _url(self, path: str) -> str:
        return f"{GRAPH}/{VERSION}/{path}"

    def long_lived(self, user_token: str, app_id: str, secret: str) -> tuple[str, Optional[float]]:
        data = call("GET", self._url("oauth/access_token"), what="Facebook", auth_error=_bad_token, params={
            "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": secret,
            "fb_exchange_token": user_token.strip(),
        })
        if not data.get("access_token"):
            raise AccountError("platform_refused", "Facebook didn't send a lasting token back.")
        return data["access_token"], float(data["expires_in"]) if data.get("expires_in") else None

    def pages(self, user_token: str) -> list[dict]:
        data = call("GET", self._url("me/accounts"), what="Facebook", auth_error=_bad_token,
                    params={"fields": "id,name,access_token,tasks", "access_token": user_token})
        out = []
        for row in data.get("data") or []:
            if row.get("id") and row.get("access_token"):
                out.append({"id": str(row["id"]), "name": str(row.get("name") or row["id"])[:100],
                            "token": row["access_token"], "tasks": row.get("tasks") or []})
        return out

    def debug(self, token: str, app_id: str, secret: str) -> dict:
        data = call("GET", self._url("debug_token"), what="Facebook",
                    params={"input_token": token, "access_token": f"{app_id}|{secret}"})
        info = data.get("data") or {}
        if not info.get("is_valid"):
            raise AccountError("platform_refused", "Facebook says this token is no longer valid.", reconnect=True)
        return info

    def page_tokens(self, page_token: str, app_id: str, secret: str) -> Tokens:
        info = self.debug(page_token, app_id, secret)
        expires = float(info.get("expires_at") or 0)
        data_access = float(info.get("data_access_expires_at") or 0)
        from backend.services.accounts.core import db

        now = db.now()
        return Tokens(access_token=page_token,
                      access_expires_in=(expires - now) if expires else None,
                      refresh_expires_in=(data_access - now) if data_access else None,
                      scopes=scopes_from(info.get("scopes")))

    def identity(self, access_token: str) -> Identity:
        data = call("GET", self._url("me"), what="Facebook", auth_error=_bad_token,
                    params={"fields": "id,name", "access_token": access_token})
        return Identity(str(data.get("id") or ""), str(data.get("name") or "Your Page")[:100], "Facebook Page")

    def refresh(self, rec, refresh_token, access_token, client_id, secret) -> Tokens:
        raise AccountError("platform_refused", "A Facebook Page token can't be renewed; reconnect instead.", reconnect=True)

    def refresh_due(self, rec: dict) -> bool:
        return False

    def revoke(self, rec, access_token, refresh_token, user_token, client_id, secret) -> tuple[bool, str]:
        if not user_token:
            return False, ("ClipMaker has deleted the Page token from this computer. To remove access completely, "
                           "remove your app in Facebook: Settings and privacy, Settings, Business integrations.")
        try:
            data = call("DELETE", self._url("me/permissions"), what="Facebook", params={"access_token": user_token})
        except AccountError as exc:
            return False, ("Facebook didn't confirm that it cancelled ClipMaker's access (" + exc.friendly.message.rstrip(".")
                           + "). Remove your app in Facebook: Settings and privacy, Settings, Business integrations.")
        if data.get("success") is False:
            return False, "Facebook didn't cancel the access. Remove your app in Facebook's Business integrations."
        return True, "Facebook has cancelled ClipMaker's access to your Page."

    def checks(self, rec: dict, access_token: str) -> list[Check]:
        from backend.services.accounts import core

        who = self.identity(access_token)
        out = [Check("account", "Page", "ok", f"Found \"{who.name}\".")]
        secret = core.get_secret(self.id, "client_secret")
        if rec.get("client_id") and secret:
            info = self.debug(access_token, rec["client_id"], secret)
            scopes = scopes_from(info.get("scopes"))
            if scopes is not None:
                core.save(self.id, scopes=scopes)
            out.append(self.scope_check(scopes))
        out.append(Check("limit", "Posting limit", "info", "Facebook allows 30 Reels per Page in 24 hours; ClipMaker "
                         "stays under that."))
        out.append(Check("lifetime", "Sign-in", "ok", self.lifetime_text(rec)))
        return out

    def lifetime_text(self, rec: dict) -> str:
        if rec.get("refresh_expires_at"):
            return (f"The Page token doesn't run out, but Facebook asks you to confirm the app's access "
                    f"{when(rec['refresh_expires_at'])}: reconnect before then.")
        return "The Page token doesn't run out."

    def limits_text(self) -> str:
        return "Up to 30 Reels per Page in 24 hours."


PLATFORM = Facebook()
