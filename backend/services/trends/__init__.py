"""Trends and recommendations (brief section 13).

- **Niche profile** (13.1): keywords, language, region and similar public YouTube channels to watch, in Settings;
  keywords can be suggested from the user's own transcripts and are added only when the user confirms them.
- **Sources** (13.2): the YouTube Data API with the user's own connected account (searches for the niche keywords
  over the last 7 days by view count, the watched channels' recent uploads), the user's own numbers (Insights and
  what ClipMaker has learned), and, with a key and within the AI budget, a weekly briefing by Claude with web
  search. Google Trends' API is alpha by application only: not used. YouTube's "most popular" chart only covers
  music, films and gaming since July 2025: not used. Never a video download, never scraping.
- **Refresh**: once a day by itself when the niche is set and YouTube is connected, or with the Refresh button
  (which shows the cost first). At most `youtube.DAILY_SEARCHES` searches a day (Pacific time, when YouTube's
  allowance starts again), `MAX_SEARCHES_PER_RUN` per refresh, rotating through the keywords.
- **Screen** (13.3): trend cards with evidence, matches in the library, formats that are working, ideas to film
  next, the briefing; each with when its data was fetched. Alerts (optional) when a keyword's recent videos speed
  up sharply, or a library match appears.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import statistics
import threading
from dataclasses import dataclass, field
from typing import Optional
from zoneinfo import ZoneInfo

from backend import db
from backend.services.accounts.core import AccountError
from backend.services.trends import analyse, briefing, library, youtube

log = logging.getLogger(__name__)

MAX_KEYWORDS = 12
MAX_CHANNELS = 10
AUTO_EVERY = 20 * 3600  # a refresh by itself at most this often
BRIEFING_EVERY = 7 * 86400
KEEP = 35 * 86400  # videos published longer ago are forgotten
RISE = 2.0  # a keyword's recent videos this many times faster than a day before: an alert
PACIFIC = ZoneInfo("America/Los_Angeles")

_lock = threading.Lock()
state = {"refreshing": False, "briefing": False, "ticking": False, "briefing_problem": ""}


class TrendsError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# --- niche profile --------------------------------------------------------------------------------------------------

@dataclass
class Profile:
    keywords: list[str] = field(default_factory=list)
    language: str = ""
    region: str = ""
    channels: list[dict] = field(default_factory=list)
    alerts: bool = False
    briefing_weekly: bool = False

    @property
    def is_set(self) -> bool:
        return bool(self.keywords or self.channels)


def profile() -> Profile:
    s = db.all_settings()
    return Profile(keywords=[str(k) for k in s.get("trends_keywords") or []],
                   language=str(s.get("trends_language") or ""), region=str(s.get("trends_region") or ""),
                   channels=[c for c in s.get("trends_channels") or [] if isinstance(c, dict) and c.get("id")],
                   alerts=bool(s.get("trends_alerts")), briefing_weekly=bool(s.get("trends_briefing_weekly")))


def clean_keyword(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s'&+\-]", " ", text).split())[:40]


def save_profile(*, keywords: Optional[list[str]] = None, language: Optional[str] = None,
                 region: Optional[str] = None, alerts: Optional[bool] = None,
                 briefing_weekly: Optional[bool] = None) -> Profile:
    if keywords is not None:
        seen: dict[str, str] = {}
        for k in keywords:
            c = clean_keyword(str(k))
            if c and c.lower() not in seen:
                seen[c.lower()] = c
        if len(seen) > MAX_KEYWORDS:
            raise TrendsError("too_many", f"Up to {MAX_KEYWORDS} keywords: keep the ones that matter most.")
        db.set_setting("trends_keywords", list(seen.values()))
    if language is not None:
        if language and not re.fullmatch(r"[a-z]{2}", language):
            raise TrendsError("bad_language", "Choose a language from the list.")
        db.set_setting("trends_language", language)
    if region is not None:
        if region and not re.fullmatch(r"[A-Z]{2}", region):
            raise TrendsError("bad_region", "Choose a region from the list.")
        db.set_setting("trends_region", region)
    if alerts is not None:
        db.set_setting("trends_alerts", bool(alerts))
    if briefing_weekly is not None:
        db.set_setting("trends_briefing_weekly", bool(briefing_weekly))
    return profile()


def add_channel(text: str) -> Profile:
    p = profile()
    if len(p.channels) >= MAX_CHANNELS:
        raise TrendsError("too_many", f"Up to {MAX_CHANNELS} channels.")
    if not youtube_connected():
        raise TrendsError("youtube_off", "Connect YouTube in Accounts first: ClipMaker looks channels up there.")
    try:
        found = youtube.find_channel(text)
    except ValueError:
        raise TrendsError("bad_channel", "Type a channel's @handle or paste its link.") from None
    except AccountError as exc:
        raise TrendsError("youtube", exc.friendly.message) from None
    if found is None:
        raise TrendsError("not_found", "YouTube doesn't know that channel. Check the @handle.")
    if any(c["id"] == found["id"] for c in p.channels):
        return p
    db.set_setting("trends_channels", [*p.channels, {"id": found["id"], "title": found["title"],
                                                     "handle": found["handle"]}])
    return profile()


def remove_channel(channel_id: str) -> Profile:
    db.set_setting("trends_channels", [c for c in profile().channels if c["id"] != channel_id])
    return profile()


def suggest_keywords() -> list[str]:
    return library.suggestions(profile().keywords)


def language() -> str:
    return profile().language or library.main_language()


def youtube_connected() -> bool:
    from backend.services.accounts import core

    return core.record("youtube").get("status") == "connected"


# --- refreshing -----------------------------------------------------------------------------------------------------

def _day_start(now: float) -> float:
    local = dt.datetime.fromtimestamp(now, PACIFIC)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def searches_left(now: float) -> int:
    with db.db() as conn:
        used = conn.execute("SELECT COALESCE(SUM(searches), 0) AS n FROM trend_runs WHERE at>=?",
                            (_day_start(now),)).fetchone()["n"]
    return max(0, youtube.DAILY_SEARCHES - int(used))


def next_keywords(p: Profile, now: float) -> list[str]:
    """The keywords to search this time: the ones searched longest ago first, as many as today allows."""
    n = min(youtube.MAX_SEARCHES_PER_RUN, searches_left(now))
    with db.db() as conn:
        last = {r["keyword"]: r["at"] for r in conn.execute(
            "SELECT keyword, MAX(at) AS at FROM trend_keyword_stats GROUP BY keyword")}
    order = sorted(range(len(p.keywords)), key=lambda i: (last.get(p.keywords[i], 0.0), i))
    return [p.keywords[i] for i in order[:n]]


def cost(now: float) -> dict:
    """What a refresh would spend, shown before it runs."""
    p = profile()
    kws = next_keywords(p, now)
    left = searches_left(now)
    if not youtube_connected():
        words = "Connect YouTube in Accounts first."
    elif p.keywords and not kws:
        words = ("Today's YouTube searches are used up, so only the channels you watch are checked (free). "
                 "Searches start again at midnight, Pacific time.")
    else:
        parts = []
        if kws:
            parts.append(f"{len(kws)} of today's {left} remaining YouTube searches (" +
                         ", ".join(f"“{k}”" for k in kws) + ")")
        if p.channels:
            parts.append(f"a look at the {len(p.channels)} channel{'s' if len(p.channels) != 1 else ''} you watch")
        words = ("Uses " + " and ".join(parts) + ". Free: it counts against YouTube's daily allowance for your "
                 "account, not money. Nothing is sent to AI.") if parts else "Add keywords or channels first."
    return {"keywords": kws, "searches_left": left, "words": words,
            "possible": youtube_connected() and p.is_set and not state["refreshing"]}


def refresh(now: float, manual: bool = False) -> dict:
    """Search, read the watched channels, store what was found, send alerts. Returns {searches, videos, problem}."""
    p = profile()
    if not p.is_set:
        raise TrendsError("no_niche", "Tell ClipMaker what your videos are about first.")
    if not youtube_connected():
        raise TrendsError("youtube_off", "Connect YouTube in Accounts to see what's rising there.")
    keywords = next_keywords(p, now)
    found: dict[str, set[str]] = {}
    calls: Optional[youtube.Calls] = None
    problem = ""
    fetched: list[dict] = []
    chans: dict[str, dict] = {}
    watched_recent: dict[str, list[dict]] = {}
    try:
        calls = youtube.Calls(youtube.token())
        since = now - analyse.WEEK
        lang, region = language(), p.region
        for kw in keywords:
            for vid in youtube.search(calls, kw, since, region, lang):
                found.setdefault(vid, set()).add(kw)
        if p.channels:
            info = youtube.channels(calls, [c["id"] for c in p.channels])
            chans.update(info)
            for cid, c in info.items():
                if c.get("uploads"):
                    ids = youtube.uploads(calls, c["uploads"])
                    watched_recent[cid] = [{"video_id": v} for v in ids]
                    for vid in ids:
                        found.setdefault(vid, set()).add("channel")
        fetched = youtube.videos(calls, list(found))
        missing = sorted({v["channel_id"] for v in fetched} - set(chans))
        if missing:
            chans.update(youtube.channels(calls, missing))
    except AccountError as exc:
        problem = ("YouTube's daily allowance for searches is used up. ClipMaker tries again tomorrow."
                   if youtube.quota_problem(exc) else exc.friendly.message)
    _store(now, fetched, found, chans, watched_recent, keywords)
    with db.db() as conn:
        conn.execute("INSERT INTO trend_runs(at, manual, searches, units, ok, problem) VALUES(?,?,?,?,?,?)",
                     (now, int(manual), calls.searches if calls else 0, calls.units if calls else 0,
                      int(not problem), problem or None))
    if not problem and p.alerts:
        try:
            _alerts(now, keywords)
        except Exception:
            log.exception("trend alerts failed")
    return {"searches": calls.searches if calls else 0, "videos": len(fetched), "problem": problem}


def _store(now: float, fetched: list[dict], found: dict[str, set[str]], chans: dict[str, dict],
           watched_recent: dict[str, list[dict]], keywords: list[str]) -> None:
    by_id = {v["video_id"]: v for v in fetched}
    with db.db() as conn:
        for v in fetched:
            old = conn.execute("SELECT found_by FROM trend_videos WHERE video_id=?", (v["video_id"],)).fetchone()
            tags = sorted(set(db.loads(old["found_by"], []) if old else []) | found.get(v["video_id"], set()))
            conn.execute(
                "INSERT INTO trend_videos(video_id, channel_id, channel_title, title, description, tags, published_at,"
                " duration_s, views, likes, comments, found_by, fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(video_id) DO UPDATE SET channel_title=excluded.channel_title, title=excluded.title,"
                " description=excluded.description, tags=excluded.tags, duration_s=excluded.duration_s,"
                " views=excluded.views, likes=excluded.likes, comments=excluded.comments,"
                " found_by=excluded.found_by, fetched_at=excluded.fetched_at",
                (v["video_id"], v["channel_id"], v["channel_title"], v["title"], v["description"], db.dumps(v["tags"]),
                 v["published_at"], v["duration_s"], v["views"], v["likes"], v["comments"], db.dumps(tags), now))
        for cid, c in chans.items():
            recent = [by_id[x["video_id"]] for x in watched_recent.get(cid, []) if x["video_id"] in by_id]
            usual, per_week = youtube.channel_usual(recent, now) if cid in watched_recent else (None, None)
            conn.execute(
                "INSERT INTO trend_channels(channel_id, title, avg_views, median_recent, uploads_per_week, fetched_at)"
                " VALUES(?,?,?,?,?,?) ON CONFLICT(channel_id) DO UPDATE SET title=excluded.title,"
                " avg_views=excluded.avg_views, median_recent=COALESCE(excluded.median_recent, median_recent),"
                " uploads_per_week=COALESCE(excluded.uploads_per_week, uploads_per_week), fetched_at=excluded.fetched_at",
                (cid, c["title"], c["avg_views"], usual, per_week, now))
        for kw in keywords:
            mine = sorted((v for v in fetched if kw in found.get(v["video_id"], set())),
                          key=lambda v: -(v["views"] or 0))[:10]
            speeds = [(v["views"] or 0) / max(1.0, (now - v["published_at"]) / 3600) for v in mine]
            conn.execute("INSERT OR REPLACE INTO trend_keyword_stats(keyword, at, videos, median_speed) VALUES(?,?,?,?)",
                         (kw, now, len(mine), statistics.median(speeds) if speeds else 0.0))
        conn.execute("DELETE FROM trend_videos WHERE published_at<?", (now - KEEP,))


def _alerted(key: str, now: float) -> bool:
    with db.db() as conn:
        return conn.execute("INSERT OR IGNORE INTO trend_alerts(key, at) VALUES(?,?)", (key, now)).rowcount == 0


def _alerts(now: float, keywords: list[str]) -> None:
    from backend.services import notify

    week = dt.date.fromtimestamp(now).isocalendar()
    with db.db() as conn:
        for kw in keywords:
            rows = conn.execute("SELECT at, videos, median_speed FROM trend_keyword_stats WHERE keyword=?"
                                " ORDER BY at DESC LIMIT 20", (kw,)).fetchall()
            if not rows or rows[0]["videos"] < 5:
                continue
            before = next((r for r in rows[1:] if r["at"] <= now - AUTO_EVERY and r["median_speed"] > 0), None)
            if before and rows[0]["median_speed"] >= RISE * before["median_speed"]:
                if not _alerted(f"rise:{kw}:{week[0]}-{week[1]}", now):
                    notify.add("trend", f"“{kw}” is rising sharply",
                               f"Recent videos about it are getting about {rows[0]['median_speed'] / before['median_speed']:.1f}× "
                               "the views an hour they got a day before.", "/trends")
    for t in _trends(now):
        for m in library.matches(t.term, most=1):
            if m.clip_id is None and not _alerted(f"match:{t.term}:{m.project_id}", now):
                notify.add("trend", f"A library match for “{t.term}”",
                           f"You talk about it in {notify.quote(m.project_title)}. Make clips from it in Trends.",
                           "/trends")


def start_refresh(now: float) -> bool:
    """Refresh in the background (the Refresh button). False if one is already running."""
    if not _claim("refreshing"):
        return False

    def work() -> None:
        try:
            refresh(now, manual=True)
        except TrendsError as exc:
            with db.db() as conn:
                conn.execute("INSERT INTO trend_runs(at, manual, ok, problem) VALUES(?,?,0,?)", (now, 1, exc.message))
        except Exception:
            log.exception("trends refresh failed")
        finally:
            state["refreshing"] = False

    threading.Thread(target=work, name="trends-refresh", daemon=True).start()
    return True


def start_briefing(now: float) -> bool:
    if not _claim("briefing"):
        return False
    state["briefing_problem"] = ""

    def work() -> None:
        try:
            p = profile()
            briefing.run(p.keywords, language(), p.region, dt.date.fromtimestamp(now))
        except briefing.BriefingError as exc:
            state["briefing_problem"] = exc.message
        except Exception:
            log.exception("trend briefing failed")
            state["briefing_problem"] = "The briefing didn't work this time. Try again later."
        finally:
            state["briefing"] = False

    threading.Thread(target=work, name="trends-briefing", daemon=True).start()
    return True


def last_run(ok_only: bool = False) -> Optional[dict]:
    with db.db() as conn:
        row = conn.execute("SELECT * FROM trend_runs" + (" WHERE ok=1" if ok_only else "") + " ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


TICK = 600  # seconds between background checks


def _claim(flag: str) -> bool:
    with _lock:
        if state[flag]:
            return False
        state[flag] = True
        return True


def tick(now: float) -> None:
    """The background check: a refresh once a day, and the weekly briefing when it's switched on."""
    p = profile()
    if p.is_set and youtube_connected():
        last = last_run()
        if (last is None or now - last["at"] >= AUTO_EVERY) and _claim("refreshing"):
            try:
                refresh(now)
            except TrendsError:
                pass
            finally:
                state["refreshing"] = False
    if p.briefing_weekly and p.keywords and briefing_offer()["available"]:
        last_b = briefing.latest()
        if (last_b is None or now - last_b["at"] >= BRIEFING_EVERY) and _claim("briefing"):
            state["briefing_problem"] = ""
            try:
                briefing.run(p.keywords, language(), p.region, dt.date.fromtimestamp(now))
            except briefing.BriefingError as exc:
                state["briefing_problem"] = exc.message
            finally:
                state["briefing"] = False


