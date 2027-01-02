"""The Plan (brief section 9): the calendar, the Ready tray, each platform's rules, the time zone, and planning,
moving, approving and skipping posts. The phone may read the plan and approve or skip (brief section 5.6); planning
and rules are for the computer.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend import db
from backend.api.common import clip_out, fail
from backend.api.posts import PanelOut, PlatformId, PostOut, _error, _panel, post_out
from backend.models import Out
from backend.services import phone, platforms, posting
from backend.services import plan as planner
from backend.services.insights import learn
from backend.services.plan import clock, rules, slots
from backend.services.posting import preflight, store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["plan"])

Status = Literal["planned", "needs_ok", "approved", "posting", "with_platform", "posted", "uploaded_private",
                 "posted_manual", "your_turn", "failed", "skipped"]


class PlanCardOut(Out):
    post: PostOut
    title: str
    poster_url: Optional[str] = None
    project_id: Optional[int] = None
    day: str  # the local date (ISO) in the plan's time zone
    time: str  # "HH:MM", local
    time_words: str
    status: Status
    status_words: str
    can_move: bool = False
    can_approve: bool = False
    can_skip: bool = False
    can_unplan: bool = False
    can_retry: bool = False


class SuggestionOut(Out):
    platform: PlatformId
    day: str
    time: str
    time_words: str
    why: str
    kind: Literal["common", "best", "trying"] = "common"  # a common starting time, your best so far, or trying new


class DayOut(Out):
    date: str
    weekday: int  # 0 = Monday
    label: str
    today: bool = False
    in_month: bool = True  # month view: False for the days of the weeks either side
    past: bool = False


class PlanPlatformOut(Out):
    platform: PlatformId
    name: str
    how: Literal["auto", "manual", "off"]
    words: str
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    days_off: list[int] = Field(default_factory=list)
    posts_per_day: int
    gap_minutes: int


class PlanOut(Out):
    zone: str
    zone_source: Literal["set", "system", "fallback"]
    clock_12h: bool
    today: str
    start: str
    month_start: Optional[str] = None  # month view: the first of the month shown
    title: str  # "4 – 10 Jan 2027" or "January 2027"
    days: list[DayOut]
    cards: list[PlanCardOut]
    suggestions: list[SuggestionOut]
    platforms: list[PlanPlatformOut]
    needs_you: int
    anything_planned: bool  # anything planned from now on, anywhere (for the empty state)


class ReadyClipOut(Out):
    id: int
    project_id: int
    project_title: str
    title: str
    score: float
    duration: float
    poster_url: Optional[str] = None
    rights: Literal["unset", "mine", "licensed", "not_mine"]


class ReadyOut(Out):
    platform: PlatformId
    clips: list[ReadyClipOut]  # the suggested next clip first, when there is one
    next_id: Optional[int] = None  # suggested next, from what was learned (milestone 9)
    next_kind: Optional[Literal["best", "trying"]] = None
    next_why: str = ""


class RulesPlatformOut(Out):
    platform: PlatformId
    name: str
    posts_per_day: int
    max_per_day: int
    platform_limit: Optional[int] = None
    gap_minutes: int
    gaps: list[int]
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    days_off: list[int]
    times: list[str]
    times_why: str


class RulesOut(Out):
    zone: str
    zone_source: Literal["set", "system", "fallback"]
    clock_12h: bool
    platforms: list[RulesPlatformOut]


class RulesIn(BaseModel):
    posts_per_day: int = Field(ge=1, le=rules.MAX_PER_DAY)
    gap_minutes: int = Field(ge=30, le=1440)
    quiet_start: Optional[str] = Field(None, max_length=5)
    quiet_end: Optional[str] = Field(None, max_length=5)
    days_off: list[int] = Field(default_factory=list, max_length=7)


class ZoneIn(BaseModel):
    zone: str = Field(min_length=1, max_length=64)
    clock_12h: Optional[bool] = None


class PlanIn(BaseModel):
    clip_id: int
    platform: PlatformId
    day: Optional[str] = Field(None, max_length=10)
    time: Optional[str] = Field(None, max_length=5)


class MoveIn(BaseModel):
    day: str = Field(max_length=10)
    time: Optional[str] = Field(None, max_length=5)


class PlanResultOut(Out):
    post: PostOut
    note: str = ""


class NextSlotOut(Out):
    day: str
    time: str
    words: str


class ExportPlannedIn(BaseModel):
    start: str = Field(max_length=10)
    days: int = Field(7, ge=1, le=42)


class PackMadeOut(Out):
    post_id: int
    folder: str
    zip_url: str


class PackWaitingOut(Out):
    post_id: int
    why: str


class ExportPlannedOut(Out):
    made: list[PackMadeOut]
    waiting: list[PackWaitingOut]


class ApprovalOut(Out):
    post: PostOut
    clip_title: str
    platform_name: str
    title: str = ""
    caption: str = ""
    panel: Optional[PanelOut] = None  # while it's planned: the file, checks and route, as in the Post panel


class AttentionOut(Out):
    needs_you: int


# --- helpers ---------------------------------------------------------------------------------------------------------

def _status(p: dict) -> tuple[Status, str]:
    s, pid = p["state"], p["platform"]
    name = planner.company(pid)
    if s == "planned":
        if pid in posting.MANUAL:
            return ("your_turn", "Your turn: post it on TikTok") if p.get("asked_at") else ("planned", "Planned: you post it")
        if p.get("approved_at"):
            return "approved", "Approved"
        if planner.needs_ok(p):
            return "needs_ok", "Waiting for your OK"
        return "planned", "Planned"
    if s == "unknown":
        return "posting", "Checking whether it went out"
    if s in store.IN_FLIGHT:
        return "posting", "Posting…"
    if s == "scheduled":
        return "with_platform", f"With {name}: goes out at its time"
    if s == "uploaded_private":
        return "uploaded_private", "Uploaded, not public yet"
    if s == "posted_manual":
        return "posted_manual", "Posted by you"
    if s in ("posted", "sent_to_drafts"):
        return "posted", "Posted"
    if s == "skipped":
        return "skipped", "Skipped"
    return "failed", "Didn't go out"


def _when_of(p: dict) -> Optional[float]:
    if p["state"] in ("planned", "scheduled", "skipped", "failed"):
        return p.get("planned_at")
    return p.get("posted_at") or p.get("started_at") or p.get("planned_at")


def _clips(conn, ids: set[int]) -> dict[int, dict]:
    if not ids:
        return {}
    rows = conn.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)).fetchall()
    out = {}
    for r in rows:
        c = clip_out(dict(r))
        out[r["id"]] = {"title": c.title or f"Clip {c.rank}", "poster_url": c.poster_url, "project_id": c.project_id}
    return out


def _card(p: dict, clip: Optional[dict], tz, h12: bool) -> PlanCardOut:
    when = _when_of(p) or p["updated_at"]
    local = slots.local(when, tz)
    status, words = _status(p)
    planned = p["state"] == "planned"
    auto = p["platform"] not in posting.MANUAL
    return PlanCardOut(
        post=post_out(p), title=(clip or {}).get("title") or "A clip that was deleted", poster_url=(clip or {}).get("poster_url"),
        project_id=(clip or {}).get("project_id"), day=local.date().isoformat(), time=f"{local:%H:%M}",
        time_words=slots.clock_words(local, h12), status=status, status_words=words,
        can_move=planned, can_approve=planned and auto and not p.get("approved_at"), can_skip=planned and auto,
        can_unplan=planned, can_retry=p["state"] == "failed" and clip is not None,
    )


def _learned():
    """What was learned from the posts' numbers (milestone 9), or None: suggestions never fail because of it."""
    try:
        return learn.model()
    except Exception:  # noqa: BLE001
        log.warning("couldn't read what was learned", exc_info=True)
        return None


