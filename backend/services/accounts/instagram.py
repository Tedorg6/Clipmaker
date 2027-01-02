"""Instagram: the Instagram API with Instagram Login, Standard Access, for a professional account that has a role on
the user's own Meta app (brief sections 3.1 and 7.2).

Docs (checked 2027-01-02, through web searches because developers.facebook.com can't be fetched from the build
machine): Business Login sends the browser back only to redirect URIs saved in the App Dashboard, and every example
and the Unified Login guide use https. ClipMaker runs on this computer with no https address, so it takes the safer
reading and uses the brief's fallback: a token generated in the App Dashboard, pasted once. Long-lived tokens last
60 days and are refreshed with `refresh_access_token` once they are at least 24 hours old. There's no API to revoke
a token, so Disconnect deletes it here and says where to remove access.
"""

from __future__ import annotations

from backend.services.accounts.base import Platform, days
from backend.services.accounts.core import DAY, AccountError, Check, Identity, Step, Tokens, call, db, when

GRAPH = "https://graph.instagram.com"
VERSION = "v25.0"  # Graph API versions last about two years; checked 2027-01-02
LONG_LIVED = 60 * DAY


def _bad_token(resp, data) -> bool:
    err = data.get("error") if isinstance(data, dict) else None
    return isinstance(err, dict) and (err.get("code") == 190 or err.get("type") == "OAuthException" and resp.status_code == 401)


TYPES = {"BUSINESS": "Business account", "MEDIA_CREATOR": "Creator account", "CREATOR": "Creator account"}


