"""Phone access (brief section 5.6): off by default, home network only, a PIN to pair, 7-day sessions, only the
simple parts of the app, a device list with Sign out, and off means the server is gone at once."""

from __future__ import annotations

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import db
from backend.services import phone

PHONE = ("192.168.1.20", 48321)


@pytest.fixture(autouse=True)
def clean():
    yield
    phone.stop()
    with db.db() as conn:
        conn.execute("DELETE FROM phone_devices")
    db.set_setting("phone_access", False)


@pytest.fixture()
def listening(client, monkeypatch):
    """The phone server as the app sees it, without a real socket: requests to PHONE come in 'on' it."""
    monkeypatch.setattr(phone, "_server", object())
    monkeypatch.setattr(phone, "_address", PHONE)
    monkeypatch.setattr(phone, "_pin", "123456")
    monkeypatch.setattr(phone, "_wrong", 0)
    monkeypatch.setattr(phone, "_paused", False)
    return client.app


def _phone(app, ip="192.168.1.31") -> TestClient:
    return TestClient(app, base_url=f"http://{PHONE[0]}:{PHONE[1]}", client=(ip, 50000))


def test_off_by_default(client):
    r = client.get("/api/phone")
    assert r.status_code == 200
    body = r.json()
    assert body["on"] is False and body["running"] is False and body["pin"] == "" and body["devices"] == []
    assert "never makes itself reachable from outside your home" in body["about"]
    assert client.get("/api/phone/me").json() == {"phone": False, "paired": False, "name": "", "expires_at": None}


def test_only_the_simple_parts_are_allowed():
    ok = [("GET", "/api/projects"), ("GET", "/api/projects/3/events"), ("POST", "/api/projects"),
          ("POST", "/api/projects/upload"), ("GET", "/api/clips/7/timeline"), ("PUT", "/api/clips/7/timeline"),
          ("POST", "/api/clips/7/timeline-captions"), ("GET", "/api/clips/7/download"), ("POST", "/api/clips/7/export"),
          ("GET", "/api/media/3/clips/a.mp4"), ("PUT", "/api/clips/7/post-text/youtube"), ("HEAD", "/api/clips/7/download"),
          ("GET", "/api/settings"), ("POST", "/api/phone/signout")]
    refused = [("PUT", "/api/settings"), ("PUT", "/api/settings/api-key"), ("DELETE", "/api/settings/api-key"),
               ("POST", "/api/settings/test-key"), ("DELETE", "/api/projects/3"), ("DELETE", "/api/clips/7"),
               ("DELETE", "/api/queue/3"), ("DELETE", "/api/exports/4"), ("DELETE", "/api/assets/2"), ("POST", "/api/desktop/move"), ("POST", "/api/tools/open-folder/data"),
               ("POST", "/api/storage/cleanup"), ("POST", "/api/setup/start"), ("PUT", "/api/watch-folder"),
               ("PUT", "/api/brand-kit"), ("GET", "/api/phone"), ("PUT", "/api/phone"), ("GET", "/api/phone/qr.svg"),
               ("DELETE", "/api/phone/devices/1"), ("POST", "/api/phone/pin"), ("POST", "/api/health/fix/ffmpeg"),
               ("GET", "/api/clips/7/../../settings"), ("GET", "/api/projectsX")]
    for m, p in ok:
        assert phone.allowed(m, p), (m, p)
    for m, p in refused:
        assert not phone.allowed(m, p), (m, p)


def test_only_home_network_addresses():
    assert phone.client_ok("192.168.0.9") and phone.client_ok("10.1.2.3") and phone.client_ok("172.20.0.5")
    assert phone.client_ok("::ffff:192.168.0.9")
    for ip in ("8.8.8.8", "100.64.0.1", "172.32.0.1", "2001:db8::1", "", None, "testclient"):
        assert not phone.client_ok(ip), ip
    assert phone._home("192.168.1.2") and not phone._home("127.0.0.1") and not phone._home("8.8.8.8")


def test_the_test_address_can_only_be_this_computer(monkeypatch):
    monkeypatch.setenv("CLIPMAKER_PHONE_ADDRESS", "127.0.0.1")
    assert phone.lan_address() == "127.0.0.1"
    monkeypatch.setenv("CLIPMAKER_PHONE_ADDRESS", "0.0.0.0")
    assert phone.lan_address() is None
    monkeypatch.setenv("CLIPMAKER_PHONE_ADDRESS", "203.0.113.5")
    assert phone.lan_address() is None


