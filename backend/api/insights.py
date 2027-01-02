"""Insights: how the user's posts are doing (brief sections 11 and 15.4)."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from backend import db
from backend.api.common import clip_out
from backend.models import Out
from backend.services import insights, platforms
from backend.services.insights import learn, maths
from backend.services.insights.data import Data
from backend.services.plan import rules, slots

router = APIRouter(prefix="/api/insights", tags=["insights"])

Confidence = Literal["low", "medium", "high"]


CHANGE_GAP = 3600  # seconds between two readings for a change to be shown


class ChangeOut(Out):
    views: Optional[float] = None
    likes: Optional[float] = None
    comments: Optional[float] = None
    shares: Optional[float] = None
    since_words: str = ""  # "since 2 hours ago"


class InsightPostOut(Out):
    post_id: int
    clip_id: Optional[int] = None
    project_id: Optional[int] = None
    title: str
    poster_url: Optional[str] = None
    video_url: Optional[str] = None
    platform: str
    platform_name: str
    posted_at: float
    posted_words: str
    age_words: str
    remote_url: Optional[str] = None
    public: bool = True
    views: Optional[float] = None
    reach: Optional[float] = None
    engaged_views: Optional[float] = None
    avg_watch_s: Optional[float] = None
    avg_view_pct: Optional[float] = None
    skip_rate: Optional[float] = None
    likes: Optional[float] = None
    comments: Optional[float] = None
    shares: Optional[float] = None
    saves: Optional[float] = None
    length_s: Optional[float] = None
    change: Optional[ChangeOut] = None
    score: Optional[float] = None  # views / the user's median at the same age on that platform
    score_words: str = ""  # "2.1× your usual at 48 hours"
    compared_at: Optional[int] = None  # the age in hours it was compared at
    read_words: str = ""  # "Read 2 hours ago"
    next_read_words: str = ""
    problem: str = ""


class PlatformProblemOut(Out):
    platform: str
    name: str
    words: str


class SummaryOut(Out):
    anything_posted: bool
    tracked: int
    with_stats: int
    scored: int
    message: str  # the empty state or what to expect, in words
    problems: list[PlatformProblemOut]
    top_week: list[InsightPostOut]
    top_month: list[InsightPostOut]
    next_read_words: str
    refresh_in: int  # seconds until Check now is allowed again (0: now)
    zone: str  # the time zone times are shown in (the plan's), and where it came from
    zone_source: str
    clock_12h: bool


class OptionOut(Out):
    value: str
    posts: int
    effect: float
    effect_words: str
    confidence: Confidence


class FindingOut(Out):
    id: str
    title: str
    summary: str
    options: list[OptionOut]


class FindingsOut(Out):
    enough: bool
    message: str
    scored: int
    findings: list[FindingOut]


class CellOut(Out):
    day: int  # 0 = Monday
    block: int  # index into blocks
    posts: int
    score: float
    score_words: str  # "2.1× your usual"
    words: str


class BestTimesPlatformOut(Out):
    platform: str
    name: str
    posts: int
    cells: list[CellOut]
    best_words: str


class BestTimesOut(Out):
    days: list[str]
    blocks: list[str]
    zone: str
    platforms: list[BestTimesPlatformOut]
    message: str


class LearnOptionOut(Out):
    value: str
    label: str
    posts: int
    effect: float  # the estimate against the average post: 0.3 = about 30% above
    effect_words: str
    best_chance: float  # how likely it is the best of the options tried (an estimate)


class LearnRuleOut(Out):
    id: str
    title: str
    used_for: str
    on: bool
    enough: bool
    posts: int
    sure: str  # Early signal, Clear, Likely, Unclear
    why: str  # the recommendation with its evidence, or what it still needs
    options: list[LearnOptionOut]


class LearnedOut(Out):
    scored: int
    message: str
    explore: float
    explore_words: str
    rules: list[LearnRuleOut]
    changes: list[str]
    changes_since: str


class LearnedIn(BaseModel):
    rule: Optional[str] = None
    on: Optional[bool] = None
    explore: Optional[float] = Field(default=None, ge=0, le=learn.EXPLORE_MAX)


class RefreshOut(Out):
    read: int
    wait_seconds: int
    message: str


def _metric(m: dict, key: str) -> Optional[float]:
    v = m.get(key)
    return float(v) if isinstance(v, (int, float)) else None


def _clips(conn, ids: set[int]) -> dict[int, dict]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = conn.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)).fetchall()
    out = {}
    for r in rows:
        c = clip_out(dict(r))
        out[r["id"]] = {"title": c.title or f"Clip {c.rank}", "poster_url": c.poster_url, "video_url": c.video_url,
                        "project_id": c.project_id}
    return out


def _ago(seconds: float) -> str:
    return "just now" if seconds < 90 else f"{maths.age_words(seconds / 3600)} ago" if seconds >= 3600 else f"{round(seconds / 60)} minutes ago"


class _Data(Data):
    """Everything the endpoints share, read once per request."""

    def load(self, conn) -> None:
        self.clips = _clips(conn, {p["clip_id"] for p in self.posts if p.get("clip_id")})

    def row(self, p: dict) -> InsightPostOut:
        snaps = self.snaps[p["id"]]
        last = snaps[-1] if snaps else None
        m = last["metrics"] if last else {}
        clip = self.clips.get(p.get("clip_id") or 0) or {}
        change = None
        # Against the latest reading at least an hour older (Check now can read again minutes later, which says
        # nothing about change).
        older = [x for x in snaps[:-1] if last and x["fetched_at"] <= last["fetched_at"] - CHANGE_GAP]
        if older:
            prev = older[-1]["metrics"]
            change = ChangeOut(**{k: (m[k] - prev[k]) for k in ("views", "likes", "comments", "shares")
                                  if isinstance(m.get(k), (int, float)) and isinstance(prev.get(k), (int, float))},
                               since_words=f"since {_ago(self.now - older[-1]['fetched_at'])}")
        s = self.scores.get(p["id"])
        nxt = insights.next_due_at(p["posted_at"], snaps)
        facts = maths.facts_of(p)
        return InsightPostOut(
            post_id=p["id"], clip_id=p.get("clip_id"), project_id=p.get("project_id") or clip.get("project_id"),
            title=clip.get("title") or "A clip that was deleted", poster_url=clip.get("poster_url"),
            video_url=clip.get("video_url"), platform=p["platform"], platform_name=platforms.name(p["platform"]),
            posted_at=p["posted_at"], posted_words=slots.when_words(p["posted_at"], self.tz, self.h12),
            age_words=maths.age_words(max(0.0, self.now - p["posted_at"]) / 3600), remote_url=p.get("remote_url"),
            public=maths.public(p),
            **{k: _metric(m, k) for k in ("views", "reach", "engaged_views", "avg_watch_s", "avg_view_pct", "skip_rate",
                                          "likes", "comments", "shares", "saves")},
            length_s=facts.get("length_s"), change=change,
            score=round(s.score, 3) if s else None,
            score_words=f"{maths.times_words(s.score)} at {maths.age_words(s.bucket)}" if s else "",
            compared_at=s.bucket if s else None,
            read_words=f"Read {_ago(self.now - last['fetched_at'])}" if last else "",
            next_read_words=(f"Next read {slots.when_words(nxt, self.tz, self.h12)}" if nxt and nxt > self.now
                             and (nxt - p["posted_at"]) / 3600 <= insights.LAST else ""),
            problem=p.get("stats_problem") or "")

    def top(self, days: int) -> list[InsightPostOut]:
        recent = [p for p in self.posts if self.now - p["posted_at"] <= days * 86400 and self.snaps[p["id"]]]
        recent.sort(key=lambda p: (-(self.scores[p["id"]].score if p["id"] in self.scores else -1),
                                   -(self.snaps[p["id"]][-1]["metrics"].get("views") or 0)))
        return [self.row(p) for p in recent[:5]]


@router.get("/summary", response_model=SummaryOut)
def summary() -> SummaryOut:
    d = _Data()
    with db.db() as conn:
        anything = conn.execute("SELECT 1 FROM posts WHERE state IN ('posted','posted_manual','uploaded_private',"
                                "'scheduled','sent_to_drafts') LIMIT 1").fetchone() is not None
    with_stats = sum(1 for p in d.posts if d.snaps[p["id"]])
    problems: dict[str, str] = {}
    for p in d.posts:
        if p.get("stats_problem") and p["platform"] not in problems and not d.snaps[p["id"]]:
            problems[p["platform"]] = p["stats_problem"]
    dues = [t for p in d.posts if (t := insights.next_due_at(p["posted_at"], d.snaps[p["id"]])) and t > d.now
            and (t - p["posted_at"]) / 3600 <= insights.LAST]
    if not anything:
        message = "Stats appear about an hour after your first post."
    elif not with_stats:
        message = "Stats appear about an hour after a post goes out. ClipMaker reads them by itself."
    elif len(d.scores) < maths.MIN_BASELINE:
        message = ("Numbers are in. Comparing posts needs at least 3 posts on a platform at the same age, so "
                   "“your usual” comes later.")
    else:
        message = ""
    wait = insights.REFRESH_GAP - (d.now - insights._last_refresh["at"])
    return SummaryOut(
        anything_posted=anything, tracked=len(d.posts), with_stats=with_stats, scored=len(d.scores), message=message,
        problems=[PlatformProblemOut(platform=k, name=platforms.name(k), words=v) for k, v in problems.items()],
        top_week=d.top(7), top_month=d.top(30),
        next_read_words=f"Next read {slots.when_words(min(dues), d.tz, d.h12)}" if dues else "",
        refresh_in=max(0, int(wait) + 1) if wait > 0 else 0, zone=rules.zone_name()[0], zone_source=rules.zone_name()[1],
        clock_12h=d.h12)


@router.get("/posts", response_model=list[InsightPostOut])
def posts() -> list[InsightPostOut]:
    d = _Data()
    return [d.row(p) for p in sorted(d.posts, key=lambda p: -p["posted_at"])]


@router.get("/findings", response_model=FindingsOut)
def findings() -> FindingsOut:
    d = _Data()
    rows = []
    for p in d.posts:
        s = d.scores.get(p["id"])
        if s:
            hour, day = d.local(p)
            rows.append((p, s.score, hour, day))
    found = maths.findings(rows)
    if len(rows) < maths.MIN_FINDINGS:
        message = (f"Not enough to compare yet: findings appear once {maths.MIN_FINDINGS} posts can be compared with "
                   f"your usual (now {len(rows)}). Social media numbers are noisy, so ClipMaker waits rather than guess.")
    else:
        message = (f"From {len(rows)} posts, each against your usual on its platform at the same age. A finding with "
                   f"fewer than {maths.EARLY} posts behind it is only an early signal.")
    return FindingsOut(enough=bool(found), message=message, scored=len(rows), findings=[
        FindingOut(id=f["id"], title=f["title"], summary=f["summary"], options=[
            OptionOut(value=o["value"], posts=o["posts"], effect=o["effect"], effect_words=maths.effect_words(o["effect"]),
                      confidence=o["confidence"]) for o in f["options"]]) for f in found])


@router.get("/best-times", response_model=BestTimesOut)
def best_times() -> BestTimesOut:
    d = _Data()
    rows = []
    for p in d.posts:
        s = d.scores.get(p["id"])
        if s:
            hour, day = d.local(p)
            rows.append((p["platform"], s.score, hour, day))
    cells = maths.best_times(rows)
    out = []
    for pid in insights.PLATFORMS:
        mine = cells.get(pid)
        if not mine:
            continue
        n = sum(c["posts"] for c in mine)
        best = max((c for c in mine if c["posts"] >= 2), key=lambda c: c["score"], default=None)
        out.append(BestTimesPlatformOut(
            platform=pid, name=platforms.name(pid), posts=n,
            cells=[CellOut(day=c["day"], block=c["block"], posts=c["posts"], score=c["score"],
                           score_words=maths.times_words(c["score"]), words=f"{maths.DAYS[c['day']]} {maths.block_words(c['block'])}: {maths.times_words(c['score'])} "
                                 f"({c['posts']} post{'' if c['posts'] == 1 else 's'})") for c in mine],
            best_words=(f"Best so far: {('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')[best['day']]}s "
                        f"{maths.block_words(best['block'])}, {maths.times_words(best['score'])} ({best['posts']} posts)."
                        if best else "No time has two posts behind it yet.")))
    return BestTimesOut(days=list(maths.DAYS), blocks=[maths.block_words(i) for i in range(len(maths.BLOCKS))],
                        zone=rules.zone_name()[0], platforms=out,
                        message="" if out else "Best times appear once posts can be compared with your usual.")


@router.post("/refresh", response_model=RefreshOut)
def refresh() -> RefreshOut:
    r = insights.refresh_now()
    if r["wait_seconds"]:
        return RefreshOut(read=0, wait_seconds=r["wait_seconds"],
                          message=f"Checked a moment ago. Try again in {max(1, round(r['wait_seconds'] / 60))} minutes.")
    return RefreshOut(read=r["read"], wait_seconds=0, message=(f"Read the numbers of {r['read']} post"
                      f"{'' if r['read'] == 1 else 's'}." if r["read"] else "Nothing new to read."))


# --- learning (brief section 12) -----------------------------------------------------------------------------------

def _rule_out(r: learn.Rule) -> LearnRuleOut:
    if r.enough and r.best is not None:
        why = learn.best_words(r, r.best)
    elif r.posts < learn.MIN_RULE:
        more = learn.MIN_RULE - r.posts
        why = f"Needs {more} more post{'s' if more != 1 else ''} with numbers before it suggests anything."
    else:
        only = r.best.label if r.best else "the same"
        why = f"All your posts so far are {only}. It starts comparing once you try something else."
    return LearnRuleOut(
        id=r.id, title=learn.title_of(r.id), used_for=learn.used_for(r.id), on=r.on, enough=r.enough, posts=r.posts,
        sure=r.sure(), why=why,
        options=[LearnOptionOut(value=o.value, label=o.label, posts=o.n, effect=round(o.effect, 3),
                                effect_words=learn.effect_words(o), best_chance=round(o.p_best, 3))
                 for o in r.options[:5]])


def _explore_words(share: float) -> str:
    pct = round(share * 100)
    if pct == 0:
        return "Always the best so far. ClipMaker stops trying other times and styles, so it learns more slowly."
    return (f"About {pct}% of suggestions try something other than the best so far, so ClipMaker keeps learning "
            "what works.")


def _learning() -> LearnedOut:
    from backend.services.plan import clock

    d_now = learn.model()
    share = learn.explore_share()
    changes, week = learn.changes(clock.now(), d_now)
    platforms_used = {p["platform"] for p in insights_tracked()}
    shown = [r for rid, r in d_now.rules.items() if not rid.startswith("time:") or rid[5:] in platforms_used]
    return LearnedOut(
        scored=d_now.scored,
        message="" if d_now.scored else "ClipMaker starts learning once your posts have numbers.",
        explore=share, explore_words=_explore_words(share), rules=[_rule_out(r) for r in shown],
        changes=changes if d_now.scored else [],
        changes_since=f"Since the week of {_week_words(week)}" if week else "")


def insights_tracked() -> list[dict]:
    with db.db() as conn:
        return insights.tracked(conn)


def _week_words(week: str) -> str:
    from datetime import date

    d = date.fromisoformat(week)
    return f"{d.day} {('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')[d.month - 1]}"


@router.get("/learning", response_model=LearnedOut)
def learning_get() -> LearnedOut:
    """What ClipMaker has learned from the posts' numbers, where it uses it, and what changed this week."""
    return _learning()


@router.put("/learning", response_model=LearnedOut)
def learning_put(body: LearnedIn) -> LearnedOut:
    """Turn a learned rule on or off, or set how often suggestions try something new (from the computer only: not in
    the phone's allow-list)."""
    if body.rule is not None:
        if body.rule not in learn.rule_ids() or body.on is None:
            raise HTTPException(422, detail={"code": "bad_rule", "message": "That isn't a rule ClipMaker learns."})
        learn.set_rule(body.rule, body.on)
    if body.explore is not None:
        learn.set_explore(body.explore)
    return _learning()