class Instagram(Platform):
    id = "instagram"
    name = "Instagram"
    method = "paste"
    paste_label = "Access token"
    redirect_hint = ("Nothing to register. Instagram sends sign-ins only to https web addresses, and ClipMaker runs on "
                     "your computer, so you make a token in the App Dashboard and paste it once instead.")
    console = ("Meta for Developers", "https://developers.facebook.com/apps/")
    refreshable = True
    steps = [
        Step("professional", "Make sure your Instagram account is a professional account (Business or Creator). In "
                             "the Instagram app: Settings, Account type and tools."),
        Step("app", "Create an app at Meta for Developers. When it asks what the app is for, choose the use case for "
                    "managing messaging and content on Instagram.",
             [("Meta for Developers: Apps", "https://developers.facebook.com/apps/")]),
        Step("setup", "In your app, open Instagram, then API setup with Instagram login.",
             [("How to set it up", "https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/create-a-meta-app-with-instagram")]),
        Step("role", "Under App roles, Roles, add your Instagram account as an Instagram tester. Accept the "
                     "invitation in Instagram (Settings, Apps and websites, Tester invites). Your app only serves "
                     "your own account, so it needs Standard Access and no App Review."),
        Step("token", "Back in API setup with Instagram login, under Generate access tokens, add your account and "
                      "press Generate token. Allow instagram_business_basic, instagram_business_content_publish and "
                      "instagram_business_manage_insights."),
        Step("paste", "Copy the token and paste it below. ClipMaker keeps it in your system's keychain and renews it "
                      "before it runs out."),
    ]
    allowed = [
        "Posts Reels automatically to your professional account (a container is made, filled and published).",
        "Instagram can't schedule posts for apps, so ClipMaker has to be running at posting time.",
        "Reads your Reels' statistics (views, watch time, skip rate) for Insights.",
    ]

    def _get(self, path: str, token: str, **params) -> dict:
        return call("GET", f"{GRAPH}/{VERSION}/{path}", what="Instagram", auth_error=_bad_token,
                    params={**params, "access_token": token})

    def identity(self, access_token: str) -> Identity:
        data = self._get("me", access_token, fields="user_id,username,account_type")
        kind_raw = str(data.get("account_type") or "").upper()
        if kind_raw == "PERSONAL":
            return Identity(str(data.get("user_id") or data.get("id") or ""), str(data.get("username") or ""),
                            "Personal account", problem="This is a personal account. Switch it to a professional "
                            "account (Business or Creator) in Instagram's settings, then connect again.")
        account_id = str(data.get("user_id") or data.get("id") or "")
        if not account_id:
            raise AccountError("platform_refused", "Instagram didn't say which account this token is for.")
        return Identity(account_id, "@" + str(data.get("username") or account_id)[:60],
                        TYPES.get(kind_raw, "Professional account"))

    def from_paste(self, token: str) -> tuple[Tokens, Identity]:
        """Check a pasted token and find out how long it lasts."""
        token = token.strip()
        who = self.identity(token)
        try:  # works once the token is a day old, and then says exactly how long it lasts
            fresh = self.refresh({}, None, token, "", None)
            return fresh, who
        except AccountError:
            pass  # a token made today: it lasts 60 days from now; the exact time is known after the first renewal
        return Tokens(access_token=token, access_expires_in=LONG_LIVED, estimated=True), who

    def refresh(self, rec, refresh_token, access_token, client_id, secret) -> Tokens:
        if not access_token:
            raise AccountError("platform_refused", "There's no Instagram token to renew.", reconnect=True)
        data = call("GET", f"{GRAPH}/refresh_access_token", what="Instagram", auth_error=_bad_token,
                    params={"grant_type": "ig_refresh_token", "access_token": access_token})
        if not data.get("access_token"):
            raise AccountError("platform_refused", "Instagram didn't send a renewed token.")
        return Tokens(access_token=data["access_token"],
                      access_expires_in=float(data.get("expires_in") or LONG_LIVED), estimated=not data.get("expires_in"))

    def refresh_due(self, rec: dict) -> bool:
        made = rec.get("token_made_at")
        if not made:
            return False
        age = db.now() - made
        if rec.get("expiry_estimated"):
            return age >= DAY + 3600  # learn the exact expiry as soon as Instagram allows a renewal
        return age >= 7 * DAY  # each renewal lasts 60 days; weekly leaves weeks to spare if the computer is off

    def revoke(self, rec, access_token, refresh_token, user_token, client_id, secret) -> tuple[bool, str]:
        return False, ("Instagram has no way for an app to cancel its own token, so ClipMaker has deleted it from this "
                       "computer. To remove access completely, remove your app in Instagram: Settings, Apps and "
                       "websites.")

    def checks(self, rec: dict, access_token: str) -> list[Check]:
        who = self.identity(access_token)
        out = [Check("account", "Account", "fail" if who.problem else "ok",
                     who.problem or f"{who.name}, {who.kind.lower()}.")]
        try:
            data = self._get(f"{who.account_id}/content_publishing_limit", access_token, fields="quota_usage,config")
            row = (data.get("data") or [{}])[0]
            total = int((row.get("config") or {}).get("quota_total") or 0)
            used = int(row.get("quota_usage") or 0)
            if total:
                out.append(Check("limit", "Posting limit", "ok" if used < total else "warn",
                                 f"{max(0, total - used)} of {total} posts left in the last 24 hours."))
            else:
                out.append(Check("limit", "Posting limit", "info", "Instagram didn't say how many posts are left."))
            out.append(Check("permissions", "Permissions", "ok", "Allowed to post Reels."))
        except AccountError as exc:
            if exc.reconnect:
                raise
            out.append(Check("permissions", "Permissions", "fail", "Posting isn't allowed with this token ("
                             + exc.friendly.message.rstrip(".") + "). Generate the token again and allow "
                             "instagram_business_content_publish."))
        out.append(Check("lifetime", "Sign-in", "ok", self.lifetime_text(rec)))
        return out

    def lifetime_text(self, rec: dict) -> str:
        exp = rec.get("access_expires_at")
        if rec.get("expiry_estimated"):
            return ("The token lasts 60 days. ClipMaker renews it from tomorrow on, and then every week while it's "
                    "running.")
        if exp:
            return (f"Renews itself every week while ClipMaker is running; the current token runs out {when(exp)}. "
                    f"Open ClipMaker at least once every {days(LONG_LIVED)} days.")
        return "Renews itself every week while ClipMaker is running."

    def limits_text(self) -> str:
        return "The real number of posts left comes from Instagram before every post (50 or 100 a day)."


PLATFORM = Instagram()
