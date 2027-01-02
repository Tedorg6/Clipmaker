"""Connected accounts (brief section 7), against the fake platforms on this computer: setting up, signing in with
PKCE through the loopback listener, pasted tokens, Test connection, Disconnect, token health, and that no token or
secret ever reaches the browser, the database or the logs."""

from __future__ import annotations

import json
import re
import sqlite3
import time

import httpx
import pytest

from tests import fake_platforms as fp


@pytest.fixture()
def fake(monkeypatch):
    server = fp.FakePlatforms().start()
    monkeypatch.setenv("CLIPMAKER_TEST_PLATFORMS", server.url)
    fp.STATE.reset()
    yield server
    server.stop()


@pytest.fixture(autouse=True)
def clean_accounts():
    from backend import db
    from backend.services.accounts import PLATFORMS, core, signin

    db.migrate()

    def wipe():
        for pid in PLATFORMS:
            signin.cancel(pid)
            core.forget_tokens(pid)
            core.put_secret(pid, "client_secret", None)
        with db.db() as conn:
            conn.execute("DELETE FROM accounts")

    wipe()
    yield
    wipe()


def _everything_the_browser_saw(client) -> str:
    return json.dumps(client.get("/api/accounts").json())


def _sign_in(client, pid: str) -> dict:
    fp.STATE.auto_approve = True
    started = client.post(f"/api/accounts/{pid}/sign-in").json()
    assert started["status"] == "waiting" and started["auth_url"]
    # The browser: the platform's page sends it back to ClipMaker's one-time listener with a code.
    page = httpx.get(started["auth_url"], follow_redirects=True, timeout=30, trust_env=False)
    assert page.status_code == 200, page.text
    for _ in range(50):
        status = client.get(f"/api/accounts/{pid}/sign-in").json()
        if status["status"] not in ("waiting", "finishing"):
            break
        time.sleep(0.1)
    return {"page": page.text, **status}


def test_youtube_setup_sign_in_test_and_disconnect(client, fake, data_dir):
    card = client.get("/api/accounts/youtube").json()
    assert card["status"] == "off" and card["method"] == "sign_in" and len(card["steps"]) == 6
    assert all(link["url"].startswith("https://console.cloud.google.com/") for s in card["steps"] for link in s["links"])

    # Signing in needs the app's client ID and secret first.
    refused = client.post("/api/accounts/youtube/sign-in")
    assert refused.status_code == 400 and "client id" in refused.json()["detail"]["message"].lower()

    card = client.put("/api/accounts/youtube/app", json={"client_id": fp.CLIENT_ID, "client_secret": fp.CLIENT_SECRET}).json()
    assert card["client_id"] == fp.CLIENT_ID and card["has_client_secret"] is True
    assert fp.CLIENT_SECRET not in json.dumps(card)
    card = client.put("/api/accounts/youtube/steps", json={"steps": ["project", "apis", "nonsense"]}).json()
    assert [s["id"] for s in card["steps"] if s["done"]] == ["project", "apis"]

    started = client.post("/api/accounts/youtube/sign-in").json()
    url = started["auth_url"]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+", started["redirect_uri"])
    assert "code_challenge_method=S256" in url and "access_type=offline" in url
    assert "youtube.upload" in url and "yt-analytics.readonly" in url and fp.CLIENT_SECRET not in url

    done = _sign_in(client, "youtube")
    assert done["status"] == "done", done
    assert "Connected as Maker Studio" in done["page"]
    card = done["account"]
    assert card["status"] == "connected" and card["account_name"] == "Maker Studio"
    assert card["token"]["state"] == "ok" and all(s["granted"] for s in card["scopes"])

    # No token or secret anywhere the browser, the database or the logs can see.
    tokens = [t for t in fp.STATE.access] + [t for t in fp.STATE.refresh] + [fp.CLIENT_SECRET]
    seen = _everything_the_browser_saw(client)
    dump = "\n".join(sqlite3.connect(data_dir / "clipmaker.db").iterdump())
    logs = "".join(p.read_text(errors="ignore") for p in (data_dir / "logs").glob("*.log")) if (data_dir / "logs").exists() else ""
    for t in tokens:
        assert t not in seen and t not in dump and t not in logs

    checks = client.post("/api/accounts/youtube/test").json()["checks"]
    states = {c["id"]: c["state"] for c in checks}
    assert states["permissions"] == "ok" and states["account"] == "ok" and states["stats"] == "ok"
    assert "lifetime" not in states  # published app: nothing to warn about

    gone = client.post("/api/accounts/youtube/disconnect").json()
    assert gone["revoked"] is True and "cancelled" in gone["message"]
    assert gone["account"]["status"] == "off" and gone["account"]["has_client_secret"] is True  # setup stays
    assert fp.STATE.revoked and fp.STATE.refresh == {}
    from backend.services.accounts import core

    assert core.get_secret("youtube", "access_token") is None and core.get_secret("youtube", "refresh_token") is None


