"""Phone access (brief section 5.6): turned on and managed from the computer; paired and signed out from the phone.

The management endpoints answer only on the computer (127.0.0.1). The phone server's gate refuses them anyway,
and they check again here."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from backend import db
from backend.api.common import fail
from backend.errors import ClipMakerError
from backend.models import Out
from backend.services import phone

router = APIRouter(prefix="/api/phone", tags=["phone"])

ABOUT = ("Your phone opens ClipMaker in its browser over your home network. Nothing goes to the internet, and "
         "ClipMaker never makes itself reachable from outside your home: it listens only on this computer's home "
         "network address, and only phones on that network can connect. The connection inside your home isn't "
         "encrypted, so turn this on only at home, not on public or shared Wi-Fi.")


class DeviceOut(Out):
    id: int
    name: str
    created_at: float
    last_seen: float
    expires_at: float


class PhoneOut(Out):
    on: bool  # the setting
    running: bool  # the server is listening now
    url: str  # what the phone opens, like http://192.168.1.20:48321
    pin: str  # 6 digits, shown only on the computer
    pairing_paused: bool  # too many wrong PINs: a new PIN is needed
    error: str  # why it couldn't start, if it couldn't
    about: str
    devices: list[DeviceOut]


class PhoneUpdate(BaseModel):
    on: bool


class PairRequest(BaseModel):
    pin: str = Field(..., max_length=12)
    name: str = Field("", max_length=40)


class MeOut(Out):
    phone: bool  # this page came from the phone server
    paired: bool
    name: str = ""
    expires_at: Optional[float] = None


def _computer_only(request: Request) -> None:
    if phone.is_phone_listener(request.scope):
        raise fail("phone_refused", status=403)


def _state() -> PhoneOut:
    return PhoneOut(on=bool(db.get_setting("phone_access")), running=phone.running(), url=phone.url(), pin=phone.pin(),
                    pairing_paused=phone.pairing_paused(), error=phone.error() if not phone.running() else "",
                    about=ABOUT, devices=[DeviceOut(**d) for d in phone.devices()])


@router.get("", response_model=PhoneOut)
def get_phone(request: Request) -> PhoneOut:
    _computer_only(request)
    return _state()


@router.put("", response_model=PhoneOut)
def set_phone(body: PhoneUpdate, request: Request) -> PhoneOut:
    _computer_only(request)
    if body.on:
        db.set_setting("phone_access", True)
        try:
            phone.start(request.app)
        except ClipMakerError as exc:
            db.set_setting("phone_access", False)
            raise fail("not_now", status=409, message=exc.friendly.message) from exc
    else:
        db.set_setting("phone_access", False)
        phone.stop()
    return _state()


@router.post("/pin", response_model=PhoneOut)
def new_pin(request: Request) -> PhoneOut:
    _computer_only(request)
    if not phone.running():
        raise fail("not_now", status=409, message="Phone access is off.")
    phone.new_pin()
    return _state()


@router.get("/qr.svg")
def qr(request: Request) -> Response:
    """The phone's address as a QR code (the PIN is typed on the phone, never put in the code)."""
    import io

    import segno

    _computer_only(request)
    if not phone.running():
        raise fail("not_now", status=409, message="Phone access is off.")
    out = io.BytesIO()
    segno.make(phone.url() + "/pair", error="m").save(out, kind="svg", scale=8, border=2, dark="#000000", light="#ffffff",
                                                      xmldecl=False, svgns=True, title="ClipMaker on your phone")
    return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.delete("/devices/{device_id}", status_code=204)
def sign_out_device(device_id: int, request: Request) -> Response:
    _computer_only(request)
    if not phone.sign_out(device_id):
        raise fail("not_now", status=404, message="That phone isn't signed in.")
    return Response(status_code=204)


# --- from the phone -----------------------------------------------------------------------------------------------


@router.get("/me", response_model=MeOut)
def me(request: Request) -> MeOut:
    if not phone.is_phone_listener(request.scope):
        return MeOut(phone=False, paired=False)
    dev = phone.device(request.cookies.get(phone.COOKIE))
    return MeOut(phone=True, paired=dev is not None, name=dev["name"] if dev else "", expires_at=dev["expires_at"] if dev else None)


@router.post("/pair", response_model=MeOut)
def pair(body: PairRequest, request: Request, response: Response) -> MeOut:
    if not phone.is_phone_listener(request.scope):
        raise fail("not_now", status=404, message="Pairing is for phones.")
    try:
        token = phone.pair(body.pin.strip(), body.name)
    except phone.PairError as exc:
        raise fail("not_now", status=423 if exc.paused else 403, message=exc.message) from exc
    response.set_cookie(phone.COOKIE, token, max_age=phone.SESSION_DAYS * 86400, httponly=True, samesite="strict", path="/")
    dev = phone.device(token)
    return MeOut(phone=True, paired=True, name=dev["name"] if dev else "", expires_at=dev["expires_at"] if dev else None)


@router.post("/signout", status_code=204)
def sign_out_self(request: Request) -> Response:
    if not phone.is_phone_listener(request.scope):
        raise fail("not_now", status=404, message="Signing out is for phones.")
    dev = getattr(request.state, "phone_device", None)
    if dev:
        phone.sign_out(dev["id"])
    out = Response(status_code=204)
    out.delete_cookie(phone.COOKIE, path="/", samesite="strict", httponly=True)
    return out
