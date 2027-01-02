"""SQLite schema, numbered migrations and small access helpers.

One connection per call keeps this safe to use from the web threads and the worker process.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from backend import config

# Never edit a migration that has shipped; add a new one at the end.
MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE projects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_type TEXT NOT NULL,            -- link | file
        source_url TEXT,
        title TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL DEFAULT '',
        duration REAL NOT NULL DEFAULT 0,
        thumbnail TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'queued', -- queued|working|done|failed|cancelled|interrupted
        stage TEXT NOT NULL DEFAULT '',
        options TEXT NOT NULL DEFAULT '{}',
        error TEXT,                            -- JSON FriendlyError
        notice TEXT,                           -- JSON list of notices shown on results
        media_dir TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE transcripts (
        project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        language TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        path TEXT NOT NULL
    );
    CREATE TABLE clips (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        rank INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT '',
        category TEXT NOT NULL DEFAULT '',
        scores TEXT NOT NULL DEFAULT '{}',
        score REAL NOT NULL DEFAULT 0,
        start REAL NOT NULL,
        end REAL NOT NULL,
        orig_start REAL NOT NULL,
        orig_end REAL NOT NULL,
        shape TEXT NOT NULL DEFAULT '9:16',
        framing_mode TEXT NOT NULL DEFAULT 'auto',
        crop_path TEXT,                        -- JSON CropPlan actually rendered
        manual_crop TEXT,                      -- JSON {x, y} centre in source fractions
        caption_style TEXT NOT NULL DEFAULT '{}',
        caption_words TEXT,                    -- JSON {word_index: new_text}
        status TEXT NOT NULL DEFAULT 'pending', -- pending|rendering|done|failed
        error TEXT,
        output_path TEXT,
        srt_path TEXT,
        version INTEGER NOT NULL DEFAULT 0,
        draft TEXT,                            -- JSON unsaved editor state
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX clips_project ON clips(project_id);
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        clip_id INTEGER,
        kind TEXT NOT NULL,                    -- process | render | more
        status TEXT NOT NULL DEFAULT 'queued', -- queued|running|done|failed|cancelled|interrupted
        stage TEXT NOT NULL DEFAULT '',
        progress REAL NOT NULL DEFAULT 0,      -- 0..1 overall
        stage_progress REAL NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT '',
        eta_seconds REAL,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        params TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        started_at REAL,
        finished_at REAL,
        error TEXT
    );
    CREATE INDEX jobs_status ON jobs(status);
    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE stage_timings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stage TEXT NOT NULL,
        media_seconds REAL NOT NULL,
        wall_seconds REAL NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    """,
    # 2 is for the editor. Each clip's edit becomes a timeline document; the old clip fields stay and are kept in step.
    """
    CREATE TABLE timelines (
        clip_id INTEGER PRIMARY KEY REFERENCES clips(id) ON DELETE CASCADE,
        schema_version INTEGER NOT NULL,
        document TEXT NOT NULL,                -- JSON timeline document (backend/timeline/document.py)
        version INTEGER NOT NULL DEFAULT 1,    -- goes up by one with every save, and a stale save is refused
        updated_at REAL NOT NULL
    );
    CREATE TABLE snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_id INTEGER NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
        document TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT 'autosave', -- autosave | export | before restore
        created_at REAL NOT NULL
    );
    CREATE INDEX snapshots_clip ON snapshots(clip_id, created_at);
    CREATE TABLE assets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE, -- empty: available in every project
        kind TEXT NOT NULL,                    -- video | audio | image | font
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        size_bytes INTEGER NOT NULL DEFAULT 0,
        sha256 TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'import', -- import | clip
        license_note TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE INDEX assets_kind ON assets(kind);
    CREATE TABLE templates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        fragment TEXT NOT NULL,                -- JSON, the parts of a document a template sets
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE exports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_id INTEGER NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
        preset TEXT NOT NULL DEFAULT 'standard', -- draft | standard | high
        status TEXT NOT NULL DEFAULT 'queued',   -- queued | running | done | failed | cancelled
        progress REAL NOT NULL DEFAULT 0,
        path TEXT,
        size_bytes INTEGER,
        duration REAL,
        timings TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        created_at REAL NOT NULL,
        finished_at REAL
    );
    CREATE INDEX exports_clip ON exports(clip_id);
    """,
    # 3 is for exporting from the editor: a queue of exports, each kept as a version, and quick previews.
    # `preset` now names the shape (vertical, square, portrait, landscape, or "own" for the clip's own shape).
    """
    ALTER TABLE exports ADD COLUMN kind TEXT NOT NULL DEFAULT 'export';     -- export | preview | cover
    ALTER TABLE exports ADD COLUMN quality TEXT NOT NULL DEFAULT 'standard'; -- draft | standard | high
    ALTER TABLE exports ADD COLUMN fps TEXT NOT NULL DEFAULT 'source';       -- source | 30 | 60
    ALTER TABLE exports ADD COLUMN version INTEGER NOT NULL DEFAULT 0;       -- 1, 2, 3 ... for each clip's exports
    ALTER TABLE exports ADD COLUMN document TEXT NOT NULL DEFAULT '{}';      -- the edit as it was when asked for
    ALTER TABLE exports ADD COLUMN params TEXT NOT NULL DEFAULT '{}';        -- preview range, cover frame and title
    ALTER TABLE exports ADD COLUMN width INTEGER;
    ALTER TABLE exports ADD COLUMN height INTEGER;
    ALTER TABLE exports ADD COLUMN encoder TEXT NOT NULL DEFAULT '';
    ALTER TABLE exports ADD COLUMN srt_path TEXT;
    ALTER TABLE exports ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE exports ADD COLUMN started_at REAL;
    CREATE INDEX exports_status ON exports(status, kind);
    """,
    # 4 starts update 3: notifications for the desktop app (clips ready, failures, exports; later posts and trends).
    """
    CREATE TABLE notifications (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,                    -- clips_ready | failed | export_ready | ...
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        link TEXT NOT NULL DEFAULT '/',        -- the screen it opens
        created_at REAL NOT NULL,
        shown_at REAL,                         -- when the desktop app took it to show
        read_at REAL
    );
    CREATE INDEX notifications_shown ON notifications(shown_at);
    """,
    # 5 is for the queue (several links or files at once, in an order you choose, each can be paused) and the
    # watch folder. A paused job has status 'held'; its project has status 'paused'.
    """
    ALTER TABLE jobs ADD COLUMN position REAL;                              -- lower goes first
    ALTER TABLE jobs ADD COLUMN pause_requested INTEGER NOT NULL DEFAULT 0; -- stop it, but keep its place
    UPDATE jobs SET position = id;
    CREATE TABLE watched_files (
        path TEXT PRIMARY KEY,
        size INTEGER NOT NULL,
        mtime REAL NOT NULL,
        status TEXT NOT NULL,                  -- there_before | added | skipped
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        note TEXT NOT NULL DEFAULT '',
        seen_at REAL NOT NULL
    );
    """,
    # 6 is for the text that goes with a post: per clip and platform a title (YouTube), a caption and hashtags,
    # always editable; and hashtag sets saved to reuse.
    """
    CREATE TABLE post_texts (
        clip_id INTEGER NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
        platform TEXT NOT NULL,                -- youtube | instagram | facebook | tiktok
        title TEXT NOT NULL DEFAULT '',
        caption TEXT NOT NULL DEFAULT '',
        hashtags TEXT NOT NULL DEFAULT '[]',   -- JSON: [{"tag": "#Bread", "kind": "broad" | "niche" | "own"}]
        tone TEXT NOT NULL DEFAULT 'plain',    -- the tone of the last suggestion
        updated_at REAL NOT NULL,
        PRIMARY KEY (clip_id, platform)
    );
    CREATE TABLE hashtag_sets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        tags TEXT NOT NULL,                    -- JSON list of "#Tag"
        created_at REAL NOT NULL
    );
    """,
    # 7 is for the monthly AI budget (brief section 17): what each request to Claude cost, from the usage the API
    # reported, next to what was allowed for it beforehand.
    """
    CREATE TABLE budget_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        month TEXT NOT NULL,                   -- YYYY-MM, local time
        feature TEXT NOT NULL,                 -- clips | titles | fit | keywords | emphasis | post_text | translate | ...
        model TEXT NOT NULL,
        estimated REAL NOT NULL,               -- dollars: the most the request could have cost
        cost REAL NOT NULL,                    -- dollars, from the tokens the API reported
        input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE INDEX budget_usage_month ON budget_usage(month);
    """,
    # 8 is for phones on the home network (brief section 5.6): each paired phone, by a hash of its session token.
    """
    CREATE TABLE phone_devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        token_hash TEXT NOT NULL UNIQUE,       -- sha256 of the cookie, never the token itself
        name TEXT NOT NULL,
        created_at REAL NOT NULL,
        last_seen REAL NOT NULL,
        expires_at REAL NOT NULL               -- 7 days after pairing
    );
    """,
    # 9 is for smarter picking (brief section 6): why each clip was picked, thumbs, and what happened to each clip,
    # which "Learning what I keep" learns from. A feedback row keeps the clip's features, so a deleted clip still counts.
    """
    ALTER TABLE clips ADD COLUMN why TEXT;
    ALTER TABLE clips ADD COLUMN rating INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_id INTEGER NOT NULL,               -- may be gone (deleted)
        project_id INTEGER NOT NULL,
        kind TEXT NOT NULL,                     -- downloaded, exported, edited, posted, skipped, deleted, thumbs_up, thumbs_down
        amount REAL NOT NULL DEFAULT 0,         -- for edited: how much (0 to 1)
        features TEXT NOT NULL,                 -- JSON, taken when it happened
        created_at REAL NOT NULL
    );
    CREATE INDEX feedback_clip ON feedback(clip_id);
    """,
    # 10 is for connected accounts (brief section 7). No secret is ever kept here: tokens and app secrets live in
    # the system keychain (services/secrets.py). The client ID is the app's public identifier, not a secret.
    """
    CREATE TABLE accounts (
        platform TEXT PRIMARY KEY,              -- youtube, instagram, facebook, tiktok
        client_id TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'off',     -- off, connected, reconnect
        account_id TEXT NOT NULL DEFAULT '',
        account_name TEXT NOT NULL DEFAULT '',
        account_type TEXT NOT NULL DEFAULT '',
        scopes TEXT NOT NULL DEFAULT '[]',      -- what the platform says it allowed (JSON list)
        access_expires_at REAL,                 -- NULL: doesn't expire, or not known
        refresh_expires_at REAL,                -- NULL: doesn't expire, or not known
        expiry_estimated INTEGER NOT NULL DEFAULT 0,
        token_made_at REAL,                     -- when the current long-lived token was made or last refreshed
        connected_at REAL,
        last_refresh_at REAL,
        last_check_at REAL,
        last_check TEXT,                        -- the last Test connection (JSON)
        problem TEXT NOT NULL DEFAULT '',       -- in plain words, shown on the card
        problem_notified INTEGER NOT NULL DEFAULT 0,
        expiry_warned_at REAL,
        autopilot_paused INTEGER NOT NULL DEFAULT 0,
        steps TEXT NOT NULL DEFAULT '[]'        -- the setup guide's ticked steps (JSON list)
    );
    """,
    # 11 is for posting (brief sections 8 and 16). Each project says who owns the video (Autopilot needs "mine" or
    # "licensed"). A post is saved as 'publishing' with its idempotency key before any platform is called, so a
    # crash or an unclear answer is always checked against the platform before anything is tried again.
    """
    ALTER TABLE projects ADD COLUMN rights TEXT NOT NULL DEFAULT 'unset';  -- unset | mine | licensed | not_mine
    CREATE TABLE posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_id INTEGER REFERENCES clips(id) ON DELETE SET NULL,
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        platform TEXT NOT NULL,                -- youtube | instagram | facebook | tiktok
        state TEXT NOT NULL DEFAULT 'draft',   -- see backend/services/posting/store.py
        idem_key TEXT NOT NULL UNIQUE,
        options TEXT NOT NULL DEFAULT '{}',    -- privacy, platform options, disclosures, cover (JSON)
        sent TEXT,                             -- exactly what was sent: title, caption, options (JSON)
        export_id INTEGER REFERENCES exports(id) ON DELETE SET NULL,  -- the file made for this platform
        file_path TEXT,
        file_hash TEXT,                        -- SHA-256 of the file sent
        frame_hash TEXT,                       -- perceptual hashes of a few frames (hex, space separated)
        words TEXT,                            -- the clip's words, for the near-duplicate check
        checks TEXT,                           -- the last pre-flight (JSON)
        remote TEXT NOT NULL DEFAULT '{}',     -- ids the platform gave back (never a token)
        remote_url TEXT,
        message TEXT NOT NULL DEFAULT '',      -- in plain words, shown with the state
        error TEXT,                            -- a friendly error (JSON)
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        started_at REAL,                       -- when the platform was first called for this attempt
        posted_at REAL,
        next_check_at REAL                     -- when to ask the platform again about an unclear post
    );
    CREATE INDEX posts_by_clip ON posts(clip_id, platform);
    CREATE INDEX posts_by_state ON posts(state);
    CREATE INDEX posts_by_hash ON posts(platform, file_hash);
    -- Duplicate protection the database itself enforces: while a post of a clip (or of the same file) is out there
    -- or on its way to a platform, a second one can't be started, whatever the app does.
    CREATE UNIQUE INDEX posts_live_clip ON posts(clip_id, platform) WHERE state IN
        ('queued','publishing','processing','unknown','posted','uploaded_private','scheduled','sent_to_drafts','posted_manual');
    CREATE UNIQUE INDEX posts_live_file ON posts(platform, file_hash) WHERE state IN
        ('queued','publishing','processing','unknown','posted','uploaded_private','scheduled','sent_to_drafts','posted_manual');
    """,
    # 12: the plan (brief section 9). A planned post is a post in the state 'planned' with its time (UTC seconds)
    # and the time zone it was planned in; 'skipped' is one the user said no to. Planned posts count for duplicate
    # protection too, so a clip can't be planned twice for the same platform. plan_rules keeps each platform's
    # rules (and, from milestone 11, its Autopilot level).
    """
    ALTER TABLE posts ADD COLUMN planned_at REAL;   -- UTC seconds, NULL when it isn't on the plan
    ALTER TABLE posts ADD COLUMN plan_tz TEXT;      -- IANA time zone name it was planned in
    ALTER TABLE posts ADD COLUMN approved_at REAL;  -- when the user said yes to posting it at planned_at
    ALTER TABLE posts ADD COLUMN asked_at REAL;     -- when ClipMaker asked (or, for TikTok, reminded)
    ALTER TABLE posts ADD COLUMN plan_note TEXT;    -- why ClipMaker moved it, in plain words
    CREATE INDEX posts_by_plan ON posts(planned_at);
    DROP INDEX posts_live_clip;
    DROP INDEX posts_live_file;
    CREATE UNIQUE INDEX posts_live_clip ON posts(clip_id, platform) WHERE state IN
        ('planned','queued','publishing','processing','unknown','posted','uploaded_private','scheduled','sent_to_drafts','posted_manual');
    CREATE UNIQUE INDEX posts_live_file ON posts(platform, file_hash) WHERE state IN
        ('planned','queued','publishing','processing','unknown','posted','uploaded_private','scheduled','sent_to_drafts','posted_manual');
    CREATE TABLE plan_rules (
        platform TEXT PRIMARY KEY,
        posts_per_day INTEGER NOT NULL DEFAULT 1,
        gap_minutes INTEGER NOT NULL DEFAULT 180,
        quiet_start TEXT DEFAULT '23:00',        -- NULL with quiet_end NULL: no quiet hours
        quiet_end TEXT DEFAULT '08:00',
        days_off TEXT NOT NULL DEFAULT '[]',     -- JSON list of weekdays, 0 = Monday
        level TEXT NOT NULL DEFAULT 'ask',       -- Autopilot level (milestone 11), 'ask' = Ask first
        threshold REAL,                          -- Full autopilot's score threshold (milestone 11)
        updated_at REAL NOT NULL
    );
    """,
    # 13: Insights (brief section 11). Each stats fetch of a post is one row: when, how old the post was, and the
    # numbers the platform gave (JSON, only the ones it gives). stats_tried_at keeps a failing fetch from being
    # retried too often, stats_problem says why numbers are missing, in plain words.
    """
    CREATE TABLE post_stats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
        fetched_at REAL NOT NULL,
        age_hours REAL NOT NULL,
        metrics TEXT NOT NULL                    -- views, likes, comments, shares, saves, reach, engaged_views, ...
    );
    CREATE INDEX post_stats_by_post ON post_stats(post_id, fetched_at);
    ALTER TABLE posts ADD COLUMN stats_tried_at REAL;
    ALTER TABLE posts ADD COLUMN stats_problem TEXT;
    """,
    # 14: Learning (brief section 12.2). Once a week, what ClipMaker had learned from the posts' numbers (JSON: each
    # rule's options with their posts, estimate and chance of being best), so "What changed this week" can compare.
    """
    CREATE TABLE learn_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        week TEXT NOT NULL UNIQUE,               -- the Monday it belongs to, in the user's time zone (YYYY-MM-DD)
        taken_at REAL NOT NULL,
        model TEXT NOT NULL
    );
    """,
    # 15: Trends (brief section 13). Public metadata of other people's videos found by the niche searches and the
    # watched channels (titles, descriptions, durations and numbers only: never the videos), their channels' usual
    # numbers, each refresh (for the daily search allowance and "fetched at"), per-keyword speed for alerts, the
    # weekly AI briefings and the alerts already sent.
    """
    CREATE TABLE trend_videos (
        video_id TEXT PRIMARY KEY,
        channel_id TEXT NOT NULL,
        channel_title TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        tags TEXT NOT NULL DEFAULT '[]',
        published_at REAL NOT NULL,
        duration_s REAL,
        views REAL,
        likes REAL,
        comments REAL,
        found_by TEXT NOT NULL DEFAULT '[]',     -- JSON: the keywords whose search found it, and/or "channel"
        fetched_at REAL NOT NULL
    );
    CREATE INDEX trend_videos_published ON trend_videos(published_at);
    CREATE TABLE trend_channels (
        channel_id TEXT PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '',
        avg_views REAL,                          -- all its views / all its videos (YouTube's channel statistics)
        median_recent REAL,                      -- median views of its recent uploads (watched channels only)
        uploads_per_week REAL,                   -- watched channels only
        fetched_at REAL NOT NULL
    );
    CREATE TABLE trend_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL NOT NULL,
        manual INTEGER NOT NULL DEFAULT 0,
        searches INTEGER NOT NULL DEFAULT 0,
        units INTEGER NOT NULL DEFAULT 0,
        ok INTEGER NOT NULL DEFAULT 1,
        problem TEXT
    );
    CREATE TABLE trend_keyword_stats (
        keyword TEXT NOT NULL,
        at REAL NOT NULL,
        videos INTEGER NOT NULL,
        median_speed REAL NOT NULL,              -- views per hour of its top results
        PRIMARY KEY (keyword, at)
    );
    CREATE TABLE trend_briefings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL NOT NULL,
        model TEXT NOT NULL,
        cost REAL NOT NULL,
        searches INTEGER NOT NULL,
        items TEXT NOT NULL                      -- JSON: [{topic, why, angle, sources: [{url, title, date}]}]
    );
    CREATE TABLE trend_alerts (
        key TEXT PRIMARY KEY,
        at REAL NOT NULL
    );
    """,
]

