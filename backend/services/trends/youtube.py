"""The YouTube Data API calls behind Trends (brief section 13.2), with the user's own connected account.

Only public metadata of other people's videos is read: titles, descriptions, tags, durations and numbers. Nothing
is downloaded. `search.list` costs 100 units and YouTube allows 100 of them a day (CLAUDE.md, platform rules);
ClipMaker uses at most a few a day (`DAILY_SEARCHES`). The other calls cost 1 unit each."""

from __future__ import annotations

import datetime as dt
import re
import statistics
from typing import Any, Optional

from backend.services.accounts import core
from backend.services.accounts.core import AccountError

API = "https://www.googleapis.com/youtube/v3"
SEARCH_UNITS = 100
DAILY_SEARCHES = 10  # of YouTube's 100 a day: "a few searches per day"
MAX_SEARCHES_PER_RUN = 5
RESULTS_PER_SEARCH = 25
UPLOADS_PER_CHANNEL = 15


class Calls:
    """One refresh's calls: the token, and the units and searches spent."""

    def __init__(self, token: str):
        self.auth = {"Authorization": f"Bearer {token}"}
        self.units = 0
        self.searches = 0

    def get(self, what: str, params: dict[str, Any], units: int = 1) -> dict:
        self.units += units
        return core.call("GET", f"{API}/{what}", what="YouTube", params=params, headers=self.auth)


def token() -> str:
    from backend.services import accounts

    return accounts.access_token("youtube")


def quota_problem(exc: AccountError) -> bool:
    text = f"{exc.friendly.message} {exc.friendly.details or ''} {exc}".lower()
    return "quota" in text


def iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: Any) -> Optional[float]:
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$")


def parse_duration(text: Any) -> Optional[float]:
    """ISO 8601 durations as YouTube gives them: PT45S, PT1M5S, PT2H3M, P1DT2H."""
    m = _DURATION.match(str(text or ""))
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (float(g) if g else 0.0 for g in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f >= 0 else None


def search(calls: Calls, keyword: str, since: float, region: str, language: str) -> list[str]:
    """The most viewed videos about a keyword published since `since` (ids)."""
    params = {"part": "snippet", "q": keyword, "type": "video", "order": "viewCount", "publishedAfter": iso(since),
              "maxResults": RESULTS_PER_SEARCH, "safeSearch": "moderate"}
    if region:
        params["regionCode"] = region
    if language:
        params["relevanceLanguage"] = language
    calls.searches += 1
    data = calls.get("search", params, units=SEARCH_UNITS)
    out = []
    for item in data.get("items") or []:
        vid = (item.get("id") or {}).get("videoId")
        if isinstance(vid, str) and vid:
            out.append(vid)
    return out


def videos(calls: Calls, ids: list[str]) -> list[dict]:
    """Title, description, tags, duration and numbers of each video, as plain dicts."""
    out = []
    for i in range(0, len(ids), 50):
        data = calls.get("videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(ids[i:i + 50]),
                                    "maxResults": 50})
        for item in data.get("items") or []:
            sn, st = item.get("snippet") or {}, item.get("statistics") or {}
            published = parse_time(sn.get("publishedAt"))
            if not item.get("id") or published is None or not sn.get("channelId"):
                continue
            out.append({
                "video_id": str(item["id"]), "channel_id": str(sn["channelId"]),
                "channel_title": str(sn.get("channelTitle") or "")[:120], "title": str(sn.get("title") or "")[:200],
                "description": str(sn.get("description") or "")[:500],
                "tags": [str(t)[:40] for t in (sn.get("tags") or [])[:20]], "published_at": published,
                "duration_s": parse_duration((item.get("contentDetails") or {}).get("duration")),
                "views": _num(st.get("viewCount")), "likes": _num(st.get("likeCount")),
                "comments": _num(st.get("commentCount")),
            })
    return out


def channels(calls: Calls, ids: list[str]) -> dict[str, dict]:
    """Each channel's title, handle, uploads playlist and average views per video."""
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 50):
        data = calls.get("channels", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50]),
                                      "maxResults": 50})
        for item in data.get("items") or []:
            out.update(_channel(item))
    return out


def _channel(item: dict) -> dict[str, dict]:
    sn, st = item.get("snippet") or {}, item.get("statistics") or {}
    views, count = _num(st.get("viewCount")), _num(st.get("videoCount"))
    uploads = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    return {str(item["id"]): {"id": str(item["id"]), "title": str(sn.get("title") or "")[:120],
                              "handle": str(sn.get("customUrl") or "")[:60],
                              "avg_views": views / count if views is not None and count else None,
                              "uploads": str(uploads) if uploads else None}}


_HANDLE_URL = re.compile(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/@([\w.\-]{3,30})/?", re.I)
_CHANNEL_URL = re.compile(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/channel/(UC[\w\-]{22})/?", re.I)


def channel_query(text: str) -> Optional[dict[str, str]]:
    """What to ask YouTube for a channel the user typed: an @handle, a handle, a channel link or a channel id."""
    t = text.strip()
    if m := _CHANNEL_URL.match(t):
        return {"id": m.group(1)}
    if re.fullmatch(r"UC[\w\-]{22}", t):
        return {"id": t}
    if m := _HANDLE_URL.match(t):
        return {"forHandle": "@" + m.group(1)}
    if re.fullmatch(r"@?[\w.\-]{3,30}", t):
        return {"forHandle": "@" + t.lstrip("@")}
    return None


def find_channel(text: str) -> Optional[dict]:
    """Look a channel up (1 unit). None if YouTube doesn't know it."""
    q = channel_query(text)
    if q is None:
        raise ValueError("not a channel")
    calls = Calls(token())
    data = calls.get("channels", {"part": "snippet,statistics,contentDetails", **q})
    items = data.get("items") or []
    return next(iter(_channel(items[0]).values())) if items else None


def uploads(calls: Calls, playlist: str) -> list[str]:
    data = calls.get("playlistItems", {"part": "contentDetails", "playlistId": playlist,
                                       "maxResults": UPLOADS_PER_CHANNEL})
    out = []
    for item in data.get("items") or []:
        vid = (item.get("contentDetails") or {}).get("videoId")
        if isinstance(vid, str) and vid:
            out.append(vid)
    return out


def channel_usual(recent: list[dict], now: float) -> tuple[Optional[float], Optional[float]]:
    """A watched channel's usual views (the median of its uploads that are at least two days old, when the first
    rush is over) and how often it posts (uploads a week over the last four weeks)."""
    settled = [v["views"] for v in recent if v.get("views") is not None and now - v["published_at"] >= 2 * 86400]
    usual = statistics.median(settled) if len(settled) >= 3 else None
    month = [v for v in recent if now - v["published_at"] <= 28 * 86400]
    per_week = len(month) / 4 if len(recent) >= 3 else None
    return usual, per_week