def test_pkce_and_state_are_checked(client, fake):
    client.put("/api/accounts/youtube/app", json={"client_id": fp.CLIENT_ID, "client_secret": fp.CLIENT_SECRET})
    started = client.post("/api/accounts/youtube/sign-in").json()
    redirect = started["redirect_uri"]
    # Another page guessing at the listener gets nowhere without the state ClipMaker made.
    forged = httpx.get(redirect, params={"code": "code-forged", "state": "guess"}, trust_env=False, timeout=10)
    assert forged.status_code == 400
    assert client.get("/api/accounts/youtube/sign-in").json()["status"] == "waiting"
    assert httpx.get(redirect + "/elsewhere", trust_env=False, timeout=10).status_code == 404
    # A code that wasn't made for this sign-in's verifier is refused by the platform (PKCE).
    from urllib.parse import parse_qs, urlsplit

    state = parse_qs(urlsplit(started["auth_url"]).query)["state"][0]
    fp.STATE.codes["code-other"] = {"challenge": "not-this-one", "method": "s256", "redirect_uri": redirect,
                                    "scope": "", "platform": "Google"}
    page = httpx.get(redirect, params={"code": "code-other", "state": state}, trust_env=False, timeout=30)
    assert "Not connected" in page.text
    status = client.get("/api/accounts/youtube/sign-in").json()
    assert status["status"] == "failed" and "Google said no" in status["message"]
    assert status["account"]["status"] == "off"


def test_denying_access_and_cancelling(client, fake):
    client.put("/api/accounts/youtube/app", json={"client_id": fp.CLIENT_ID, "client_secret": fp.CLIENT_SECRET})
    started = client.post("/api/accounts/youtube/sign-in").json()
    from urllib.parse import parse_qs, urlsplit

    state = parse_qs(urlsplit(started["auth_url"]).query)["state"][0]
    page = httpx.get(started["redirect_uri"], params={"error": "access_denied", "state": state}, trust_env=False, timeout=10)
    assert "didn't allow access" in page.text
    assert client.get("/api/accounts/youtube/sign-in").json()["status"] == "failed"

    started = client.post("/api/accounts/youtube/sign-in").json()
    assert client.delete("/api/accounts/youtube/sign-in").json()["status"] == "none"
    time.sleep(1.5)  # the listener stops within a second
    with pytest.raises(httpx.HTTPError):
        httpx.get(started["redirect_uri"], params={"code": "x", "state": "y"}, trust_env=False, timeout=3)


def test_google_testing_mode_warns_and_a_revoked_sign_in_asks_to_reconnect(client, fake):
    from backend import db
    from backend.services import accounts
    from backend.services.accounts import core

    client.put("/api/accounts/youtube/app", json={"client_id": fp.CLIENT_ID, "client_secret": fp.CLIENT_SECRET})
    fp.STATE.testing_mode = True
    card = _sign_in(client, "youtube")["account"]
    assert card["token"]["state"] == "expiring" and "Testing" in card["token"]["text"]
    assert client.get("/api/accounts").json()["attention"] == 1
    checks = {c["id"]: c for c in client.post("/api/accounts/youtube/test").json()["checks"]}
    assert checks["lifetime"]["state"] == "warn" and "Publish app" in checks["lifetime"]["detail"]

    # The access token runs out; ClipMaker renews it before using it.
    old = core.get_secret("youtube", "access_token")
    core.save("youtube", access_expires_at=db.now() + 10)
    assert accounts.access_token("youtube") != old

    # Then the user removes access at Google: the next renewal fails, the card says Reconnect, Autopilot pauses.
    fp.STATE.refresh.clear()
    core.save("youtube", access_expires_at=db.now() + 10)
    with pytest.raises(core.AccountError) as err:
        accounts.access_token("youtube")
    assert err.value.reconnect
    card = client.get("/api/accounts/youtube").json()
    assert card["status"] == "reconnect" and card["autopilot_paused"] is True
    assert "no longer accepts" in card["token"]["text"]

    # Reconnecting clears it.
    fp.STATE.testing_mode = False
    card = _sign_in(client, "youtube")["account"]
    assert card["status"] == "connected" and card["autopilot_paused"] is False and card["token"]["state"] == "ok"


