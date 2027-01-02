"""The shape every platform connection has. Each platform module fills it in from the platform's official docs."""

from __future__ import annotations

from typing import Optional

from backend.services import platforms as limits
from backend.services.accounts.core import DAY, Check, Identity, Step, Tokens, db, when


class Platform:
    id = ""
    name = ""
    method = "sign_in"  # sign_in (browser, loopback + PKCE) or paste (a token made in the platform's dashboard)
    client_id_label = ""  # "" when no app ID is needed
    client_secret_label = ""
    paste_label = ""
    redirect_path = "/"
    redirect_hint = ""  # what to register as the redirect URI, or why nothing is needed
    console = ("", "")  # (label, address) of the developer console
    steps: list[Step] = []
    allowed: list[str] = []
    refreshable = True
    scopes_needed: dict[str, str] = {}  # scope: what it allows, in plain words

    # -- signing in
    def auth_url(self, client_id: str, redirect_uri: str, state: str, verifier: str) -> str:
        raise NotImplementedError

    def exchange(self, code: str, redirect_uri: str, verifier: str, client_id: str, secret: str) -> Tokens:
        raise NotImplementedError

    # -- keeping the sign-in
    def refresh(self, rec: dict, refresh_token: Optional[str], access_token: Optional[str],
                client_id: str, secret: Optional[str]) -> Tokens:
        raise NotImplementedError

    def refresh_due(self, rec: dict) -> bool:
        """Whether the health check should refresh now (access tokens are also refreshed just before use)."""
        exp = rec.get("access_expires_at")
        return bool(exp and exp - db.now() < 2 * 3600)

    def revoke(self, rec: dict, access_token: Optional[str], refresh_token: Optional[str],
               user_token: Optional[str], client_id: str, secret: Optional[str]) -> tuple[bool, str]:
        """Cancel the sign-in at the platform. Returns (cancelled there, what to tell the user)."""
        raise NotImplementedError

    # -- what it is
    def identity(self, access_token: str) -> Identity:
        raise NotImplementedError

    def checks(self, rec: dict, access_token: str) -> list[Check]:
        raise NotImplementedError

    def lifetime_text(self, rec: dict) -> str:
        exp = rec.get("access_expires_at")
        if not exp:
            return "The sign-in doesn't run out."
        return f"Renews itself; the current token runs out {when(exp)}."

    def limits_text(self) -> str:
        per_day = limits.platform(self.id).get("posts_per_day", {})
        value = per_day.get("value")
        return f"Up to {value} posts a day." if value else ""

    def missing_scopes(self, granted: Optional[list[str]]) -> list[str]:
        if granted is None:
            return []
        return [words for scope, words in self.scopes_needed.items() if scope not in granted]

    def scope_check(self, granted: Optional[list[str]]) -> Check:
        if granted is None:
            return Check("permissions", "Permissions", "info", f"{self.name} didn't say which permissions it gave.")
        missing = self.missing_scopes(granted)
        if missing:
            return Check("permissions", "Permissions", "fail",
                         "Not allowed to " + _join(missing) + ". Reconnect and allow everything ClipMaker asks for.")
        return Check("permissions", "Permissions", "ok", "Allowed to " + _join(list(self.scopes_needed.values())) + ".")


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def days(seconds: float) -> int:
    return round(seconds / DAY)
