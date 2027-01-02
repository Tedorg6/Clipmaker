"""Test data for the Insights browser test and its screenshots (frontend/e2e/insights.spec.ts): a made-up history
of 36 posts over the last 8 weeks, with numbers at each age, written straight into a test data folder. Never run
against a real data folder: the app would show these invented numbers as yours.

    uv run python -m tests.seed_insights <test data folder>
    uv run python -m tests.seed_insights <test data folder> --remove     (takes it all away again)

It also adds one Instagram post that went out 61 minutes ago with no numbers yet ("live"), which the test makes
the fake Instagram know, so the app's own worker reads its first numbers while the test watches. It prints the
live post's ids as JSON. Last week's learning snapshot is worked out from the readings that existed a week ago.

The history has effects built in (short clips and evening posts do better), so the findings and best times have
something to find. Each post's snapshots stop before its next scheduled read is due within 12 hours, so the app
doesn't try to read these invented posts from a platform while the test runs.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TITLES = [
    "The one habit that changed my mornings", "Why nobody tells you this about money", "I tried it for 30 days",
    "The mistake everyone makes with sleep", "How to say no without guilt", "This changed how I cook rice",
    "Three words that end arguments", "What I learned from failing twice", "The fastest way to learn a song",
    "Stop doing this in interviews", "The honest truth about side projects", "A tiny trick for better photos",
    "What my grandmother knew about bread", "Why your plants keep dying", "The question that saved my team",
    "How I read 40 books this year", "The one-minute tidy rule", "Is this the best budget app?",
    "Don't buy a camera before watching this", "The surprising reason you're tired", "We tested five coffees",
    "The walk that fixed my back", "Why this song gets stuck in your head", "The easiest bread you'll make",
    "How to start running again", "The note I wish I'd written sooner", "What happens when you stop scrolling",
    "The best advice from my first boss", "How to fix a squeaky door in a minute", "The budget rule that works",
    "Why kids ask why", "The two-minute rule, tested", "I asked 100 people one question", "How to pack light",
    "The plant that survives anything", "A better way to say sorry",
]
PLATFORMS = ["youtube"] * 13 + ["instagram"] * 12 + ["facebook"] * 6 + ["tiktok"] * 5
BASE = {"youtube": 900, "instagram": 1400, "facebook": 350, "tiktok": 2200}  # a typical 48-hour number
AGES = (1, 24, 48, 168, 336, 504, 672)
LIVE = {"title": "Five minutes that fix a Monday", "media_id": "17900000000999"}
COLOURS = [("0x1f3b73", "0x5b8def"), ("0x5a2a0c", "0xe9863a"), ("0x114d3d", "0x3fbf96"), ("0x4a1a4a", "0xd46fb8"),
           ("0x3d3a12", "0xd8c34a"), ("0x2b2b2b", "0x8e96a3")]


def main() -> None:
    data = Path(sys.argv[1]).resolve()
    os.environ["CLIPMAKER_DATA"] = str(data)
    os.environ["CLIPMAKER_NO_KEYRING"] = "1"
    from backend import db
    from backend.services import storage
    from backend.services.posting import store
    from backend.services import ffmpeg  # the one the app found: on CI it is downloaded, not on the PATH

    db.migrate()
    if "--remove" in sys.argv[2:]:
        remove()
        return
    rng = random.Random(20270102)
    tz = ZoneInfo(db.get_setting("time_zone") or "America/New_York")
    now = db.now()
    with db.db() as conn:
        if conn.execute("SELECT 1 FROM projects WHERE title='Insights test history'").fetchone():
            print(json.dumps({"seeded": False, **LIVE}))
            return
        pid = int(conn.execute("INSERT INTO projects(source_type, title, status, options, duration, rights, created_at,"
                               " updated_at) VALUES('file','Insights test history','done','{}',3600,'mine',?,?)",
                               (now - 60 * 86400, now)).lastrowid)
        pdir = storage.new_project_dir(pid)
        conn.execute("UPDATE projects SET media_dir=? WHERE id=?", (str(pdir), pid))
    clips = pdir / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    for i, platform in enumerate(PLATFORMS):
        days_ago = 2.5 + i * 55 / len(PLATFORMS) + rng.uniform(-0.4, 0.4)
        evening = rng.random() < 0.5
        hour = rng.choice([18, 19, 20, 21]) if evening else rng.choice([7, 9, 11, 13, 15])
        day = datetime.fromtimestamp(now - days_ago * 86400, tz).replace(hour=hour, minute=rng.choice([0, 15, 30]), second=0, microsecond=0)
        posted = day.timestamp()
        age_now = (now - posted) / 3600
        # Leave out posts whose next read would come due during the test.
        if any(0 <= a - age_now < 12 for a in AGES):
            posted -= 14 * 3600
            age_now += 14
        length = rng.choice([14, 18, 26, 33, 45, 52, 68, 75])
        hook = rng.choice(["teaser", "question", "statement", "statement"])
        facts = {"length_s": float(length), "category": rng.choice(["funny", "story", "how-to", "insightful", "surprising"]),
                 "hook": hook, "voices": rng.choice([1, 1, 2]), "caption_style": rng.choice(["bold", "karaoke", "clean"]),
                 "hook_title": rng.random() < 0.5, "privacy": "public",
                 "topics": [("money", "sleep", "habits", "cooking")[i % 4]]}  # not from rng: keeps the rest as it was
        effect = (1.6 if length < 20 else 1.2 if length < 40 else 0.9 if length <= 60 else 0.6)
        effect *= 1.5 if evening else 0.8
        effect *= 1.25 if hook == "teaser" else 1.0
        effect *= 1.15 if facts["topics"] == ["money"] else 1.0
        views48 = BASE[platform] * effect * rng.lognormvariate(0, 0.35)
        poster = clips / f"history_{i + 1:02d}.jpg"
        c0, c1 = COLOURS[i % len(COLOURS)]
        subprocess.run([ffmpeg.tools().ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"gradients=s=216x384:c0={c0}:c1={c1}:x0=0:y0=0:x1=216:y1=384:seed={i}", "-frames:v", "1",
                        str(poster)], check=True)
        with db.db() as conn:
            cid = int(conn.execute(
                "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode,"
                " caption_style, caption_words, status, output_path, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,'9:16','fit','{}','{}','done',?,?,?)",
                (pid, i + 1, TITLES[i], i * 90.0, i * 90.0 + length, i * 90.0, i * 90.0 + length,
                 str(poster.with_suffix(".mp4")), posted, posted)).lastrowid)
            remote = {"youtube": {"video_id": f"seedYT{i:04d}"}, "instagram": {"media_id": f"1790000000{i:04d}"},
                      "facebook": {"video_id": f"1220000000{i:04d}"}, "tiktok": {"video_id": f"73000000000000{i:05d}"}}[platform]
            post = int(conn.execute(
                "INSERT INTO posts(clip_id, project_id, platform, state, idem_key, sent, remote, remote_url, created_at,"
                " updated_at, posted_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (cid, pid, platform, "posted_manual" if platform == "tiktok" else "posted", store.new_key(),
                 db.dumps({"caption": TITLES[i], "facts": facts}), db.dumps(remote),
                 f"https://www.tiktok.com/@maker/video/{remote['video_id']}" if platform == "tiktok" else None,
                 posted, posted, posted)).lastrowid)
            for a in AGES:
                if a > age_now:
                    break
                late = min(a * rng.uniform(1.0, 1.08) + rng.uniform(0.01, 0.2), age_now - 0.05)
                grow = {1: 0.05, 24: 0.7, 48: 1.0, 168: 1.35, 336: 1.45, 504: 1.5, 672: 1.52}[a]
                v = views48 * grow
                m = {"views": round(v), "likes": round(v * rng.uniform(0.04, 0.08)), "comments": round(v * rng.uniform(0.002, 0.01)),
                     "shares": round(v * rng.uniform(0.004, 0.015))}
                if platform == "youtube" and a >= 48:
                    m.update(engaged_views=round(v * 0.74), avg_watch_s=round(length * rng.uniform(0.45, 0.7), 1),
                             avg_view_pct=round(rng.uniform(45, 70), 1))
                if platform == "instagram":
                    m.update(reach=round(v * 0.62), saves=round(v * 0.01), avg_watch_s=round(length * 0.4, 1),
                             skip_rate=round(rng.uniform(30, 55), 1))
                if platform == "facebook":
                    m.update(reach=round(v * 0.8), avg_watch_s=round(length * 0.35, 1))
                conn.execute("INSERT INTO post_stats(post_id, fetched_at, age_hours, metrics) VALUES(?,?,?,?)",
                             (post, posted + late * 3600, round(late, 3), db.dumps(m)))
    poster = clips / "live.jpg"
    subprocess.run([ffmpeg.tools().ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "gradients=s=216x384:c0=0x3a1d5c:c1=0xb06ad8:x0=0:y0=0:x1=216:y1=384:seed=99", "-frames:v", "1",
                    str(poster)], check=True)
    posted = now - 61 * 60
    with db.db() as conn:
        cid = int(conn.execute(
            "INSERT INTO clips(project_id, rank, title, start, end, orig_start, orig_end, shape, framing_mode,"
            " caption_style, caption_words, status, output_path, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,'9:16','fit','{}','{}','done',?,?,?)",
            (pid, 99, LIVE["title"], 3300.0, 3316.0, 3300.0, 3316.0, str(poster.with_suffix(".mp4")), posted, posted)).lastrowid)
        conn.execute(
            "INSERT INTO posts(clip_id, project_id, platform, state, idem_key, sent, remote, created_at, updated_at,"
            " posted_at) VALUES(?,?,'instagram','posted',?,?,?,?,?,?)",
            (cid, pid, store.new_key(), db.dumps({"caption": LIVE["title"], "facts": {
                "length_s": 16.0, "category": "how-to", "hook": "question", "voices": 1, "caption_style": "bold", "topics": ["habits"],
                "hook_title": True, "privacy": "public"}}),
             db.dumps({"media_id": LIVE["media_id"], "container_id": "17800000000999"}), posted, posted, posted))
    _last_week_snapshot(now)
    print(json.dumps({"seeded": True, **LIVE}))


def _last_week_snapshot(now: float) -> None:
    """What the learning model knew a week ago, from the posts and readings that existed then, saved as last week's
    snapshot (so "What changed this week" has something to compare with, as it would after a week of use)."""
    from backend import db
    from backend.services.insights import learn, maths
    from backend.services.insights.data import Data

    d = Data()
    cutoff = now - 7 * 86400
    posts = [p for p in d.posts if p["posted_at"] <= cutoff]
    snaps = {p["id"]: [x for x in d.snaps[p["id"]] if x["fetched_at"] <= cutoff] for p in posts}
    base = maths.baselines(posts, snaps)
    scores = {p["id"]: sc for p in posts if (sc := maths.score(p, snaps[p["id"]], base))}
    m = learn.build(posts, snaps, scores, {p["id"]: d.local(p)[0] for p in posts}, set(), cutoff)
    with db.db() as conn:
        conn.execute("INSERT OR IGNORE INTO learn_snapshots(week, taken_at, model) VALUES(?,?,?)",
                     (learn.week_of(cutoff), cutoff, db.dumps(learn.snapshot_json(m))))


def remove() -> None:
    """Take the seeded history away, so the browser tests after this one see the data folder as it was."""
    import shutil

    from backend import db
    from backend.services import storage

    with db.db() as conn:
        for row in conn.execute("SELECT * FROM projects WHERE title='Insights test history'").fetchall():
            conn.execute("DELETE FROM post_stats WHERE post_id IN (SELECT id FROM posts WHERE project_id=?)", (row["id"],))
            conn.execute("DELETE FROM posts WHERE project_id=?", (row["id"],))
            conn.execute("DELETE FROM clips WHERE project_id=?", (row["id"],))
            conn.execute("DELETE FROM projects WHERE id=?", (row["id"],))
            shutil.rmtree(storage.project_dir(dict(row)), ignore_errors=True)
        conn.execute("DELETE FROM learn_snapshots")  # all made from the test history (test data folders only)
    print(json.dumps({"removed": True}))


if __name__ == "__main__":
    main()
