"""Reading each post's numbers from the platform's own analytics (brief sections 11 and 15.1: fetch_stats).

Official endpoints only, with the user's own sign-in (checked 2027-01-02; see CLAUDE.md, Insights):

- YouTube: videos.list part=statistics (up to 50 ids a call, 1 quota unit) for views, likes and comments as they
  are now, and the YouTube Analytics API (reports, dimensions=video, filters=video==id,id,... up to 200 rows) for
  engaged views, shares, average view duration and percentage. Analytics lags a day or two, so early fetches have
  only the first set. Analytics needs youtube.readonly and yt-analytics.readonly, both asked for at sign-in.
- Instagram (Instagram API with Instagram Login): GET /{media-id}/insights with views, reach, likes, comments,
  shares, saved, ig_reels_avg_watch_time (ms) and reels_skip_rate. Some are marked "in development"; if Instagram
  refuses the list, ClipMaker asks again for the settled ones. Permission instagram_business_manage_insights.
- Facebook Page Reels: GET /{video-id}/video_insights with blue_reels_play_count, post_impressions_unique,
  post_video_avg_time_watched (ms, replays included), post_video_social_actions and
  post_video_likes_by_reaction_type. Meta's pages disagree on the permission; the safer reading asks for
  read_insights as well as pages_read_engagement.
- TikTok Display API: POST /v2/video/query/ (up to 20 ids, scope video.list, public videos only) for view, like,
  comment and share counts. A TikTok post is found by the link the user gave after posting it, or else by its
  caption among the account's recent videos, only when exactly one matches.

Each fetcher returns, per post id, either the numbers (only the ones the platform gave) or a problem in words.
Never the token, and nothing but the post's own ids is sent.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from backend.services.accounts.core import AccountError
from backend.services.posting import base
from backend.services.posting.base import Network

YT_VIDEOS = "https://www.googleapis.com/youtube/v3/videos"
YT_ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
IG_GRAPH = "https://graph.instagram.com/v25.0"
FB_GRAPH = "https://graph.facebook.com/v25.0"
TT_QUERY = "https://open.tiktokapis.com/v2/video/query/"
TT_LIST = "https://open.tiktokapis.com/v2/video/list/"

IG_METRICS = ("views", "reach", "likes", "comments", "shares", "saved", "ig_reels_avg_watch_time", "reels_skip_rate")
IG_SETTLED = ("reach", "likes", "comments", "shares", "saved")  # if Instagram refuses the in-development ones
FB_METRICS = ("blue_reels_play_count", "post_impressions_unique", "post_video_avg_time_watched",
              "post_video_social_actions", "post_video_likes_by_reaction_type")
FB_SETTLED = ("blue_reels_play_count",)
TIMEOUT = 25.0
TIKTOK_LINK = re.compile(r"tiktok\.com/(?:@[\w.\-]+/)?video/(\d{6,25})")


@dataclass
class Result:
    numbers: dict[int, dict[str, float]] = field(default_factory=dict)  # post id: metrics
    problems: dict[int, str] = field(default_factory=dict)  # post id: why there are no numbers
    remote: dict[int, dict] = field(default_factory=dict)  # post id: ids found on the way (TikTok's video id)
    platform_problem: str = ""  # the whole platform: not connected, reconnect, missing permission
    retry: bool = False  # nothing came back for a passing reason (network, busy): try again soon


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f >= 0 else None  # no NaN, no negatives


def _answer(resp: httpx.Response) -> tuple[int, dict]:
    try:
        data = resp.json() if resp.content else {}
    except ValueError:
        data = {}
    return resp.status_code, data if isinstance(data, dict) else {}


def _token(pid: str) -> str:
    from backend.services import accounts

    return accounts.access_token(pid)


def _platform_down(exc: AccountError, name: str) -> Result:
    return Result(platform_problem=exc.friendly.message if exc.reconnect or exc.code == "account_setup"
                  else f"{name} didn't give the numbers: {exc.friendly.message}", retry=not exc.reconnect and exc.code != "account_setup")


# --- YouTube -------------------------------------------------------------------------------------------------------

def youtube(posts: list[dict]) -> Result:
    out = Result()
    ids = {p["id"]: str((p.get("remote") or {}).get("video_id") or "") for p in posts}
    for pid_, vid in ids.items():
        if not vid:
            out.problems[pid_] = "YouTube didn't give this post an id, so its numbers can't be read."
    wanted = [v for v in ids.values() if v]
    if not wanted:
        return out
    try:
        token = _token("youtube")
    except AccountError as exc:
        return _platform_down(exc, "YouTube")
    auth = {"Authorization": f"Bearer {token}"}
    stats: dict[str, dict[str, float]] = {}
    try:
        for i in range(0, len(wanted), 50):
            batch = wanted[i:i + 50]
            data = base.json_of(base.send("GET", YT_VIDEOS, params={"part": "statistics", "id": ",".join(batch)},
                                          headers=auth, timeout=TIMEOUT), "YouTube", lambda r, d: r.status_code == 401)
            for item in data.get("items") or []:
                s = item.get("statistics") or {}
                stats[str(item.get("id"))] = {k: v for k, v in {
                    "views": _num(s.get("viewCount")), "likes": _num(s.get("likeCount")),
                    "comments": _num(s.get("commentCount"))}.items() if v is not None}
    except Network:
        return Result(retry=True, platform_problem="YouTube couldn't be reached. ClipMaker tries again later.")
    except AccountError as exc:
        return _platform_down(exc, "YouTube")
    detail = _youtube_analytics(auth, [p for p in posts if ids[p["id"]] in stats], ids)
    for p in posts:
        vid = ids[p["id"]]
        if not vid:
            continue
        if vid not in stats:
            out.problems[p["id"]] = "YouTube doesn't show this video any more (it may be deleted or private)."
            continue
        out.numbers[p["id"]] = {**detail.get(vid, {}), **stats[vid]}
    return out


def _youtube_analytics(auth: dict, posts: list[dict], ids: dict[int, str]) -> dict[str, dict[str, float]]:
    """Engaged views, shares and watch time, lifetime so far. Missing (not yet ready, or refused) is fine."""
    if not posts:
        return {}
    first = min(p.get("posted_at") or 0 for p in posts)
    start = (dt.datetime.fromtimestamp(first, dt.timezone.utc) - dt.timedelta(days=1)).date().isoformat()
    end = dt.datetime.now(dt.timezone.utc).date().isoformat()
    out: dict[str, dict[str, float]] = {}
    vids = [ids[p["id"]] for p in posts]
    for i in range(0, len(vids), 200):
        params = {"ids": "channel==MINE", "startDate": start, "endDate": end, "dimensions": "video",
                  "metrics": "views,engagedViews,likes,comments,shares,averageViewDuration,averageViewPercentage",
                  "filters": "video==" + ",".join(vids[i:i + 200]), "sort": "-views", "maxResults": "200"}
        try:
            code, data = _answer(base.send("GET", YT_ANALYTICS, params=params, headers=auth, timeout=TIMEOUT))
        except Network:
            return out
        if code >= 400:
            return out
        names = [str(h.get("name")) for h in data.get("columnHeaders") or []]
        for row in data.get("rows") or []:
            r = dict(zip(names, row))
            vid = str(r.get("video") or "")
            if not vid or not _num(r.get("views")):
                continue  # Analytics hasn't caught up with this video yet
            out[vid] = {k: v for k, v in {
                "engaged_views": _num(r.get("engagedViews")), "shares": _num(r.get("shares")),
                "avg_watch_s": _num(r.get("averageViewDuration")),
                "avg_view_pct": _num(r.get("averageViewPercentage"))}.items() if v is not None}
    return out


# --- Instagram -----------------------------------------------------------------------------------------------------

def _graph_values(data: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m in data.get("data") or []:
        vals = m.get("values") or []
        value = vals[-1].get("value") if vals and isinstance(vals[-1], dict) else m.get("total_value", {}).get("value")
        out[str(m.get("name"))] = value
    return out


def _meta_error(data: dict) -> tuple[int, str]:
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    return int(err.get("code") or 0), str(err.get("message") or "")[:200]


def instagram(posts: list[dict]) -> Result:
    out = Result()
    try:
        token = _token("instagram")
    except AccountError as exc:
        return _platform_down(exc, "Instagram")
    for p in posts:
        media = str((p.get("remote") or {}).get("media_id") or "")
        if not media:
            out.problems[p["id"]] = "Instagram didn't give this post an id, so its numbers can't be read."
            continue
        values = None
        for metrics in (IG_METRICS, IG_SETTLED):
            try:
                code, data = _answer(base.send("GET", f"{IG_GRAPH}/{media}/insights", timeout=TIMEOUT,
                                               params={"metric": ",".join(metrics), "access_token": token}))
            except Network:
                out.retry = True
                out.platform_problem = "Instagram couldn't be reached. ClipMaker tries again later."
                return out
            err, said = _meta_error(data)
            if code < 400:
                values = _graph_values(data)
                break
            if err in (190, 102) or code == 401:
                out.platform_problem = "Instagram no longer accepts ClipMaker's sign-in. Reconnect it in Accounts."
                return out
            if err in (10, 200) or code == 403:
                out.platform_problem = ("Instagram says ClipMaker may not read statistics. Reconnect Instagram and allow "
                                        "instagram_business_manage_insights.")
                return out
            if err == 4 or code == 429:
                out.retry = True
                out.platform_problem = "Instagram says ClipMaker is asking too often. It tries again later."
                return out
            if err != 100:
                out.problems[p["id"]] = f"Instagram didn't give the numbers: {said or f'error {code}'}"
                break
        if values is None:
            out.problems.setdefault(p["id"], "Instagram didn't give the numbers for this Reel.")
            continue
        watch_ms = _num(values.get("ig_reels_avg_watch_time"))
        out.numbers[p["id"]] = {k: v for k, v in {
            "views": _num(values.get("views")), "reach": _num(values.get("reach")), "likes": _num(values.get("likes")),
            "comments": _num(values.get("comments")), "shares": _num(values.get("shares")),
            "saves": _num(values.get("saved")), "avg_watch_s": watch_ms / 1000 if watch_ms is not None else None,
            "skip_rate": _num(values.get("reels_skip_rate"))}.items() if v is not None}
    return out


# --- Facebook ------------------------------------------------------------------------------------------------------

def _total(value: Any, keys: tuple[str, ...] = ()) -> Optional[float]:
    """A number, or the sum of the named keys of a {key: number} answer (reactions, actions)."""
    if isinstance(value, dict):
        nums = [_num(v) for k, v in value.items() if not keys or k.upper() in keys]
        nums = [n for n in nums if n is not None]
        return sum(nums) if nums else None
    return _num(value)


def facebook(posts: list[dict]) -> Result:
    out = Result()
    try:
        token = _token("facebook")
    except AccountError as exc:
        return _platform_down(exc, "Facebook")
    for p in posts:
        vid = str((p.get("remote") or {}).get("video_id") or "")
        if not vid:
            out.problems[p["id"]] = "Facebook didn't give this Reel an id, so its numbers can't be read."
            continue
        values = None
        for metrics in (FB_METRICS, FB_SETTLED):
            try:
                code, data = _answer(base.send("GET", f"{FB_GRAPH}/{vid}/video_insights", timeout=TIMEOUT,
                                               params={"metric": ",".join(metrics), "access_token": token}))
            except Network:
                out.retry = True
                out.platform_problem = "Facebook couldn't be reached. ClipMaker tries again later."
                return out
            err, said = _meta_error(data)
            if code < 400:
                values = _graph_values(data)
                break
            if err in (190, 102) or code == 401:
                out.platform_problem = "Facebook no longer accepts ClipMaker's sign-in. Reconnect it in Accounts."
                return out
            if err in (10, 200) or code == 403:
                out.platform_problem = ("Facebook says ClipMaker may not read your Page's Reel statistics. Reconnect "
                                        "Facebook and allow read_insights and pages_read_engagement.")
                return out
            if err == 4 or err == 32 or code == 429:
                out.retry = True
                out.platform_problem = "Facebook says ClipMaker is asking too often. It tries again later."
                return out
            if err != 100:
                out.problems[p["id"]] = f"Facebook didn't give the numbers: {said or f'error {code}'}"
                break
        if values is None:
            out.problems.setdefault(p["id"], "Facebook didn't give the numbers for this Reel.")
            continue
        actions = values.get("post_video_social_actions")
        watch_ms = _num(values.get("post_video_avg_time_watched"))
        out.numbers[p["id"]] = {k: v for k, v in {
            "views": _num(values.get("blue_reels_play_count")), "reach": _num(values.get("post_impressions_unique")),
            "likes": _total(values.get("post_video_likes_by_reaction_type")),
            "comments": _total(actions, ("COMMENT",)) if isinstance(actions, dict) else None,
            "shares": _total(actions, ("SHARE",)) if isinstance(actions, dict) else None,
            "avg_watch_s": watch_ms / 1000 if watch_ms is not None else None}.items() if v is not None}
    return out


# --- TikTok --------------------------------------------------------------------------------------------------------

def tiktok_id(post: dict) -> str:
    """The TikTok video's id: found before, or in the link the user gave after posting it."""
    remote = post.get("remote") or {}
    if remote.get("video_id"):
        return str(remote["video_id"])
    m = TIKTOK_LINK.search(post.get("remote_url") or "")
    return m.group(1) if m else ""


