"""Trends (brief section 13): what's rising in the user's niche, matches in their library, formats, ideas."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend import db
from backend.api.common import fail, get_project_row
from backend.models import Out
from backend.services import storage, trends
from backend.services.plan import clock

router = APIRouter(prefix="/api/trends", tags=["trends"])
moment_router = APIRouter(prefix="/api", tags=["trends"])


class EvidenceOut(Out):
    title: str
    channel: str
    url: str
    published_at: float
    published_words: str
    views_words: str
    ratio_words: str


class MatchOut(Out):
    project_id: int
    project_title: str
    start: float
    end: float
    quote: str
    clip_id: Optional[int] = None


class TrendOut(Out):
    id: str
    topic: str
    term: str
    why: str
    fresh: str
    fit: Literal["strong", "good", "loose"]
    fit_words: str
    angle: str
    length: str
    hook: str
    evidence: list[EvidenceOut]
    matches: list[MatchOut]


class FormatOut(Out):
    title: str
    words: str


class IdeaOut(Out):
    title: str
    hook: str
    length: str
    why: list[str]


class SourceOut(Out):
    url: str
    title: str
    date: str


class BriefingItemOut(Out):
    topic: str
    why: str
    angle: str
    sources: list[SourceOut]


class BriefingOut(Out):
    at: float
    model: str
    cost: float
    searches: int
    items: list[BriefingItemOut]


class BriefingOfferOut(Out):
    available: bool
    reason: str = ""
    cost_words: str = ""


class TrendsOut(Out):
    profile_set: bool
    keywords: list[str]
    youtube_connected: bool
    fetched_at: Optional[float] = None
    problem: Optional[str] = None
    refreshing: bool
    searches_left: int
    trends: list[TrendOut]
    formats: list[FormatOut]
    ideas: list[IdeaOut]
    briefing: Optional[BriefingOut] = None
    briefing_offer: BriefingOfferOut
    briefing_running: bool
    briefing_problem: str = ""
    briefing_weekly: bool
    alerts: bool


class RefreshCostOut(Out):
    keywords: list[str]
    searches_left: int
    words: str
    possible: bool


class ChannelOut(Out):
    id: str
    title: str
    handle: str = ""


class ProfileOut(Out):
    keywords: list[str]
    language: str
    region: str
    channels: list[ChannelOut]
    alerts: bool
    briefing_weekly: bool
    detected_language: str
    youtube_connected: bool
    max_keywords: int = trends.MAX_KEYWORDS
    max_channels: int = trends.MAX_CHANNELS


class ProfileIn(BaseModel):
    keywords: Optional[list[str]] = Field(default=None, max_length=50)
    language: Optional[str] = Field(default=None, max_length=2)
    region: Optional[str] = Field(default=None, max_length=2)
    alerts: Optional[bool] = None
    briefing_weekly: Optional[bool] = None


class ChannelIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class KeywordSuggestOut(Out):
    keywords: list[str]


class MomentIn(BaseModel):
    start: float = Field(ge=0)
    term: str = Field(default="", max_length=60)


class StartedOut(Out):
    started: bool


def _profile() -> ProfileOut:
    from backend.services.trends import library

    p = trends.profile()
    return ProfileOut(keywords=p.keywords, language=p.language, region=p.region,
                      channels=[ChannelOut(id=c["id"], title=c.get("title") or "", handle=c.get("handle") or "")
                                for c in p.channels],
                      alerts=p.alerts, briefing_weekly=p.briefing_weekly, detected_language=library.main_language(),
                      youtube_connected=trends.youtube_connected())


def _err(exc: trends.TrendsError):
    return fail("unexpected", status=409 if exc.code in ("youtube_off", "no_niche") else 400, message=exc.message)


@router.get("", response_model=TrendsOut)
def get_trends() -> TrendsOut:
    return TrendsOut(**trends.view(clock.now()))


@router.get("/refresh-cost", response_model=RefreshCostOut)
def refresh_cost() -> RefreshCostOut:
    return RefreshCostOut(**trends.cost(clock.now()))


@router.post("/refresh", response_model=StartedOut)
def refresh() -> StartedOut:
    p = trends.profile()
    if not p.is_set:
        raise fail("unexpected", status=409, message="Tell ClipMaker what your videos are about first.")
    if not trends.youtube_connected():
        raise fail("unexpected", status=409, message="Connect YouTube in Accounts to see what's rising there.")
    return StartedOut(started=trends.start_refresh(clock.now()))


@router.post("/briefing", response_model=StartedOut)
def briefing() -> StartedOut:
    """The Trend briefing, after the user has seen what it can cost (the screen asks first)."""
    offer = trends.briefing_offer()
    if not offer["available"]:
        raise fail("unexpected", status=409, message=offer["reason"])
    if not trends.profile().keywords:
        raise fail("unexpected", status=409, message="Add your niche keywords first.")
    return StartedOut(started=trends.start_briefing(clock.now()))


@router.get("/profile", response_model=ProfileOut)
def get_profile() -> ProfileOut:
    return _profile()


@router.put("/profile", response_model=ProfileOut)
def put_profile(body: ProfileIn) -> ProfileOut:
    try:
        trends.save_profile(keywords=body.keywords, language=body.language, region=body.region, alerts=body.alerts,
                            briefing_weekly=body.briefing_weekly)
    except trends.TrendsError as exc:
        raise _err(exc) from None
    return _profile()


@router.post("/channels", response_model=ProfileOut)
def add_channel(body: ChannelIn) -> ProfileOut:
    try:
        trends.add_channel(body.text)
    except trends.TrendsError as exc:
        raise _err(exc) from None
    return _profile()


@router.delete("/channels/{channel_id}", response_model=ProfileOut)
def remove_channel(channel_id: str) -> ProfileOut:
    trends.remove_channel(channel_id)
    return _profile()


@router.get("/suggest-keywords", response_model=KeywordSuggestOut)
def suggest_keywords() -> KeywordSuggestOut:
    return KeywordSuggestOut(keywords=trends.suggest_keywords())


@moment_router.post("/projects/{project_id}/moment", response_model=StartedOut)
def make_moment(project_id: int, body: MomentIn) -> StartedOut:
    """Trends > Make clips from this: a clip starting at that moment, made like "Find more"."""
    from backend.pipeline import runner

    with db.db() as conn:
        row = get_project_row(conn, project_id)
    pdir = storage.project_dir(row)
    if not (pdir / "transcript.json").exists():
        raise fail("unexpected", message="This video hasn't been listened to yet.")
    if storage.source_file(pdir) is None:
        raise fail("source_missing")
    runner.enqueue(project_id, "more", params={"count": 1, "near": {"start": body.start, "term": body.term}})
    return StartedOut(started=True)