def _day_times(pid: str, day: date, r, m) -> list[tuple[str, str, str]]:
    """A day's suggested times: learned ones with their reasons when there are enough posts, else the common ones."""
    found = learn.plan_times(pid, day, r, m) if m is not None else None
    return found or [(at, rules.TIMES_WHY, "common") for at in r.times]


def _rules_out() -> RulesOut:
    name, source = rules.zone_name()
    out = []
    for pid in rules.PLATFORMS:
        r = rules.get(pid)
        out.append(RulesPlatformOut(
            platform=pid, name=platforms.name(pid), posts_per_day=r.posts_per_day, max_per_day=rules.max_per_day(pid),
            platform_limit=rules.platform_limit(pid), gap_minutes=r.gap_minutes, gaps=list(rules.GAPS),
            quiet_start=r.quiet_start, quiet_end=r.quiet_end, days_off=list(r.days_off), times=list(r.times),
            times_why=rules.times_why(pid, r)))
    return RulesOut(zone=name, zone_source=source, clock_12h=rules.clock_12h(), platforms=out)


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise fail("unexpected", status=422, message="That isn't a date.") from None


def _needs_you(conn) -> int:
    rows = [store._out(r) for r in conn.execute(
        "SELECT * FROM posts WHERE (state='planned' AND approved_at IS NULL AND planned_at IS NOT NULL)"
        " OR (state='failed' AND planned_at IS NOT NULL AND updated_at > ?)", (clock.now() - 7 * 86400,))]
    return sum(1 for p in rows if p["state"] == "failed" or planner.needs_ok(p)
               or (p["platform"] in posting.MANUAL and p.get("asked_at")))


