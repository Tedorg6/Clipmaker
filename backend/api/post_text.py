"""The text that goes with a post, per clip and platform: a title (YouTube), a caption and hashtags. It is made the
first time it's asked for (free, from the clip's words), can be written again one piece at a time in a tone (free,
or by the AI in AI mode), and is always editable. Also the platform limits, and saved hashtag sets."""

from __future__ import annotations

import json
from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import Field

from backend import db
from backend.api.common import fail, get_clip_row
from backend.models import ActionResult, Out
from backend.pipeline import post_text
from backend.services import platforms

router = APIRouter(tags=["post text"])

Platform = Literal["youtube", "instagram", "facebook", "tiktok"]
Kind = Literal["broad", "niche", "own"]


# --- the limits file -----------------------------------------------------------------------------------------------


class LimitOut(Out):
    value: Optional[int]
    count: Optional[Literal["chars", "bytes"]] = None
    label: Optional[str] = None
    suggest: Optional[int] = None
    checked: str
    source: str
    note: str = ""


class PlatformOut(Out):
    id: Platform
    name: str
    needs: str = ""
    manual: bool = False
    text: dict[str, LimitOut]
    video: dict[str, LimitOut]
    posts_per_day: LimitOut


class PlatformsOut(Out):
    about: str
    platforms: list[PlatformOut]


@router.get("/api/platforms", response_model=PlatformsOut)
def get_platforms() -> PlatformsOut:
    data = platforms.load()
    return PlatformsOut(about=data["about"], platforms=[PlatformOut(id=pid, **p) for pid, p in data["platforms"].items()])


# --- post text -------------------------------------------------------------------------------------------------------


class PostTag(Out):
    tag: str
    kind: Kind = "own"


class PostTextOut(Out):
    clip_id: int
    platform: Platform
    title: str
    caption: str
    hashtags: list[PostTag]
    tone: post_text.Tone
    updated_at: float


class PostTextIn(Out):
    title: Optional[str] = Field(None, max_length=2000)
    caption: Optional[str] = Field(None, max_length=20000)
    hashtags: Optional[list[PostTag]] = Field(None, max_length=100)


class SuggestIn(Out):
    part: post_text.Part
    tone: post_text.Tone = "plain"
    free: bool = False  # the free version even in AI mode


class SuggestOut(Out):
    text: PostTextOut
    source: Literal["ai", "free"]
    cost_usd: float = 0.0


def _out(row) -> PostTextOut:
    return PostTextOut(clip_id=row["clip_id"], platform=row["platform"], title=row["title"], caption=row["caption"],
                       hashtags=[PostTag(**t) for t in json.loads(row["hashtags"])], tone=row["tone"],
                       updated_at=row["updated_at"])


def _row(conn, clip_id: int, pid: str):
    return conn.execute("SELECT * FROM post_texts WHERE clip_id=? AND platform=?", (clip_id, pid)).fetchone()


class _Clip:
    """What the suggestions are made from: the clip's words as its captions show them, its sentences and title."""

    def __init__(self, clip_id: int):
        from backend.api.smart import DocRequest, Loaded, sentence_texts, topic_word
        from backend.pipeline import smart
        from backend.timeline import store, upgrade

        with db.db() as conn:
            clip = get_clip_row(conn, clip_id)
            doc, _v, _t = store.load(conn, clip_id)
        self.got = Loaded(clip_id, DocRequest(document=upgrade.dump(doc)), need_words=False)
        self.title = clip["title"] or ""
        has_words = bool(self.got.words)
        self.words = [self.got.shown.get(w.i, w.text) for w in self.got.words]
        self.sentences = sentence_texts(self.got) if has_words else []
        self.topic = topic_word(self.got, min_said=2) if has_words else ""
        self.guessed = [self.got.shown.get(i, "") for i in smart.guess_keywords(self.got.words)] if has_words else []

    def ai(self):
        return None if db.get_setting("picking_mode") != "ai" else self.got.ai()