def start_tick(now: float) -> None:
    """Run the background check in its own thread, so a slow answer never holds up posting."""
    if not _claim("ticking"):
        return

    def work() -> None:
        try:
            tick(now)
        except Exception:
            log.exception("trends check failed")
        finally:
            state["ticking"] = False

    threading.Thread(target=work, name="trends-tick", daemon=True).start()


def briefing_offer() -> dict:
    from backend.services import budget, secrets

    worst = briefing.worst_cost()
    if not secrets.has_api_key():
        return {"available": False, "reason": "Add your Anthropic key in Settings to get a weekly Trend briefing.",
                "cost_words": ""}
    if budget.paused():
        return {"available": False, "reason": budget.pause_note(), "cost_words": ""}
    left = max(0.0, budget.cap() - budget.spent()) if budget.cap() > 0 else None
    words = (f"Costs up to {budget.money(worst)} from your AI budget (at most {briefing.MAX_SEARCHES} web searches at "
             f"$0.01 each, plus reading the results)" + (f"; {budget.money(left)} is left this month." if left is not None else "."))
    if left is not None and worst > left:
        return {"available": False, "reason": f"It could cost up to {budget.money(worst)}, more than the "
                                              f"{budget.money(left)} left in this month's AI budget.", "cost_words": words}
    return {"available": True, "reason": "", "cost_words": words}