# Before these migrations run on an existing database, a copy is kept next to it under this name.
BACKUPS = {2: "clipmaker-before-editor.db", 4: "clipmaker-before-update-3.db"}


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def migrate(db_path: Path | None = None) -> int:
    """Apply any migrations not yet applied. Returns the schema version."""
    path = db_path or config.DB_PATH
    with db(db_path) as conn:
        version = start = conn.execute("PRAGMA user_version").fetchone()[0]
        for number, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            if start >= 1 and number in BACKUPS:  # a database with something in it
                backup(conn, path.parent / BACKUPS[number])
            conn.execute("BEGIN")
            try:
                for statement in _split_sql(sql):
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {number}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            version = number
        return version


def backup(conn: sqlite3.Connection, target: Path) -> None:
    """A full copy of the database (safe while it's open). An earlier copy with the same name is kept."""
    if target.exists():
        return
    tmp = target.with_name(target.name + ".part")
    tmp.unlink(missing_ok=True)
    dest = sqlite3.connect(tmp)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    tmp.replace(target)


def _split_sql(sql: str) -> list[str]:
    parts = []
    for chunk in sql.split(";"):
        lines = [ln for ln in chunk.splitlines() if ln.strip() and not ln.strip().startswith("--")]
        cleaned = "\n".join(ln.split("--")[0] if "--" in ln else ln for ln in lines).strip()
        if cleaned:
            parts.append(cleaned)
    return parts