def _niche(words: Optional[list[str]] = None) -> list[str]:
    """The niche profile's keywords (Settings > Your niche); with `words`, only those the clip talks about."""
    keywords = [str(k) for k in db.get_setting("trends_keywords") or []]
    if words is None:
        return keywords
    said = {post_text._content(w) for w in words} - {None, ""}
    return [k for k in keywords if any(post_text._content(w) in said for w in k.split())]


def _free(clip: _Clip, pid: str, part: str, tone: str, tags: list[dict]) -> object:
    if part == "hashtags":
        return post_text.hashtags_free(clip.words, pid, clip.guessed, niche=_niche(clip.words))
    if part == "title":
        lim = platforms.text_limit(pid, "title")
        return post_text.title_free(clip.sentences, clip.topic, clip.title, tone, lim["value"])
    lim = platforms.text_limit(pid, "caption")
    return post_text.caption_free(clip.sentences, clip.topic, tone, post_text.caption_room(pid, tags),
                                  lim.get("count", "chars"), longer=pid == "youtube")


def _save(conn, clip_id: int, pid: str, **fields) -> None:
    now = db.now()
    if _row(conn, clip_id, pid) is None:
        conn.execute("INSERT INTO post_texts (clip_id, platform, updated_at) VALUES (?, ?, ?)", (clip_id, pid, now))
    sets = ", ".join(f"{k}=?" for k in fields)
    vals = [json.dumps(v) if k == "hashtags" else v for k, v in fields.items()]
    conn.execute(f"UPDATE post_texts SET {sets}, updated_at=? WHERE clip_id=? AND platform=?",  # noqa: S608 (known keys)
                 (*vals, now, clip_id, pid))


@router.get("/api/clips/{clip_id}/post-text/{platform}", response_model=PostTextOut)
def get_post_text(clip_id: int, platform: Platform) -> PostTextOut:
    """The post text for a platform. The first time, it's made for free from the clip's words."""
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        row = _row(conn, clip_id, platform)
        if row is not None:
            return _out(row)
    clip = _Clip(clip_id)
    tags = _free(clip, platform, "hashtags", "plain", [])
    title = _free(clip, platform, "title", "plain", tags) if platforms.has_title(platform) else ""
    caption = _free(clip, platform, "caption", "plain", tags)
    with db.db() as conn:
        if _row(conn, clip_id, platform) is None:  # another request may have made it meanwhile
            _save(conn, clip_id, platform, title=title, caption=caption, hashtags=tags, tone="plain")
        return _out(_row(conn, clip_id, platform))


@router.put("/api/clips/{clip_id}/post-text/{platform}", response_model=PostTextOut)
def put_post_text(clip_id: int, platform: Platform, body: PostTextIn) -> PostTextOut:
    """Save edits. Text over a limit is kept (the counter shows it); posting checks the limits again."""
    fields: dict = {}
    if body.title is not None:
        fields["title"] = body.title.replace("\n", " ").strip()
    if body.caption is not None:
        fields["caption"] = body.caption.strip()
    if body.hashtags is not None:
        fields["hashtags"] = post_text.clean_tags([t.model_dump() for t in body.hashtags], None)
    with db.db() as conn:
        get_clip_row(conn, clip_id)
        if fields:
            _save(conn, clip_id, platform, **fields)
        row = _row(conn, clip_id, platform)
    if row is None:
        return get_post_text(clip_id, platform)
    return _out(row)