def test_pairing_a_phone_and_what_it_can_reach(listening):
    ph = _phone(listening)
    # Before pairing: the page itself loads (to show the pairing screen), the API doesn't.
    assert ph.get("/").status_code == 200
    r = ph.get("/api/projects")
    assert r.status_code == 401 and r.json()["detail"]["code"] == "phone_pair"
    assert ph.get("/api/phone/me").json()["paired"] is False
    assert ph.get("/openapi.json").status_code == 404
    # A wrong PIN, then the right one.
    r = ph.post("/api/phone/pair", json={"pin": "000000", "name": "My phone"})
    assert r.status_code == 403 and "4 tries left" in r.json()["detail"]["message"]
    r = ph.post("/api/phone/pair", json={"pin": "123456", "name": "My phone"})
    assert r.status_code == 200 and r.json()["paired"] is True
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age=604800" in cookie
    assert phone.pin() != "123456"  # one PIN pairs one phone
    # Paired: the simple parts work, the rest doesn't.
    assert ph.get("/api/projects").status_code == 200
    me = ph.get("/api/phone/me").json()
    assert me["paired"] and me["name"] == "My phone" and me["expires_at"] - time.time() > 6.9 * 86400
    for method, path in [("PUT", "/api/settings"), ("GET", "/api/phone"), ("DELETE", "/api/projects/1"),
                         ("POST", "/api/settings/test-key")]:
        r = ph.request(method, path, json={})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "phone_refused", (method, path)
    # The computer lists it and can sign it out.
    with TestClient(listening) as pc:
        devices = pc.get("/api/phone").json()["devices"]
        assert [d["name"] for d in devices] == ["My phone"]
        assert pc.delete(f"/api/phone/devices/{devices[0]['id']}").status_code == 204
    assert ph.get("/api/projects").status_code == 401


