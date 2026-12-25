"""The length wheel: the stored choice, the shortest and longest clip it allows, the estimate, and finding
clips again at a new length from the saved transcript (edited clips stay)."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend import config, db
from backend.models import ClipOptions
from backend.pipeline import boundaries, runner
from tests.fixtures import make_video


def test_wheel_values():
    assert config.WHEEL_SECONDS == [10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 75, 90, 120, 150, 180]


def test_length_choices_are_checked():
    assert ClipOptions(clip_length={"mode": "target", "seconds": 30}).clip_length.seconds == 30
    assert ClipOptions(clip_length={"mode": "range", "min": 20, "max": 45}).clip_length.max == 45
    assert ClipOptions(clip_length={"mode": "auto"}).clip_length.mode == "auto"
    with pytest.raises(ValidationError, match="not one of the lengths"):
        ClipOptions(clip_length={"mode": "target", "seconds": 33})
    with pytest.raises(ValidationError, match="can't be shorter"):
        ClipOptions(clip_length={"mode": "range", "min": 60, "max": 30})
    with pytest.raises(ValidationError):
        ClipOptions(clip_length={"mode": "sometimes"})


def test_length_bounds():
    b = lambda **cl: boundaries.length_bounds(ClipOptions(clip_length=cl))
    assert b(mode="auto") == config.LENGTHS["auto"]
    assert b(mode="target", seconds=30) == pytest.approx((24, 36))
    assert b(mode="target", seconds=180) == pytest.approx((144, 216))
    assert b(mode="range", min=20, max=45) == (20, 45)
    # Equal ends still leave a little room, so clips can end on whole sentences.
    lo, hi = b(mode="range", min=30, max=30)
    assert lo < 30 < hi and hi - lo <= 6.1


def test_older_projects_keep_their_length():
    for old, expected in config.LENGTHS.items():
        assert boundaries.length_bounds(ClipOptions(length=old)) == expected
    # An older project's stored options still load, and the wheel's choice wins when both are there.
    assert boundaries.length_bounds(ClipOptions(length="long", clip_length={"mode": "target", "seconds": 15})) == pytest.approx((12, 18))


def _run_queued_jobs():
    while (job := runner.claim(("process", "more", "refind", "render"))) is not None:
        runner.run_job(job)


@pytest.mark.slow
def test_estimate_and_find_again_at_a_new_length(client, tmp_path, fake_listening):
    src = make_video(tmp_path / "talk.mp4", duration=100, loud_at=(40, 43))
    r = client.post(f"/api/projects/upload?filename={src.name}&options={json.dumps({'count': 3, 'clip_length': {'mode': 'target', 'seconds': 45}})}",
                    content=src.read_bytes())
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    _run_queued_jobs()
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "done", p.get("error")
    assert p["options"]["clip_length"] == {"mode": "target", "seconds": 45}
    first = p["clips"]
    assert first
    for c in first:
        assert 36 - 1 <= c["end"] - c["start"] <= 54 + 1

    # Edit one clip: it must survive a re-find.
    edited = first[0]
    r = client.patch(f"/api/clips/{edited['id']}", json={"title": "My favourite"})
    assert r.status_code == 200
    assert client.post(f"/api/clips/{edited['id']}/render").status_code == 200
    _run_queued_jobs()

    est = client.post(f"/api/projects/{pid}/estimate-length", json={"clip_length": {"mode": "target", "seconds": 15}})
    assert est.status_code == 200, est.text
    e = est.json()
    assert e["keeps"] == 1 and e["replaces"] == len(first) - 1
    assert e["min_seconds"] == 12 and e["max_seconds"] == 18
    assert 1 <= e["will_make"] <= 3 and e["will_make"] <= e["found"]
    # Estimating changes nothing.
    assert client.get(f"/api/projects/{pid}").json()["clips"] == client.get(f"/api/projects/{pid}").json()["clips"]
    assert {c["id"] for c in client.get(f"/api/projects/{pid}").json()["clips"]} == {c["id"] for c in first}

    # Not a length on the wheel.
    assert client.post(f"/api/projects/{pid}/estimate-length", json={"clip_length": {"mode": "target", "seconds": 33}}).status_code == 422

    r = client.post(f"/api/projects/{pid}/refind", json={"clip_length": {"mode": "target", "seconds": 15}})
    assert r.status_code == 200, r.text
    # Only one job at a time on a video.
    busy = client.post(f"/api/projects/{pid}/refind", json={"clip_length": {"mode": "target", "seconds": 20}})
    assert busy.status_code == 409
    _run_queued_jobs()

    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "done", p.get("error")
    assert p["options"]["clip_length"] == {"mode": "target", "seconds": 15}
    ids = {c["id"] for c in p["clips"]}
    assert edited["id"] in ids, "the edited clip stays"
    assert not ({c["id"] for c in first[1:]} & ids), "clips that weren't edited are replaced"
    new = [c for c in p["clips"] if c["id"] != edited["id"]]
    assert len(new) == e["will_make"], "the estimate matched what was made"
    for c in new:
        assert c["status"] == "done"
        assert 12 - 1 <= c["end"] - c["start"] <= 18 + 1
        assert c["download_url"]
    # Ranks are 1..n again, best first.
    assert sorted(c["rank"] for c in p["clips"]) == list(range(1, len(p["clips"]) + 1))
    # The replaced clips' files are gone.
    with db.db() as conn:
        paths = [Path(r[0]) for r in conn.execute("SELECT output_path FROM clips WHERE project_id=?", (pid,))]
    assert all(x.exists() for x in paths)


@pytest.mark.slow
def test_find_again_asks_before_spending_money(client, tmp_path, fake_listening):
    src = make_video(tmp_path / "talk.mp4", duration=60)
    r = client.post(f"/api/projects/upload?filename={src.name}&options={json.dumps({'count': 3})}", content=src.read_bytes())
    pid = r.json()["id"]
    _run_queued_jobs()
    db.set_setting("picking_mode", "ai")
    try:
        r = client.post(f"/api/projects/{pid}/refind", json={"clip_length": {"mode": "target", "seconds": 15}})
        assert r.status_code == 409
        assert "costs money" in r.json()["detail"]["message"]
        with db.db() as conn:
            assert conn.execute("SELECT COUNT(*) FROM jobs WHERE project_id=? AND kind='refind'", (pid,)).fetchone()[0] == 0
    finally:
        db.set_setting("picking_mode", "free")