def test_health_tick_notifies_once_and_warns_a_week_ahead(client, fake, monkeypatch):
    from backend import config, db
    from backend.services import accounts
    from backend.services.accounts import core

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(core.notify, "add", lambda kind, title, body="", link="/": sent.append((title, link)))
    monkeypatch.setattr(config, "DESKTOP", True)
    client.put("/api/accounts/tiktok/app", json={"client_id": fp.TIKTOK_KEY, "client_secret": fp.TIKTOK_SECRET})
    card = _sign_in(client, "tiktok")["account"]
    assert card["status"] == "connected" and card["account_name"] == "maker"

    # Nothing due: the tick only checks the platform still accepts the sign-in.
    accounts.health_tick()
    assert sent == []

    # The refresh token is near its end (renewing moves it on, as TikTok's rotating refresh tokens do).
    old_refresh = core.get_secret("tiktok", "refresh_token")
    core.save("tiktok", access_expires_at=db.now() + 60)
    accounts.health_tick()
    assert core.get_secret("tiktok", "refresh_token") != old_refresh  # rotated and stored
    assert sent == []

    # A sign-in that can't be renewed and ends in 3 days: one warning, not one per tick.
    core.save("tiktok", refresh_expires_at=db.now() + 3 * core.DAY)
    fp.STATE.refresh_fails = False
    monkeypatch.setattr(accounts.BY_ID["tiktok"], "refresh_due", lambda rec: False)
    core.save("tiktok", last_check_at=db.now())
    accounts.health_tick()
    accounts.health_tick()
    assert sent == [("TikTok sign-in ends soon", "/accounts")]

    # Renewal fails for good: Reconnect, notified once.
    fp.STATE.refresh_fails = True
    monkeypatch.setattr(accounts.BY_ID["tiktok"], "refresh_due", lambda rec: True)
    accounts.health_tick()
    accounts.health_tick()
    assert sent[1:] == [("Reconnect TikTok", "/accounts")]
    assert client.get("/api/accounts/tiktok").json()["status"] == "reconnect"


def test_health_tick_offline_is_not_a_reconnect(client, fake, monkeypatch):
    from backend import db
    from backend.services import accounts
    from backend.services.accounts import core

    client.put("/api/accounts/tiktok/app", json={"client_id": fp.TIKTOK_KEY, "client_secret": fp.TIKTOK_SECRET})
    _sign_in(client, "tiktok")
    core.save("tiktok", last_check_at=db.now() - 2 * core.DAY)
    monkeypatch.setenv("CLIPMAKER_TEST_PLATFORMS", "http://127.0.0.1:9")  # the internet is gone
    accounts.health_tick()
    card = client.get("/api/accounts/tiktok").json()
    assert card["status"] == "connected"


def test_instagram_pasted_token(client, fake, data_dir):
    card = client.get("/api/accounts/instagram").json()
    assert card["method"] == "paste" and card["client_id_label"] == "" and "https" in card["redirect_hint"]
    assert all(link["url"].startswith("https://developers.facebook.com/") for s in card["steps"] for link in s["links"])

    bad = client.post("/api/accounts/instagram/token", json={"token": "IGAAnotAKnownTokenAtAll00000"})
    assert bad.status_code == 400 and "no longer accepts" in bad.json()["detail"]["message"]
    assert client.get("/api/accounts/instagram").json()["status"] == "off"

    out = client.post("/api/accounts/instagram/token", json={"token": "  " + fp.IG_TOKEN + "\n"}).json()
    card = out["account"]
    assert card["status"] == "connected" and card["account_name"] == "@maker.studio"
    assert card["account_type"] == "Creator account" and card["token"]["estimated"] is True
    assert "from tomorrow" in card["token"]["text"]
    assert fp.IG_TOKEN not in _everything_the_browser_saw(client)
    assert fp.IG_TOKEN not in "\n".join(sqlite3.connect(data_dir / "clipmaker.db").iterdump())

    checks = {c["id"]: c for c in client.post("/api/accounts/instagram/test").json()["checks"]}
    assert checks["account"]["state"] == "ok"
    assert checks["limit"]["detail"] == "97 of 100 posts left in the last 24 hours."
    assert checks["permissions"]["state"] == "ok"

    # A day later Instagram allows renewing it, and then says exactly how long it lasts.
    from backend import db
    from backend.services import accounts
    from backend.services.accounts import core

    fp.STATE.ig_refreshable = True
    core.save("instagram", token_made_at=db.now() - 26 * 3600)
    accounts.health_tick()
    card = client.get("/api/accounts/instagram").json()
    assert card["token"]["estimated"] is False and "every week" in card["token"]["text"]
    assert core.get_secret("instagram", "access_token") != fp.IG_TOKEN

    gone = client.post("/api/accounts/instagram/disconnect").json()
    assert gone["revoked"] is False and "Apps and websites" in gone["message"]
    assert core.get_secret("instagram", "access_token") is None


