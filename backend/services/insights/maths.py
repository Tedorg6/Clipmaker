"""The comparisons behind the Insights screen (brief section 11), kept small and explainable.

- **Fair comparison**: a post's views at an age (1 h, 24 h, 48 h, 7 days) divided by the median views of the
  user's posts on the same platform at that same age. 1.0 is "your usual"; 2.0 is twice it. A snapshot stands for
  an age when it was taken between that age and half as long again (48 h: 48 to 72 h), so a late fetch isn't
  compared with punctual ones. A baseline needs at least MIN_BASELINE posts.
- **What's working**: for each fact (length, kind, opening, voices, caption style, hook title, time of day, day of
  the week), the posts with each value against all scored posts, on the log scale so one viral post doesn't
  decide it: effect = exp(mean log score of the value - mean log score of all) - 1. The confidence label comes from
  how many posts stand behind it and how far apart the two groups are for their spread (a two-sample z on the
  logs): under EARLY posts it is only an early signal.
- **Best times**: each platform's posts by weekday and 4-hour block of the local time they went out, the median
  score in each cell, with the number of posts.

No number here is invented: a cell or a finding without posts behind it is simply missing.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any, Iterable, Optional

BUCKETS = (1, 24, 48, 168)  # the ages posts are compared at; later snapshots are shown but not compared
MIN_BASELINE = 3  # posts at an age before "your usual" means anything
EARLY = 8  # posts per value before a finding is more than an early signal (brief section 12.2)
MIN_FINDINGS = 5  # scored posts before any finding is shown
BLOCKS = ((0, 4), (4, 8), (8, 12), (12, 16), (16, 20), (20, 24))
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def window(bucket: int) -> tuple[float, float]:
    return bucket * 0.98, max(bucket * 1.5, bucket + 2)


def at_age(snaps: list[dict], bucket: int) -> Optional[dict]:
    """The numbers this post had at about `bucket` hours: the first snapshot inside its window."""
    lo, hi = window(bucket)
    for s in snaps:
        if lo <= s["age_hours"] <= hi:
            return s["metrics"]
    return None


def median(values: Iterable[float]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if vals else None


@dataclass
class Scored:
    post_id: int
    bucket: int  # the age it's compared at
    views: float
    usual: float  # the median at that age
    score: float  # views / usual


def baselines(posts: list[dict], snaps: dict[int, list[dict]]) -> dict[tuple[str, int], tuple[float, int]]:
    """(platform, age) -> (median views, how many posts) for the public posts that reached that age."""
    out: dict[tuple[str, int], tuple[float, int]] = {}
    for pid in {p["platform"] for p in posts}:
        for b in BUCKETS:
            views = [m.get("views") for p in posts if p["platform"] == pid and public(p)
                     for m in [at_age(snaps.get(p["id"], []), b)] if m and m.get("views") is not None]
            if len(views) >= MIN_BASELINE:
                out[(pid, b)] = (float(median(views)), len(views))
    return out


def public(post: dict) -> bool:
    return (facts_of(post).get("privacy") or "public") == "public"


def facts_of(post: dict) -> dict[str, Any]:
    return ((post.get("sent") or {}).get("facts") or {}) if isinstance(post.get("sent"), dict) else {}


def score(post: dict, snaps: list[dict], base: dict[tuple[str, int], tuple[float, int]]) -> Optional[Scored]:
    """The post against the user's usual at the oldest age both have (7 days, else 48 h, 24 h, 1 h)."""
    if not public(post):
        return None
    for b in reversed(BUCKETS):
        m = at_age(snaps, b)
        usual = base.get((post["platform"], b))
        if m and m.get("views") is not None and usual and usual[0] > 0:
            return Scored(post["id"], b, float(m["views"]), usual[0], float(m["views"]) / usual[0])
    return None


def age_words(hours: float) -> str:
    if hours < 20:
        return f"{max(1, round(hours))} hour" + ("" if round(hours) <= 1 else "s")
    if hours < 24 * 6:
        return f"{round(hours / 24)} day" + ("" if round(hours / 24) == 1 else "s")
    weeks = round(hours / 168)
    return f"{weeks} week" + ("" if weeks == 1 else "s")


def times_words(score: float) -> str:
    """'2.1× your usual', 'about your usual', '0.4× your usual'."""
    if 0.9 <= score <= 1.1:
        return "about your usual"
    return f"{score:.1f}× your usual" if score < 10 else f"{score:.0f}× your usual"


# --- what's working ------------------------------------------------------------------------------------------------

def length_band(s: Optional[float]) -> Optional[str]:
    if s is None:
        return None
    return "under 20 s" if s < 20 else "20 to 40 s" if s < 40 else "40 to 60 s" if s <= 60 else "over 60 s"


def time_block(hour: int) -> str:
    return ("night (10 pm to 6 am)" if hour >= 22 or hour < 6 else "morning (6 to 11 am)" if hour < 11 else
            "midday (11 am to 2 pm)" if hour < 14 else "afternoon (2 to 6 pm)" if hour < 18 else "evening (6 to 10 pm)")


HOOKS = {"teaser": "a teaser opening", "question": "a question opening", "statement": "a plain opening"}
CAPTIONS = {"none": "no captions"}

