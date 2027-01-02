"""The Accounts screen (brief section 7): one card per platform, the setup guide, signing in, testing, disconnecting.

Nothing here ever sends a token or secret to the browser: only whether one is saved. A phone can't reach any of
it (these paths aren't in the phone's allow-list).
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.api.common import fail_with
from backend.models import Out
from backend.services import accounts, secrets
from backend.services.accounts import core, signin
from backend.services.accounts.core import AccountError

router = APIRouter(prefix="/api/accounts", tags=["accounts"])

PlatformId = Literal["youtube", "instagram", "facebook", "tiktok"]

ABOUT = ("ClipMaker uses each platform's official API with your own developer app, so it can only do what the "
         "platform allows your app to do. It never likes, follows, comments or sends messages, and never posts to "
         "accounts you don't own. Sign-ins and app secrets stay in your system's keychain and go only to the "
         "platform they belong to.")


class LinkOut(Out):
    label: str
    url: str


class StepOut(Out):
    id: str
    text: str
    links: list[LinkOut]
    done: bool


class CheckOut(Out):
    id: str
    label: str
    state: Literal["ok", "warn", "fail", "info"]
    detail: str


class ScopeOut(Out):
    scope: str
    means: str
    granted: bool


class TokenOut(Out):
    state: Literal["ok", "expiring", "reconnect", "off"]
    text: str
    access_expires_at: Optional[float] = None
    ends_at: Optional[float] = None  # when it ends for good unless renewed or reconnected
    estimated: bool = False


class AccountOut(Out):
    platform: PlatformId
    name: str
    method: Literal["sign_in", "paste"]
    status: Literal["off", "connected", "reconnect"]
    account_name: str
    account_type: str
    connected_at: Optional[float] = None
    allowed: list[str]
    limits: str
    token: TokenOut
    scopes: list[ScopeOut]
    client_id_label: str
    client_secret_label: str
    paste_label: str
    client_id: str
    has_client_secret: bool
    redirect_hint: str
    console: LinkOut
    steps: list[StepOut]
    last_check_at: Optional[float] = None
    last_check: Optional[list[CheckOut]] = None
    problem: str
    autopilot_paused: bool
    signing_in: bool


class AccountsOut(Out):
    accounts: list[AccountOut]
    storage: Literal["keychain", "file"]
    attention: int  # cards that need the user: reconnect, or a sign-in ending within a week
    about: str


class AppIn(BaseModel):
    client_id: Optional[str] = Field(None, max_length=300)
    client_secret: Optional[str] = Field(None, max_length=500)


class StepsIn(BaseModel):
    steps: list[str] = Field(default_factory=list, max_length=20)


class SignInOut(Out):
    status: Literal["none", "waiting", "finishing", "done", "failed", "cancelled", "expired"]
    message: str
    auth_url: str
    redirect_uri: str
    expires_at: Optional[float] = None
    account: AccountOut


class PasteIn(BaseModel):
    token: str = Field(..., max_length=4000)


class PageOut(Out):
    id: str
    name: str


class PasteOut(Out):
    account: AccountOut
    pages: list[PageOut]


class PageIn(BaseModel):
    page_id: str = Field(..., pattern=r"^\d{1,30}$")


class TestOut(Out):
    checks: list[CheckOut]
    account: AccountOut


class DisconnectOut(Out):
    revoked: bool
    message: str
    account: AccountOut


def account_out(pid: str) -> AccountOut:
    p = accounts.platform(pid)
    rec = accounts.record(pid)
    health = core.health(rec, p.refreshable, p.lifetime_text)
    granted = rec["scopes"] or []
    flow = signin.get(pid)
    done_steps = set(rec["steps"])
    ends = rec["refresh_expires_at"] or (None if p.refreshable else rec["access_expires_at"])
    return AccountOut(
        platform=pid, name=p.name, method=p.method, status=rec["status"], account_name=rec["account_name"],
        account_type=rec["account_type"], connected_at=rec["connected_at"], allowed=p.allowed,
        limits=p.limits_text(),
        token=TokenOut(state=health.state, text=health.text, access_expires_at=rec["access_expires_at"],
                       ends_at=ends if rec["status"] != "off" else None, estimated=bool(rec["expiry_estimated"])),
        scopes=[ScopeOut(scope=s, means=m, granted=s in granted) for s, m in p.scopes_needed.items()],
        client_id_label=p.client_id_label, client_secret_label=p.client_secret_label, paste_label=p.paste_label,
        client_id=rec["client_id"], has_client_secret=bool(p.client_secret_label and core.get_secret(pid, "client_secret")),
        redirect_hint=p.redirect_hint, console=LinkOut(label=p.console[0], url=p.console[1]),
        steps=[StepOut(id=s.id, text=s.text, links=[LinkOut(label=a, url=b) for a, b in s.links], done=s.id in done_steps)
               for s in p.steps],
        last_check_at=rec["last_check_at"],
        last_check=[CheckOut(**c) for c in rec["last_check"]] if rec["last_check"] else None,
        problem=rec["problem"], autopilot_paused=bool(rec["autopilot_paused"]),
        signing_in=bool(flow and flow.status in ("waiting", "finishing")),
    )


def _run(fn, *args):
    try:
        return fn(*args)
    except AccountError as exc:
        raise fail_with(exc.friendly, status=502 if exc.code == "platform_unreachable" else 400) from None


@router.get("", response_model=AccountsOut)
def list_accounts() -> AccountsOut:
    cards = [account_out(pid) for pid in accounts.PLATFORMS]
    return AccountsOut(accounts=cards, storage=secrets.storage_kind(), about=ABOUT,
                       attention=sum(1 for c in cards if c.token.state in ("reconnect", "expiring")))


@router.get("/{pid}", response_model=AccountOut)
def get_account(pid: PlatformId) -> AccountOut:
    return account_out(pid)


@router.put("/{pid}/app", response_model=AccountOut)
def save_app(pid: PlatformId, body: AppIn) -> AccountOut:
    _run(accounts.save_app, pid, body.client_id, body.client_secret)
    return account_out(pid)


@router.delete("/{pid}/app", response_model=AccountOut)
def forget_app(pid: PlatformId) -> AccountOut:
    if accounts.record(pid)["status"] != "off":
        raise fail_with(AccountError("not_now", "Disconnect first, then remove the app's details.").friendly)
    accounts.forget_app(pid)
    return account_out(pid)


@router.put("/{pid}/steps", response_model=AccountOut)
def save_steps(pid: PlatformId, body: StepsIn) -> AccountOut:
    accounts.save_steps(pid, body.steps)
    return account_out(pid)


def _sign_in_out(pid: str) -> SignInOut:
    flow = signin.get(pid)
    if flow is None:
        return SignInOut(status="none", message="", auth_url="", redirect_uri="", account=account_out(pid))
    waiting = flow.status in ("waiting", "finishing")
    return SignInOut(status=flow.status, message=flow.message, auth_url=flow.auth_url if waiting else "",
                     redirect_uri=flow.redirect_uri, expires_at=flow.expires_at if waiting else None,
                     account=account_out(pid))


@router.post("/{pid}/sign-in", response_model=SignInOut)
def start_sign_in(pid: PlatformId) -> SignInOut:
    _run(accounts.start_sign_in, pid)
    return _sign_in_out(pid)


@router.get("/{pid}/sign-in", response_model=SignInOut)
def sign_in_status(pid: PlatformId) -> SignInOut:
    return _sign_in_out(pid)


@router.delete("/{pid}/sign-in", response_model=SignInOut)
def cancel_sign_in(pid: PlatformId) -> SignInOut:
    signin.cancel(pid)
    return _sign_in_out(pid)


@router.post("/{pid}/token", response_model=PasteOut)
def paste_token(pid: PlatformId, body: PasteIn) -> PasteOut:
    result = _run(accounts.connect_paste, pid, body.token)
    return PasteOut(account=account_out(pid), pages=[PageOut(**pg) for pg in result["pages"]])


@router.post("/facebook/page", response_model=AccountOut)
def choose_page(body: PageIn) -> AccountOut:
    _run(accounts.choose_page, body.page_id)
    return account_out("facebook")


@router.post("/{pid}/test", response_model=TestOut)
def test_connection(pid: PlatformId) -> TestOut:
    checks = accounts.test_connection(pid)
    return TestOut(checks=[CheckOut(**c.__dict__) for c in checks], account=account_out(pid))


@router.post("/{pid}/disconnect", response_model=DisconnectOut)
def disconnect(pid: PlatformId) -> DisconnectOut:
    revoked, message = accounts.disconnect(pid)
    return DisconnectOut(revoked=revoked, message=message, account=account_out(pid))