def test_requests_must_really_come_from_the_home_network(listening):
    ph = _phone(listening)
    ph.post("/api/phone/pair", json={"pin": "123456", "name": "p"})
    assert ph.get("/api/projects").status_code == 200
    # The same session from an outside address, with another Host, or from another website: refused.
    outside = _phone(listening, ip="203.0.113.9")
    outside.cookies = ph.cookies
    assert outside.get("/api/projects").status_code == 403
    assert ph.get("/api/projects", headers={"host": "evil.example"}).status_code == 403
    assert ph.get("/api/projects", headers={"origin": "http://evil.example"}).status_code == 403
    assert ph.post("/api/projects", json={}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    # Pairing and phone endpoints don't answer on the computer's own address.
    with TestClient(listening) as pc:
        assert pc.post("/api/phone/pair", json={"pin": phone.pin()}).status_code == 404


def test_too_many_wrong_pins_pause_pairing_until_a_new_pin(listening):
    ph = _phone(listening)
    for _ in range(phone.MAX_WRONG - 1):
        assert ph.post("/api/phone/pair", json={"pin": "999999"}).status_code == 403
    r = ph.post("/api/phone/pair", json={"pin": "999999"})
    assert r.status_code == 423 and "New PIN" in r.json()["detail"]["message"]
    # Even the right PIN is refused now.
    assert ph.post("/api/phone/pair", json={"pin": "123456"}).status_code == 423
    with TestClient(listening) as pc:
        fresh = pc.post("/api/phone/pin").json()
    assert fresh["pairing_paused"] is False and len(fresh["pin"]) == 6 and fresh["pin"].isdigit()
    assert ph.post("/api/phone/pair", json={"pin": fresh["pin"]}).status_code == 200


def test_sessions_end_after_seven_days(listening, monkeypatch):
    ph = _phone(listening)
    ph.post("/api/phone/pair", json={"pin": "123456", "name": "p"})
    assert ph.get("/api/projects").status_code == 200
    real = time.time
    monkeypatch.setattr(phone.time, "time", lambda: real() + 7 * 86400 + 5)
    assert ph.get("/api/projects").status_code == 401
    assert phone.devices() == []


def test_a_phone_can_sign_itself_out(listening):
    ph = _phone(listening)
    ph.post("/api/phone/pair", json={"pin": "123456", "name": "p"})
    r = ph.post("/api/phone/signout")
    assert r.status_code == 204 and 'clipmaker_phone=""' in r.headers["set-cookie"]
    assert phone.devices() == []


def test_a_real_server_that_stops_at_once(client, monkeypatch):
    """Turned on from Settings it listens on the home network address; turned off, it's gone immediately, open
    connections included. (Bound to this computer here, as the test address allows.)"""
    monkeypatch.setenv("CLIPMAKER_PHONE_ADDRESS", "127.0.0.1")
    r = client.put("/api/phone", json={"on": True})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["on"] and state["running"] and state["url"].startswith("http://127.0.0.1:") and len(state["pin"]) == 6
    svg = client.get("/api/phone/qr.svg")
    assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml") and b"<svg" in svg.content
    with httpx.Client(base_url=state["url"], timeout=5) as ph:  # keeps its connection open
        assert ph.get("/").status_code == 200
        assert ph.get("/api/projects").status_code == 401
        assert ph.post("/api/phone/pair", json={"pin": state["pin"], "name": "Real"}).status_code == 200
        assert ph.get("/api/projects").status_code == 200
        t = time.monotonic()
        off = client.put("/api/phone", json={"on": False}).json()
        assert time.monotonic() - t < 3
        assert off["on"] is False and off["running"] is False and off["url"] == ""
        with pytest.raises(httpx.TransportError):
            ph.get("/api/projects")
    with pytest.raises(httpx.TransportError):
        httpx.get(state["url"] + "/", timeout=2)
    # The same address comes back next time, so a bookmark on the phone keeps working.
    again = client.put("/api/phone", json={"on": True}).json()
    assert again["url"] == state["url"]


def test_turning_off_cuts_busy_and_idle_connections(client, monkeypatch):
    """A page's live updates (a stream that never ends by itself) and an idle keep-alive connection both end when
    phone access is turned off; neither keeps a phone talking to a server that is off."""
    import threading

    monkeypatch.setenv("CLIPMAKER_PHONE_ADDRESS", "127.0.0.1")
    state = client.put("/api/phone", json={"on": True}).json()
    with httpx.Client(base_url=state["url"], timeout=5) as idle, httpx.Client(base_url=state["url"], timeout=60) as busy:
        assert idle.post("/api/phone/pair", json={"pin": state["pin"], "name": "Real"}).status_code == 200
        busy.cookies = idle.cookies
        opened, ended = threading.Event(), threading.Event()

        def listen() -> None:
            try:
                with busy.stream("GET", "/api/exports/events") as r:
                    assert r.status_code == 200
                    for _ in r.iter_raw():
                        opened.set()
            except httpx.TransportError:
                pass
            finally:
                ended.set()

        threading.Thread(target=listen, daemon=True).start()
        assert opened.wait(5)
        assert idle.get("/api/projects").status_code == 200  # the idle one has just been used
        t = time.monotonic()
        assert client.put("/api/phone", json={"on": False}).json()["running"] is False
        assert ended.wait(5), "the live updates stream stayed open"
        assert time.monotonic() - t < 5
        with pytest.raises(httpx.TransportError):
            idle.get("/api/projects")


def test_turning_off_doesnt_log_the_cut_connections_as_errors(monkeypatch):
    import asyncio
    import logging

    f = phone._QuietStop()
    cut = logging.LogRecord("uvicorn.error", logging.ERROR, "", 0, "Cancel %s running task(s), timeout graceful shutdown exceeded", (1,), None)
    try:
        raise asyncio.CancelledError()
    except asyncio.CancelledError:
        import sys

        cancelled = logging.LogRecord("uvicorn.error", logging.ERROR, "", 0, "Exception in ASGI application", (), sys.exc_info())
    other = logging.LogRecord("uvicorn.error", logging.ERROR, "", 0, "something else broke", (), None)
    assert f.filter(cut) and f.filter(cancelled) and f.filter(other)  # kept while phone access is running
    monkeypatch.setattr(phone, "_stopping", True)
    assert not f.filter(cut) and not f.filter(cancelled) and f.filter(other)