# --- what the screen shows ------------------------------------------------------------------------------------------

def _videos() -> list[dict]:
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM trend_videos")]
    for r in rows:
        r["tags"] = db.loads(r["tags"], [])
        r["found_by"] = db.loads(r["found_by"], [])
    return rows


def _channels() -> dict[str, dict]:
    with db.db() as conn:
        return {r["channel_id"]: dict(r) for r in conn.execute("SELECT * FROM trend_channels")}


def _trends(now: float) -> list[analyse.Trend]:
    p = profile()
    videos = _videos()
    with db.db() as conn:
        first = conn.execute("SELECT MIN(at) AS at FROM trend_runs WHERE ok=1").fetchone()["at"]
    watched = {c["id"] for c in p.channels}
    keep = set(p.keywords) | {"channel"}
    for v in videos:  # only what the current profile looks for
        v["found_by"] = [k for k in v["found_by"] if k in keep]
    videos = [v for v in videos if v["found_by"] or v["channel_id"] in watched]
    return analyse.find(videos, _channels(), p.keywords, now, history=videos,
                        looked_a_week_ago=first is not None and first <= now - analyse.WEEK)


def _learned() -> dict:
    """What has worked on the user's own posts, when there is enough to say (the learning model, section 12)."""
    from backend.services.insights import learn

    out: dict = {}
    try:
        m = learn.model()
        off = learn.switched_off()
    except Exception:
        log.exception("couldn't read what was learned")
        return out
    for rid in ("length", "hook", "topic"):
        r = m.rules.get(rid)
        if r is not None and rid not in off and r.enough and r.best is not None and r.best.effect > 0:
            out[rid] = (r, r.best)
    return out


