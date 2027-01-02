"""Connected accounts (brief section 7): setting up each platform, signing in, testing, disconnecting, and keeping
the sign-in alive. Later milestones post with `access_token()`.

Everything here runs in the server process. Tokens and secrets are read from the keychain only when a call needs
them; what the browser gets is in api/accounts.py and never includes them.
"""

from __future__ import annotations

import logging
from typing import Optional

from backend import db
from backend.services.accounts import core, signin
from backend.services.accounts.base import Platform
from backend.services.accounts.core import (PLATFORMS, REFRESH_AHEAD, AccountError, Check, Identity, Tokens,
                                             get_secret, put_secret, record, save)
from backend.services.accounts.facebook import PLATFORM as FACEBOOK
from backend.services.accounts.instagram import PLATFORM as INSTAGRAM
from backend.services.accounts.tiktok import PLATFORM as TIKTOK
from backend.services.accounts.youtube import PLATFORM as YOUTUBE

log = logging.getLogger(__name__)

BY_ID: dict[str, Platform] = {p.id: p for p in (YOUTUBE, INSTAGRAM, FACEBOOK, TIKTOK)}
assert tuple(BY_ID) == PLATFORMS

__all__ = ["AccountError", "BY_ID", "Check", "PLATFORMS", "access_token", "connect_paste", "choose_page",
           "disconnect", "health_tick", "platform", "record", "save_app", "start_sign_in", "test_connection"]


def platform(pid: str) -> Platform:
    if pid not in BY_ID:
        raise AccountError("not_now", "ClipMaker doesn't connect to that platform.")
    return BY_ID[pid]


# --- setting up ---------------------------------------------------------------------------------------------------

def save_app(pid: str, client_id: Optional[str], client_secret: Optional[str]) -> dict:
    """Keep the app's client ID (public) and secret (keychain). An empty secret keeps the one already saved."""
    p = platform(pid)
    fields = {}
    if client_id is not None and p.client_id_label:
        fields["client_id"] = client_id.strip()
    if client_secret and p.client_secret_label:
        put_secret(pid, "client_secret", client_secret.strip())
    return save(pid, **fields)


def save_steps(pid: str, steps: list[str]) -> dict:
    p = platform(pid)
    known = {s.id for s in p.steps}
    return save(pid, steps=[s for s in dict.fromkeys(steps) if s in known])


def _need_app(p: Platform) -> tuple[str, str]:
    rec = record(p.id)
    client_id = rec["client_id"]
    secret = get_secret(p.id, "client_secret") or ""
    if p.client_id_label and not client_id:
        raise AccountError("account_setup", f"Paste your app's {p.client_id_label.lower()} first.")
    if p.client_secret_label and not secret:
        raise AccountError("account_setup", f"Paste your app's {p.client_secret_label.lower()} first.")
    return client_id, secret


def _connected(p: Platform, tokens: Tokens, who: Identity, user_token: Optional[str] = None) -> dict:
    if who.problem:
        raise AccountError("platform_refused", who.problem)
    core.forget_tokens(p.id)
    core.store_tokens(p.id, tokens)
    if user_token:
        put_secret(p.id, "user_token", user_token)
    now = db.now()
    return save(p.id, status="connected", account_id=who.account_id, account_name=who.name, account_type=who.kind,
                connected_at=now, last_refresh_at=None, problem="", problem_notified=0, expiry_warned_at=None,
                autopilot_paused=0, last_check=None, last_check_at=None)


# --- signing in through the browser (YouTube, TikTok) --------------------------------------------------------------

def start_sign_in(pid: str) -> signin.Flow:
    p = platform(pid)
    if p.method != "sign_in":
        raise AccountError("not_now", f"{p.name} connects with a token you paste, not by signing in here.")
    client_id, secret = _need_app(p)

    def finish(code: str, redirect_uri: str, verifier: str) -> str:
        tokens = p.exchange(code, redirect_uri, verifier, client_id, secret)
        who = p.identity(tokens.access_token)
        _connected(p, tokens, who)
        return who.name

    return signin.start(pid, path=p.redirect_path, finish=finish,
                        build_url=lambda uri, state, verifier: p.auth_url(client_id, uri, state, verifier))


# --- pasting a token (Instagram, Facebook) -------------------------------------------------------------------------

def connect_paste(pid: str, token: str) -> dict:
    """Connect with a pasted token. For Facebook, returns the Pages to choose from when there's more than one."""
    p = platform(pid)
    token = (token or "").strip()
    if p.method != "paste":
        raise AccountError("not_now", f"{p.name} connects by signing in, not with a pasted token.")
    if len(token) < 20 or len(token) > 4000 or any(c.isspace() for c in token):
        raise AccountError("account_setup", "That doesn't look like a token. Copy the whole token, with nothing else.")
    if pid == "instagram":
        tokens, who = INSTAGRAM.from_paste(token)
        return {"account": _connected(p, tokens, who), "pages": []}
    app_id, secret = _need_app(p)
    user_token, _ = FACEBOOK.long_lived(token, app_id, secret)
    pages = FACEBOOK.pages(user_token)
    if not pages:
        raise AccountError("platform_refused", "That token can't reach any Facebook Page. In the Graph API Explorer, "
                           "allow your Page when you generate the token.")
    put_secret(pid, "user_token", user_token)  # kept to choose a Page, and to cancel access on Disconnect
    if len(pages) == 1:
        return {"account": _use_page(pages[0], app_id, secret, user_token), "pages": []}
    return {"account": record(pid), "pages": [{"id": pg["id"], "name": pg["name"]} for pg in pages]}