def _tt(method: str, url: str, token: str, fields: str, body: dict) -> dict:
    code, data = _answer(base.send(method, url, params={"fields": fields}, json=body, timeout=TIMEOUT,
                                   headers={"Authorization": f"Bearer {token}"}))
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    if code == 401 or err.get("code") in ("access_token_invalid", "scope_not_authorized_token_expired"):
        raise AccountError("platform_refused", "TikTok no longer accepts ClipMaker's sign-in. Reconnect it in Accounts.",
                           reconnect=True)
    if err.get("code") == "scope_not_authorized":
        raise AccountError("account_setup", "TikTok says ClipMaker may not read your videos. Reconnect TikTok and allow "
                                            "video.list.")
    if code == 429 or err.get("code") == "rate_limit_exceeded":
        raise AccountError("platform_refused", "TikTok says ClipMaker is asking too often.")
    if code >= 400 or (err.get("code") not in (None, "ok")):
        raise AccountError("platform_refused", f"TikTok didn't give the numbers ({err.get('code') or code}).")
    return data.get("data") if isinstance(data.get("data"), dict) else {}


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^\w#@ ]+", " ", (text or "").lower()).split())


def _match_tiktok(token: str, posts: list[dict]) -> dict[int, str]:
    """Posts without a link: look for their caption among the account's 20 latest videos, posted within 2 days."""
    data = _tt("POST", TT_LIST, token, "id,create_time,video_description,title", {"max_count": 20})
    videos = data.get("videos") or []
    found: dict[int, str] = {}
    for p in posts:
        caption = _words(((p.get("sent") or {}).get("caption") or ""))[:60]
        at = p.get("posted_at") or 0
        if len(caption) < 8:
            continue
        hits = [str(v.get("id")) for v in videos if abs((_num(v.get("create_time")) or 0) - at) <= 2 * 86400
                and _words(v.get("video_description") or v.get("title") or "").startswith(caption[:40])]
        if len(hits) == 1:
            found[p["id"]] = hits[0]
    return found