# fact id -> (title, how to read a value)
FACTS = {
    "length": "Clip length",
    "category": "Kind of clip",
    "hook": "How it opens",
    "voices": "Voices",
    "caption_style": "Caption style",
    "hook_title": "Hook title",
    "time": "Time of day",
    "day": "Day of the week",
}


def values_of(post: dict, local_hour: Optional[int], local_day: Optional[int]) -> dict[str, str]:
    f = facts_of(post)
    out: dict[str, Optional[str]] = {
        "length": length_band(f.get("length_s")),
        "category": f.get("category") or None,
        "hook": HOOKS.get(f.get("hook") or ""),
        "voices": {1: "one voice", 2: "two or more voices"}.get(f.get("voices")),
        "caption_style": (CAPTIONS.get(f["caption_style"], f"“{f['caption_style']}” captions")
                          if f.get("caption_style") else None),
        "hook_title": None if f.get("hook_title") is None else ("with a hook title" if f["hook_title"] else "without a hook title"),
        "time": time_block(local_hour) if local_hour is not None else None,
        "day": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[local_day]
        if local_day is not None else None,
    }
    return {k: v for k, v in out.items() if v}


def confidence(logs: list[float], rest: list[float]) -> str:
    """low, medium or high: how many posts, and how clearly the group stands apart from the others."""
    n = len(logs)
    if n < EARLY or len(rest) < 2:
        return "low"
    sd_a = statistics.stdev(logs) if n > 1 else 0.0
    sd_b = statistics.stdev(rest) if len(rest) > 1 else 0.0
    se = math.sqrt(sd_a ** 2 / n + sd_b ** 2 / len(rest)) or 1e-9
    z = abs(statistics.fmean(logs) - statistics.fmean(rest)) / se
    if z >= 2.0 and n >= 15:
        return "high"
    return "medium" if z >= 1.0 else "low"


def findings(rows: list[tuple[dict, float, Optional[int], Optional[int]]]) -> list[dict]:
    """rows: (post, score, local hour, local weekday) for scored public posts. One finding per fact with at least two
    values, each value with its effect, posts and confidence; the values are sorted best first."""
    if len(rows) < MIN_FINDINGS:
        return []
    all_logs = [math.log(max(s, 1e-3)) for _, s, _, _ in rows]
    mean_all = statistics.fmean(all_logs)
    groups: dict[str, dict[str, list[float]]] = {k: {} for k in FACTS}
    for post, s, hour, day in rows:
        for fact, value in values_of(post, hour, day).items():
            groups[fact].setdefault(value, []).append(math.log(max(s, 1e-3)))
    out = []
    for fact, by_value in groups.items():
        if len(by_value) < 2:
            continue
        options = []
        for value, logs in by_value.items():
            rest = [x for v, ls in by_value.items() if v != value for x in ls]
            effect = math.exp(statistics.fmean(logs) - mean_all) - 1
            options.append({"value": value, "posts": len(logs), "effect": round(effect, 3),
                            "confidence": confidence(logs, rest)})
        options.sort(key=lambda o: (-o["effect"], -o["posts"]))
        out.append({"id": fact, "title": FACTS[fact], "options": options, "summary": _summary(fact, options)})
    # The clearest findings first: by confidence of their best value, then by its effect.
    rank = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda f: (rank[f["options"][0]["confidence"]], -abs(f["options"][0]["effect"])))
    return out


def effect_words(effect: float) -> str:
    pct = round(effect * 100)
    if abs(pct) < 5:
        return "about the same as your usual"
    return f"{abs(pct)}% {'above' if pct > 0 else 'below'} your usual"


def _summary(fact: str, options: list[dict]) -> str:
    best = options[0]
    posts = f"{best['posts']} post" + ("" if best["posts"] == 1 else "s")
    if best["confidence"] == "low" and best["posts"] < EARLY:
        lead = "Early signal"
    else:
        lead = {"high": "Clear", "medium": "Likely", "low": "Unclear"}[best["confidence"]]
    if abs(best["effect"]) < 0.05:
        return f"{lead}: no value stands out yet ({posts} behind the best one)."
    return f"{lead}: {best['value']} did {effect_words(best['effect'])} ({posts})."


# --- best times ----------------------------------------------------------------------------------------------------

def best_times(rows: list[tuple[str, float, int, int]]) -> dict[str, list[dict]]:
    """rows: (platform, score, local hour, local weekday) -> per platform, the cells with posts in them."""
    cells: dict[str, dict[tuple[int, int], list[float]]] = {}
    for pid, s, hour, day in rows:
        block = next(i for i, (a, b) in enumerate(BLOCKS) if a <= hour < b)
        cells.setdefault(pid, {}).setdefault((day, block), []).append(s)
    return {pid: [{"day": d, "block": b, "posts": len(v), "score": round(float(median(v)), 3)}
                  for (d, b), v in sorted(c.items())] for pid, c in cells.items()}


def block_words(block: int) -> str:
    a, b = BLOCKS[block]

    def h(x: int) -> str:
        x %= 24
        return "midnight" if x == 0 else "noon" if x == 12 else f"{x % 12} {'am' if x < 12 else 'pm'}"

    return f"{h(a)} to {h(b)}"