@router.post("/api/clips/{clip_id}/post-text/{platform}/suggest", response_model=SuggestOut)
def suggest_post_text(clip_id: int, platform: Platform, body: SuggestIn) -> SuggestOut:
    """Write one piece again (title, caption or hashtags) in a tone, and save it. In AI mode with a saved key the
    AI writes it, for a little money; otherwise it's made from the clip's words, for free."""
    from backend.pipeline import select_ai

    if body.part == "title" and not platforms.has_title(platform):
        raise fail("unexpected", status=422, message=f"{platforms.name(platform)} posts have no title.")
    current = get_post_text(clip_id, platform)
    tags = [t.model_dump() for t in current.hashtags]
    clip = _Clip(clip_id)
    if not clip.words:
        raise fail("unexpected", status=422, message="This clip has no words to write from. Write it yourself.")
    ai = None if body.free else clip.ai()
    source, cost = "free", 0.0
    if ai is not None:
        most, want = platforms.hashtag_room(platform)
        if body.part == "title":
            room, count = platforms.text_limit(platform, "title")["value"], "chars"
        else:
            lim = platforms.text_limit(platform, "caption")
            room, count = post_text.caption_room(platform, tags), lim.get("count", "chars")
        try:
            value, cost = post_text.suggest_ai(body.part, pid=platform, tone=body.tone, words=" ".join(clip.words),
                                               clip_title=clip.title, room=room, count=count, want_tags=want,
                                               niche=_niche(), model=ai[0], api_key=ai[1])
        except select_ai.AIError as exc:
            if exc.budget:
                from backend.services import budget

                raise fail("unexpected", status=409, message=budget.pause_note() + " Use the free version for now.")
            raise fail("unexpected", status=502, message=f"The AI didn't answer ({exc.user_message}). Try again, or use the free version.")
        source = "ai"
    else:
        value = _free(clip, platform, body.part, body.tone, tags)
    if not value:
        raise fail("unexpected", status=422, message="This clip has too few words to write that from. Write it yourself.")
    with db.db() as conn:
        _save(conn, clip_id, platform, **{body.part: value}, tone=body.tone)
        row = _row(conn, clip_id, platform)
    return SuggestOut(text=_out(row), source=source, cost_usd=round(cost, 4))


# --- hashtag sets ----------------------------------------------------------------------------------------------------


class HashtagSetIn(Out):
    name: str = Field(min_length=1, max_length=60)
    tags: list[str] = Field(min_length=1, max_length=60)


class HashtagSetOut(Out):
    id: int
    name: str
    tags: list[str]


def _set_out(row) -> HashtagSetOut:
    return HashtagSetOut(id=row["id"], name=row["name"], tags=json.loads(row["tags"]))


@router.get("/api/hashtag-sets", response_model=list[HashtagSetOut])
def list_hashtag_sets() -> list[HashtagSetOut]:
    with db.db() as conn:
        return [_set_out(r) for r in conn.execute("SELECT * FROM hashtag_sets ORDER BY name COLLATE NOCASE, id")]


@router.post("/api/hashtag-sets", response_model=HashtagSetOut)
def save_hashtag_set(body: HashtagSetIn) -> HashtagSetOut:
    """Save a set of hashtags to add to any clip. A set with the same name is replaced."""
    tags = [t["tag"] for t in post_text.clean_tags([{"tag": t} for t in body.tags], None)]
    name = " ".join(body.name.split())
    if not tags:
        raise fail("unexpected", status=422, message="None of those are hashtags I can use. A hashtag is # and letters or numbers.")
    if not name:
        raise fail("unexpected", status=422, message="Give the set a name.")
    with db.db() as conn:
        old = conn.execute("SELECT id FROM hashtag_sets WHERE name=? COLLATE NOCASE", (name,)).fetchone()
        if old:
            conn.execute("UPDATE hashtag_sets SET name=?, tags=? WHERE id=?", (name, json.dumps(tags), old["id"]))
            sid = old["id"]
        else:
            sid = conn.execute("INSERT INTO hashtag_sets (name, tags, created_at) VALUES (?, ?, ?)",
                               (name, json.dumps(tags), db.now())).lastrowid
        return _set_out(conn.execute("SELECT * FROM hashtag_sets WHERE id=?", (sid,)).fetchone())


@router.delete("/api/hashtag-sets/{set_id}", response_model=ActionResult)
def delete_hashtag_set(set_id: int) -> ActionResult:
    with db.db() as conn:
        if conn.execute("DELETE FROM hashtag_sets WHERE id=?", (set_id,)).rowcount == 0:
            raise fail("unexpected", status=404, message="That hashtag set is already gone.")
    return ActionResult(ok=True, message="Deleted the hashtag set.")