def now() -> float:
    return time.time()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def loads(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# --- settings ---------------------------------------------------------------

def get_setting(key: str, conn: sqlite3.Connection | None = None) -> Any:
    def read(c: sqlite3.Connection) -> Any:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return config.DEFAULT_SETTINGS.get(key)
        return loads(row["value"], config.DEFAULT_SETTINGS.get(key))

    if conn is not None:
        return read(conn)
    with db() as c:
        return read(c)


def all_settings() -> dict[str, Any]:
    values = dict(config.DEFAULT_SETTINGS)
    with db() as conn:
        for row in conn.execute("SELECT key, value FROM settings"):
            values[row["key"]] = loads(row["value"], values.get(row["key"]))
    return values


def set_setting(key: str, value: Any) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, dumps(value)),
        )


# --- timings for time estimates ------------------------------------------------

def record_timing(stage: str, media_seconds: float, wall_seconds: float, detail: str = "") -> None:
    if media_seconds <= 0 or wall_seconds <= 0:
        return
    with db() as conn:
        conn.execute(
            "INSERT INTO stage_timings(stage, media_seconds, wall_seconds, detail, created_at) "
            "VALUES(?,?,?,?,?)",
            (stage, media_seconds, wall_seconds, detail, now()),
        )


def speed_factor(stage: str, detail: str = "") -> float | None:
    """Median wall-seconds per media-second for a stage, from the last runs on this computer."""
    with db() as conn:
        rows = conn.execute(
            "SELECT wall_seconds / media_seconds AS f FROM stage_timings "
            "WHERE stage=? AND detail=? ORDER BY id DESC LIMIT 7",
            (stage, detail),
        ).fetchall()
    factors = sorted(r["f"] for r in rows)
    if not factors:
        return None
    return factors[len(factors) // 2]
