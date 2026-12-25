"""The web server: it only answers this computer, refuses other websites, and its basic endpoints work."""


def test_ping_and_settings(client):
    assert client.get("/api/ping").json()["ok"] is True
    s = client.get("/api/settings").json()
    assert s["picking_mode"] == "free"
    assert s["has_api_key"] is False
    assert "api_key" not in s


def test_other_hosts_are_refused(client):
    r = client.get("/api/settings", headers={"host": "evil.example.com"})
    assert r.status_code == 403
    # DNS rebinding: a hostile name pointing at 127.0.0.1 still sends its own Host header.
    r = client.get("/api/settings", headers={"host": "rebind.attacker.test:8765"})
    assert r.status_code == 403


def test_other_websites_cannot_send_commands(client):
    r = client.put("/api/settings", json={"language": "de"}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403
    r = client.put("/api/settings", json={"language": "de"}, headers={"sec-fetch-site": "cross-site"})
    assert r.status_code == 403
    assert client.get("/api/settings").json()["language"] != "de"


def test_same_origin_requests_work(client):
    r = client.put("/api/settings", json={"language": "es"}, headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"})
    assert r.status_code == 200 and r.json()["language"] == "es"
    r = client.put("/api/settings", json={"language": "it"})
    assert r.status_code == 200 and r.json()["language"] == "it"
    client.put("/api/settings", json={"language": "auto"})


def test_api_key_is_never_sent_back(client, data_dir):
    r = client.put("/api/settings/api-key", json={"key": "sk-ant-test-1234567890abcdef"})
    assert r.status_code == 200
    body = r.text
    assert "sk-ant-test" not in body
    assert r.json()["has_api_key"] is True
    assert "sk-ant-test" not in client.get("/api/settings").text
    key_file = data_dir / ".api_key"
    assert key_file.exists()
    import os, stat, sys
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
    assert client.delete("/api/settings/api-key").json()["has_api_key"] is False
    assert not key_file.exists()


def test_bad_links_get_friendly_errors(client):
    r = client.post("/api/inspect", json={"url": "hello"}).json()
    assert r["ok"] is False and r["error"]["code"] == "not_a_link"
    assert r["error"]["title"] and r["error"]["action_label"]
    r = client.post("/api/inspect", json={"url": "http://192.168.1.1/admin"}).json()
    assert r["error"]["code"] == "unsafe_link"


def test_projects_list_and_missing_ones_404(client):
    assert isinstance(client.get("/api/projects").json(), list)
    r = client.get("/api/projects/99999")
    assert r.status_code == 404
    assert r.json()["detail"]["title"]


def test_media_cannot_escape_the_project(client):
    for path in ["/api/media/1/../../db.sqlite", "/api/media/1/source/source.mp4", "/api/media/1/%2e%2e/%2e%2e/clipmaker.db"]:
        assert client.get(path).status_code in (403, 404)


def test_upload_rejects_non_videos(client):
    before = client.get("/api/projects").json()
    r = client.post("/api/projects/upload?filename=notes.txt", content=b"hello")
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "not_a_video"
    r = client.post("/api/projects/upload?filename=fake.mp4", content=b"this is not a video at all" * 100)
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "not_a_video"
    assert client.get("/api/projects").json() == before, "a rejected upload leaves nothing behind"


def test_health_report_lists_everything(client):
    items = {i["id"]: i for i in client.get("/api/health").json()["items"]}
    for key in ("python", "ffmpeg", "ytdlp", "speech", "faces", "fonts", "disk"):
        assert key in items, key
    assert items["python"]["ok"] and items["ffmpeg"]["ok"]


def test_interface_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "<div id=\"root\">" in r.text
    assert client.get("/library").status_code == 200
    assert client.get("/fonts/Inter-Bold.ttf").status_code == 200
    assert client.get("/api/nope").status_code == 404


def test_about_lists_version_and_licenses(client):
    about = client.get("/api/about").json()
    assert about["version"]
    names = [l["name"] for l in about["licenses"]]
    for part in ("Bricolage", "Atkinson", "Lucide", "YuNet"):
        assert any(part in n for n in names), names
    assert all(len(l["text"]) > 200 for l in about["licenses"])