HOOKS = {
    "teaser": "A teaser opening: start with the result or the most surprising line, then explain.",
    "question": "A question opening: ask it out loud in the first second.",
    "statement": "A plain opening: say your main point in one sentence.",
}
TITLES = {
    "question": "Is {t} really worth it?", "list": "3 things I wish I knew about {t}",
    "experience": "I tried {t} so you don't have to", "versus": "{T}: which way is better?",
    "quick": "{T} in under a minute", "teaser": "The {t} mistake almost everyone makes",
    "statement": "Here's the truth about {t}", None: "What nobody tells you about {t}",
}


def _hook(t: analyse.Trend, learned: dict) -> tuple[Optional[str], str]:
    if "hook" in learned:
        r, o = learned["hook"]
        return o.value, f"{HOOKS.get(o.value, o.label)} It has worked best on your posts."
    if t.style == "question":
        return "question", HOOKS["question"]
    return None, HOOKS["teaser"]


def _length(t: analyse.Trend, learned: dict) -> str:
    n = analyse.length_seconds(t)
    out = f"About {n} s, typical for these videos." if n else "These videos vary in length."
    if "length" in learned:
        out += f" Your own posts have done best {learned['length'][1].label}."
    return out


def view(now: float) -> dict:
    from backend.services.insights import learn

    p = profile()
    ok = last_run(ok_only=True)
    last = last_run()
    fetched = ok["at"] if ok else None
    trends = _trends(now) if p.is_set else []
    learned = _learned()
    cards = []
    for t in trends:
        level, fit_words = analyse.fit(t, library.mentions)
        _style, hook_words = _hook(t, learned)
        cards.append({
            "id": re.sub(r"[^a-z0-9]+", "-", t.term), "topic": analyse.label(t.term), "term": t.term,
            "why": analyse.why_words(t), "fresh": analyse.fresh_words(t), "fit": level, "fit_words": fit_words,
            "angle": analyse.angle(t), "length": _length(t, learned), "hook": hook_words,
            "evidence": [{"title": m.video["title"], "channel": m.video["channel_title"],
                          "url": f"https://www.youtube.com/watch?v={m.video['video_id']}",
                          "published_at": m.video["published_at"], "published_words": analyse.ago(m.age_h),
                          "views_words": f"{analyse.compact(m.video['views'] or 0)} views",
                          "ratio_words": f"{m.ratio:.1f}× the channel's {m.usual_kind}"} for m in t.items[:3]],
            "matches": [vars(m) for m in library.matches(t.term)],
        })
    ideas = []
    for t in trends[:5]:
        style, hook_words = _hook(t, learned)
        key = style if style in TITLES else t.style
        why = [f"Rising: {len(t.items)} videos this week, typically {t.median_ratio:.1f}× their channel's views."]
        if "hook" in learned:
            why.append(learn.best_words(*learned["hook"]))
        if "length" in learned:
            why.append(learn.best_words(*learned["length"]))
        ideas.append({"title": TITLES[key].format(t=t.term, T=analyse.label(t.term)), "hook": hook_words,
                      "length": _length(t, learned), "why": why})
    if len(ideas) < 5 and "topic" in learned:
        r = learned["topic"][0]
        for o in r.options:
            if len(ideas) >= 5 or o.effect <= 0 or o.n < 3:
                break
            if any(o.value in c["term"] or c["term"] in o.value for c in cards):
                continue
            style = learned["hook"][1].value if "hook" in learned else None
            ideas.append({"title": TITLES.get(style, TITLES[None]).format(t=o.value, T=analyse.label(o.value)),
                          "hook": HOOKS.get(style or "teaser", HOOKS["teaser"]),
                          "length": f"Your own posts have done best {learned['length'][1].label}." if "length" in learned
                          else "Short: under a minute.",
                          "why": [f"Your posts about “{o.value}” did {learn.effect_words(o)} (an estimate from "
                                  f"{learn.posts_words(o.n)})."]})
    b = briefing.latest()
    return {
        "profile_set": p.is_set, "keywords": p.keywords, "youtube_connected": youtube_connected(),
        "fetched_at": fetched, "problem": (last or {}).get("problem") if last and not last["ok"] else None,
        "refreshing": state["refreshing"], "searches_left": searches_left(now),
        "trends": cards,
        "formats": [vars(f) for f in analyse.formats(_videos(), _channels(), [c["id"] for c in p.channels], now)]
        if p.is_set else [],
        "ideas": ideas,
        "briefing": b, "briefing_offer": briefing_offer(), "briefing_running": state["briefing"],
        "briefing_problem": state["briefing_problem"], "briefing_weekly": p.briefing_weekly, "alerts": p.alerts,
    }