def test_instagram_personal_account_is_refused(client, fake):
    fp.STATE.ig_account_type = "PERSONAL"
    bad = client.post("/api/accounts/instagram/token", json={"token": fp.IG_TOKEN})
    assert bad.status_code == 400 and "professional account" in bad.json()["detail"]["message"]


def test_facebook_page_from_a_user_token(client, fake):
    refused = client.post("/api/accounts/facebook/token", json={"token": fp.FB_USER_TOKEN})
    assert refused.status_code == 400 and "app id" in refused.json()["detail"]["message"].lower()
    client.put("/api/accounts/facebook/app", json={"client_id": fp.META_APP_ID, "client_secret": fp.META_SECRET})

    # Two Pages: the user picks one.
    fp.STATE.fb_pages = [{"id": "5550001", "name": "Maker's Page"}, {"id": "5550002", "name": "Side Project"}]
    out = client.post("/api/accounts/facebook/token", json={"token": fp.FB_USER_TOKEN}).json()
    assert [p["name"] for p in out["pages"]] == ["Maker's Page", "Side Project"]
    assert out["account"]["status"] == "off"
    card = client.post("/api/accounts/facebook/page", json={"page_id": "5550002"}).json()
    assert card["status"] == "connected" and card["account_name"] == "Side Project"
    assert card["token"]["access_expires_at"] is None and card["token"]["ends_at"] is not None  # data access: 90 days
    assert "doesn't run out" in card["token"]["text"]
    assert not any(t in _everything_the_browser_saw(client) for t in [*fp.STATE.fb_page_tokens.values(), fp.META_SECRET])

    checks = {c["id"]: c for c in client.post("/api/accounts/facebook/test").json()["checks"]}
    assert checks["account"]["state"] == "ok" and checks["permissions"]["state"] == "ok"

    gone = client.post("/api/accounts/facebook/disconnect").json()
    assert gone["revoked"] is True and gone["account"]["status"] == "off"
    # The app's details go only when asked, and only once disconnected.
    card = client.delete("/api/accounts/facebook/app").json()
    assert card["client_id"] == "" and card["has_client_secret"] is False


def test_nothing_reaches_a_real_platform_and_phones_cant_see_accounts(client):
    from backend.services import phone
    from backend.services.accounts import core

    assert core.endpoint("https://oauth2.googleapis.com/token").startswith("http://127.0.0.1:9/")
    for path in ("/api/accounts", "/api/accounts/youtube", "/api/accounts/youtube/sign-in"):
        assert not phone.allowed("GET", path)
    assert not phone.allowed("POST", "/api/accounts/instagram/token")


def test_logs_hide_tokens():
    from backend.logsetup import redact

    line = "GET https://graph.instagram.com/v25.0/me?fields=x&access_token=IGAAsecret123 Authorization: Bearer ya29.secret"
    hidden = redact(line)
    assert "IGAAsecret123" not in hidden and "ya29.secret" not in hidden


def test_secrets_file_is_private_and_moves_with_the_data(data_dir):
    import os
    import stat

    from backend.services import datafolder, secrets

    secrets.put("youtube.client_secret", "value-1")
    path = data_dir / ".secrets.json"
    assert path.exists() and json.loads(path.read_text()) == {"youtube.client_secret": "value-1"}
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert ".secrets.json" in datafolder.FILES
    with pytest.raises(ValueError):
        secrets.put("../escape", "x")
    secrets.delete("youtube.client_secret")
    assert not path.exists()