def _result(post: dict, note: Optional[str]) -> PlanResultOut:
    return PlanResultOut(post=post_out(post), note=note or "")


# --- the calendar ----------------------------------------------------------------------------------------------------

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December"]


def _range_title(first: date, last: date) -> str:
    if first.year != last.year:
        return f"{first.day} {MONTHS[first.month - 1][:3]} {first.year} – {last.day} {MONTHS[last.month - 1][:3]} {last.year}"
    if first.month != last.month:
        return f"{first.day} {MONTHS[first.month - 1][:3]} – {last.day} {MONTHS[last.month - 1][:3]} {last.year}"
    return f"{first.day} – {last.day} {MONTHS[first.month - 1][:3]} {first.year}"


@router.get("/plan", response_model=PlanOut)
def get_plan(start: Optional[str] = Query(None, max_length=10), days: int = Query(7, ge=1, le=42),
             view: Optional[Literal["week", "month"]] = None) -> PlanOut:
    """The calendar in the plan's time zone: `days` days from `start` (today by default), or with `view` the week
    (Monday to Sunday) or the month (whole weeks) that `start` falls in."""
    tz = rules.tz()
    h12 = rules.clock_12h()
    now = clock.now()
    today = slots.local_day(now, tz)
    first = _day(start) if start else today
    month_start = None
    if view == "week":
        first, days = first - timedelta(days=first.weekday()), 7
    elif view == "month":
        month_start = first.replace(day=1)
        month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        first = month_start - timedelta(days=month_start.weekday())
        days = ((month_end - first).days // 7 + 1) * 7
    lo = slots.to_utc(first, "00:00", tz)[0]
    hi = slots.to_utc(first + timedelta(days=days), "00:00", tz)[0]
    with db.db() as conn:
        rows = [store._out(r) for r in conn.execute(
            "SELECT * FROM posts WHERE state NOT IN ('draft','cancelled') AND ((planned_at >= ? AND planned_at < ?) OR"
            " (COALESCE(posted_at, started_at) >= ? AND COALESCE(posted_at, started_at) < ?))"
            " AND NOT (state='failed' AND planned_at IS NULL) ORDER BY id", (lo, hi, lo, hi))]
        rows = [p for p in rows if (w := _when_of(p)) is not None and lo <= w < hi]
        clips = _clips(conn, {p["clip_id"] for p in rows if p["clip_id"]})
        needs = _needs_you(conn)
        anything = conn.execute("SELECT COUNT(*) FROM posts WHERE state IN ('planned','scheduled') AND planned_at >= ?",
                                (now - planner.CATCH_UP,)).fetchone()[0] > 0
        suggestions: list[SuggestionOut] = []
        plats: list[PlanPlatformOut] = []
        learned = _learned()
        for pid in rules.PLATFORMS:
            r = rules.get(pid, conn)
            route = posting.route(pid)
            plats.append(PlanPlatformOut(platform=pid, name=platforms.name(pid), how=route["how"], words=route["words"],
                                         quiet_start=r.quiet_start, quiet_end=r.quiet_end, days_off=list(r.days_off),
                                         posts_per_day=r.posts_per_day, gap_minutes=r.gap_minutes))
            taken = planner.others(conn, pid, since=lo)
            for i in range(days):
                d = first + timedelta(days=i)
                if d.weekday() in r.days_off:
                    continue
                for at, why, kind in _day_times(pid, d, r, learned):
                    ts, moved = slots.to_utc(d, at, tz)
                    if moved or ts < now + 60 or slots.problem(r, ts, tz, taken, platforms.name(pid)) is not None:
                        continue
                    suggestions.append(SuggestionOut(platform=pid, day=d.isoformat(), time=at,
                                                     time_words=slots.clock_words(slots.local(ts, tz), h12),
                                                     why=why, kind=kind))
    name, source = rules.zone_name()
    shown = [first + timedelta(days=i) for i in range(days)]
    title = (f"{MONTHS[month_start.month - 1]} {month_start.year}" if month_start else _range_title(shown[0], shown[-1]))
    return PlanOut(
        zone=name, zone_source=source, clock_12h=h12, today=today.isoformat(), start=first.isoformat(),
        month_start=month_start.isoformat() if month_start else None, title=title,
        days=[DayOut(date=d.isoformat(), weekday=d.weekday(), label=slots.day_words(d), today=d == today,
                     in_month=month_start is None or d.month == month_start.month, past=d < today) for d in shown],
        cards=[_card(p, clips.get(p["clip_id"]) if p["clip_id"] else None, tz, h12)
               for p in sorted(rows, key=lambda p: (_when_of(p) or 0, p["id"]))],
        suggestions=suggestions, platforms=plats, needs_you=needs, anything_planned=anything)


@router.get("/plan/attention", response_model=AttentionOut)
def plan_attention() -> AttentionOut:
    """How many planned posts need the user (an OK, a failure, a TikTok post to do): the dot on Plan."""
    with db.db() as conn:
        return AttentionOut(needs_you=_needs_you(conn))


@router.get("/plan/ready", response_model=ReadyOut)
def plan_ready(platform: PlatformId) -> ReadyOut:
    """The Ready tray: finished clips not yet planned for, or posted to, this platform (newest videos first)."""
    marks = ",".join("?" for _ in store.BLOCKING)
    with db.db() as conn:
        rows = conn.execute(
            "SELECT c.*, p.title AS project_title, p.rights AS project_rights FROM clips c JOIN projects p ON p.id = c.project_id"
            f" WHERE c.status='done' AND NOT EXISTS (SELECT 1 FROM posts x WHERE x.clip_id=c.id AND x.platform=? AND x.state IN ({marks}))"
            " ORDER BY p.created_at DESC, c.score DESC, c.id LIMIT 80", (platform, *store.BLOCKING)).fetchall()
    out = []
    for r in rows:
        c = clip_out(dict(r))
        out.append(ReadyClipOut(id=c.id, project_id=c.project_id, project_title=r["project_title"] or "A video",
                                title=c.title or f"Clip {c.rank}", score=c.score, duration=max(0.0, c.end - c.start),
                                poster_url=c.poster_url, rights=r["project_rights"] or "unset"))
    nxt = _next_clip(platform, out)
    if nxt is None:
        return ReadyOut(platform=platform, clips=out)
    out.sort(key=lambda c: c.id != nxt.clip_id)  # stable: the rest keep their order
    return ReadyOut(platform=platform, clips=out, next_id=nxt.clip_id, next_kind=nxt.kind, next_why=nxt.why)


def _next_clip(platform: str, clips: list[ReadyClipOut]):
    """The suggested next clip, or None (nothing learned yet, or learning failed: the tray works without it)."""
    if not clips:
        return None
    try:
        from backend.services import insights

        def hook_of(clip_id: int):
            with db.db() as conn:
                return insights.facts(conn, clip_id).get("hook")

        today = slots.local_day(clock.now(), rules.tz()).isoformat()
        return learn.next_clip([{"id": c.id, "duration": c.duration, "score": c.score} for c in clips], platform,
                               today, hook_of=hook_of)
    except Exception:  # noqa: BLE001
        log.warning("couldn't suggest the next clip", exc_info=True)
        return None


@router.get("/plan/next", response_model=NextSlotOut)
def plan_next(platform: PlatformId) -> NextSlotOut:
    """The next free slot for a platform, for the Add to plan dialog."""
    try:
        ts = planner.next_slot(platform)
    except posting.PostError as exc:
        raise _error(exc) from None
    tz = rules.tz()
    local = slots.local(ts, tz)
    return NextSlotOut(day=local.date().isoformat(), time=f"{local:%H:%M}", words=slots.when_words(ts, tz, rules.clock_12h()))


# --- rules and time zone ------------------------------------------------------------------------------------------------

@router.get("/plan/rules", response_model=RulesOut)
def get_rules() -> RulesOut:
    return _rules_out()


@router.put("/plan/rules/{platform}", response_model=RulesOut)
def put_rules(platform: PlatformId, body: RulesIn) -> RulesOut:
    try:
        rules.save(platform, body.posts_per_day, body.gap_minutes, body.quiet_start, body.quiet_end, body.days_off)
    except ValueError as exc:
        raise fail("plan_rule", status=422, message=str(exc)) from None
    return _rules_out()


@router.put("/plan/zone", response_model=RulesOut)
def put_zone(body: ZoneIn, request: Request) -> RulesOut:
    """The time zone (and 12- or 24-hour clock) the plan uses: the computer's, sent by the page."""
    if phone.is_phone_listener(request.scope):
        raise HTTPException(status_code=403, detail="The plan's time zone is set on the computer.")
    try:
        rules.set_zone(body.zone, body.clock_12h)
    except ValueError as exc:
        raise fail("plan_rule", status=422, message=str(exc)) from None
    return _rules_out()


# --- planning and answering ------------------------------------------------------------------------------------------------

@router.post("/plan", response_model=PlanResultOut)
def post_plan(body: PlanIn) -> PlanResultOut:
    """Put a clip on the plan: at a local day and time, on a day (the first free time that day), or the next free
    slot. Nothing is sent: at its time ClipMaker asks first."""
    from backend.api.post_text import get_post_text

    get_post_text(body.clip_id, body.platform)  # as when the Post panel opens: the first text is written for free
    try:
        post, note = planner.plan(body.clip_id, body.platform, body.day, body.time)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _result(post, note)


@router.put("/posts/{post_id}/plan", response_model=PlanResultOut)
def move_post(post_id: int, body: MoveIn) -> PlanResultOut:
    try:
        post, note = planner.move(post_id, body.day, body.time)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _result(post, note)


@router.delete("/posts/{post_id}/plan", response_model=PlanResultOut)
def unplan_post(post_id: int) -> PlanResultOut:
    try:
        return _result(planner.unplan(post_id), None)
    except posting.PostError as exc:
        raise _error(exc) from None


@router.post("/posts/{post_id}/approve", response_model=PlanResultOut)
def approve_post(post_id: int) -> PlanResultOut:
    """Ask first: yes, post it at its time."""
    try:
        post, note = planner.approve(post_id)
    except posting.PostError as exc:
        raise _error(exc) from None
    return _result(post, note)


@router.post("/posts/{post_id}/skip", response_model=PlanResultOut)
def skip_post(post_id: int) -> PlanResultOut:
    try:
        return _result(planner.skip(post_id), None)
    except posting.PostError as exc:
        raise _error(exc) from None


@router.get("/posts/{post_id}/approval", response_model=ApprovalOut)
def get_approval(post_id: int) -> ApprovalOut:
    """What the notification's link opens: the post, its time, its text and (while planned) its checks."""
    with db.db() as conn:
        post = store.get(conn, post_id)
        if post is None or not post["clip_id"]:
            raise fail("unexpected", status=404, message="That post doesn't exist anymore.")
        clip = conn.execute("SELECT title, rank FROM clips WHERE id=?", (post["clip_id"],)).fetchone()
        text = preflight.text_of(conn, post["clip_id"], post["platform"])
    panel = None
    if post["state"] == "planned":
        with db.db() as conn:
            latest = store.latest(conn, post["clip_id"], post["platform"])
        if latest and latest["id"] == post_id:
            panel = _panel(post["clip_id"], post["platform"])
            with db.db() as conn:
                post = store.get(conn, post_id)
    return ApprovalOut(post=post_out(post), clip_title=(clip["title"] or f"Clip {clip['rank']}") if clip else "A clip",
                       platform_name=platforms.name(post["platform"]), title=text.title if text else "",
                       caption=text.caption if text else "", panel=panel)


@router.post("/plan/export", response_model=ExportPlannedOut)
def export_planned(body: ExportPlannedIn) -> ExportPlannedOut:
    """Export all planned (brief 8.3): a pack for every post planned in the days shown."""
    result = planner.export_planned(_day(body.start), body.days)
    return ExportPlannedOut(
        made=[PackMadeOut(post_id=m["post_id"], folder=m["folder"], zip_url=f"/api/posts/{m['post_id']}/pack.zip")
              for m in result["made"]],
        waiting=[PackWaitingOut(**w) for w in result["waiting"]])