def tiktok(posts: list[dict]) -> Result:
    out = Result()
    try:
        token = _token("tiktok")
    except AccountError as exc:
        r = _platform_down(exc, "TikTok")
        if exc.code == "account_setup":
            r.platform_problem = ("Connect TikTok in Accounts (it only reads your videos' numbers) to see stats for "
                                  "the TikTok posts you finished yourself.")
        return r
    ids = {p["id"]: tiktok_id(p) for p in posts}
    try:
        missing = [p for p in posts if not ids[p["id"]]]
        if missing:
            for post_id, vid in _match_tiktok(token, missing).items():
                ids[post_id] = vid
                out.remote[post_id] = {"video_id": vid}
        wanted = [v for v in ids.values() if v]
        stats: dict[str, dict[str, float]] = {}
        for i in range(0, len(wanted), 20):
            data = _tt("POST", TT_QUERY, token, "id,view_count,like_count,comment_count,share_count",
                       {"filters": {"video_ids": wanted[i:i + 20]}})
            for v in data.get("videos") or []:
                stats[str(v.get("id"))] = {k: n for k, n in {
                    "views": _num(v.get("view_count")), "likes": _num(v.get("like_count")),
                    "comments": _num(v.get("comment_count")), "shares": _num(v.get("share_count"))}.items() if n is not None}
    except Network:
        return Result(retry=True, platform_problem="TikTok couldn't be reached. ClipMaker tries again later.")
    except AccountError as exc:
        return _platform_down(exc, "TikTok")
    for p in posts:
        vid = ids[p["id"]]
        if not vid:
            out.problems[p["id"]] = "ClipMaker couldn't tell which TikTok video this is. Add its link to see its numbers."
        elif vid not in stats:
            out.problems[p["id"]] = "TikTok doesn't show this video (it may be private, deleted or not yours)."
        else:
            out.numbers[p["id"]] = stats[vid]
    return out


FETCHERS = {"youtube": youtube, "instagram": instagram, "facebook": facebook, "tiktok": tiktok}