def choose_page(page_id: str) -> dict:
    app_id, secret = _need_app(FACEBOOK)
    user_token = get_secret("facebook", "user_token")
    if not user_token:
        raise AccountError("account_setup", "Paste the user access token again first.")
    page = next((pg for pg in FACEBOOK.pages(user_token) if pg["id"] == page_id), None)
    if page is None:
        raise AccountError("platform_refused", "That Page isn't available with this token.")
    return _use_page(page, app_id, secret, user_token)


def _use_page(page: dict, app_id: str, secret: str, user_token: str) -> dict:
    tokens = FACEBOOK.page_tokens(page["token"], app_id, secret)
    who = Identity(page["id"], page["name"], "Facebook Page")
    return _connected(FACEBOOK, tokens, who, user_token=user_token)


# --- using and keeping the sign-in ---------------------------------------------------------------------------------

def _refresh(p: Platform, rec: dict) -> dict:
    client_id = rec["client_id"]
    secret = get_secret(p.id, "client_secret")
    tokens = p.refresh(rec, get_secret(p.id, "refresh_token"), get_secret(p.id, "access_token"), client_id, secret)
    rec = core.store_tokens(p.id, tokens, refreshed=True)
    if rec["status"] == "reconnect":
        core.clear_problem(p.id)
    return record(p.id)


def access_token(pid: str) -> str:
    """A working access token, renewed first if it's about to run out. Raises AccountError when the account isn't
    connected or the sign-in no longer works (and marks the card Reconnect)."""
    p = platform(pid)
    rec = record(pid)
    if rec["status"] != "connected":
        raise AccountError("account_setup", f"{p.name} isn't connected." if rec["status"] == "off" else
                           rec["problem"] or f"Reconnect {p.name} first.", reconnect=rec["status"] == "reconnect")
    exp = rec["access_expires_at"]
    if exp and exp - db.now() < REFRESH_AHEAD and p.refreshable:
        try:
            rec = _refresh(p, rec)
        except AccountError as exc:
            if exc.reconnect:
                core.mark_reconnect(pid, exc.friendly.message, p.name)
            raise
    token = get_secret(pid, "access_token")
    if not token:
        core.mark_reconnect(pid, "ClipMaker's saved sign-in is missing from the keychain. Reconnect to carry on.", p.name)
        raise AccountError("account_setup", f"Reconnect {p.name} first.", reconnect=True)
    return token


def test_connection(pid: str) -> list[Check]:
    p = platform(pid)
    try:
        token = access_token(pid)
        checks = p.checks(record(pid), token)
    except AccountError as exc:
        if exc.reconnect:
            core.mark_reconnect(pid, exc.friendly.message, p.name)
            checks = [Check("signin", "Sign-in", "fail", exc.friendly.message)]
        else:
            checks = [Check("signin", "Connection", "fail", exc.friendly.message)]
    else:
        if record(pid)["status"] == "reconnect":
            core.clear_problem(pid)
    save(pid, last_check_at=db.now(), last_check=[c.__dict__ for c in checks])
    return checks


def disconnect(pid: str) -> tuple[bool, str]:
    """Cancel the sign-in at the platform where it allows that, then delete it here. The app's ID and secret stay,
    so connecting again is one step; Disconnect is for the sign-in, not the setup."""
    p = platform(pid)
    signin.cancel(pid)
    rec = record(pid)
    revoked, message = False, "Nothing was connected."
    if rec["status"] != "off" or get_secret(pid, "access_token"):
        try:
            revoked, message = p.revoke(rec, get_secret(pid, "access_token"), get_secret(pid, "refresh_token"),
                                        get_secret(pid, "user_token"), rec["client_id"], get_secret(pid, "client_secret"))
        except Exception:  # deleting it here must happen whatever the platform says
            log.exception("cancelling the %s sign-in failed", pid)
            revoked, message = False, f"{p.name} couldn't be reached to cancel the access; ClipMaker has deleted it here."
    core.forget_tokens(pid)
    save(pid, status="off", account_id="", account_name="", account_type="", scopes=[], access_expires_at=None,
         refresh_expires_at=None, expiry_estimated=0, token_made_at=None, connected_at=None, last_refresh_at=None,
         last_check_at=None, last_check=None, problem="", problem_notified=0, expiry_warned_at=None)
    return revoked, message


def forget_app(pid: str) -> dict:
    """Remove the app's client ID and secret too (after Disconnect)."""
    platform(pid)
    put_secret(pid, "client_secret", None)
    return save(pid, client_id="")


def health_tick() -> None:
    """Renew what's due, notice sign-ins that stopped working, and warn a week ahead (brief section 7.3)."""
    for pid in PLATFORMS:
        rec = record(pid)
        if rec["status"] != "connected":
            continue
        p = BY_ID[pid]
        try:
            if p.refreshable and p.refresh_due(rec):
                rec = _refresh(p, rec)
            elif not rec["last_check_at"] or db.now() - rec["last_check_at"] > core.DAY:
                p.identity(access_token(pid))  # a light call: does the platform still accept the sign-in?
                save(pid, last_check_at=db.now())
        except AccountError as exc:
            if exc.reconnect:
                core.mark_reconnect(pid, exc.friendly.message, p.name)
            else:
                log.warning("checking %s: %s", pid, exc.friendly.message)  # offline, say: try again next time
            continue
        rec = record(pid)
        state = core.health(rec, p.refreshable, p.lifetime_text)
        if state.state != "expiring" and rec["expiry_warned_at"]:
            save(pid, expiry_warned_at=None)  # renewed since the warning: warn again next time it gets close
        if state.state == "expiring" and not rec["expiry_warned_at"]:
            from backend.services import notify

            notify.add("account", f"{p.name} sign-in ends soon", state.text, "/accounts")
            save(pid, expiry_warned_at=db.now())


def start_health() -> None:
    core.start_health(health_tick)


def stop_health() -> None:
    core.stop_health()
