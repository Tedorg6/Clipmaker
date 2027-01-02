"""What is rising in the niche, from the public metadata of recent videos (brief section 13.2 and 13.3).

- **Speed**: views per hour since upload.
- **Outlier**: a video's views against its channel's usual level (the median of a watched channel's recent uploads,
  otherwise the channel's average views per video from YouTube's channel statistics).
- **Trend**: a topic (one to three words that come back in titles) shared by at least 3 videos from at least 2
  channels in the last 7 days, typically 1.5× their channel's usual or more, with at least 2 of them 2× or more.
  Topics covering the same videos are folded into the longest phrase ("air fryer potatoes", not "fryer").
- **Formats**: length, title style and title length of the fastest videos against all of them; how often the
  watched channels post.

Pure functions: every number shown comes from the videos' own metadata; nothing is invented or estimated beyond
the medians and ratios named here."""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Optional

from backend.pipeline.post_text import _content
from backend.pipeline.smart import bare

WEEK = 7 * 86400
MIN_VIDEOS = 3
MIN_CHANNELS = 2
MIN_MEDIAN_RATIO = 1.5
STRONG = 2.0
MAX_TRENDS = 8
SHORT_MAX = 180  # YouTube Shorts can be up to 3 minutes

# Words that say little about a topic in a video title.
TITLE_NOISE = frozenset("""
shorts short video videos youtube subscribe new official viral trending fyp part episode full watch best ever easy
easiest ways way tips tip minutes minute mins min seconds second secs sec hack hacks tried tested try really actually
every everything nobody thing things day days week weeks recipe recipes make making made quick quickest simple
ultimate guide today tonight stop start dont don't never always why how what which who
""".split())

STYLES = ("question", "list", "experience", "versus", "quick")
STYLE_WORDS = {"question": "Question", "list": "Numbered list", "experience": "“I tried” / own experience",
               "versus": "This vs that", "quick": "“In N seconds”"}
_Q_START = {"how", "why", "what", "is", "are", "can", "does", "do", "should", "which", "who", "will", "would"}
_LIST = re.compile(r"\b\d+\s+(ways|things|tips|mistakes|reasons|steps|ideas|hacks|rules|foods|recipes)\b", re.I)
_EXPERIENCE = re.compile(r"\bi\s+(tried|tested|spent|made|ate|cooked|did|bought|quit|switched)\b|^my\b", re.I)
_VERSUS = re.compile(r"\bvs\.?\b|\bversus\b", re.I)
_QUICK = re.compile(r"\b(in|under)\s+\d+\s*(seconds?|secs?|minutes?|mins?|s)\b", re.I)


def style_of(title: str) -> Optional[str]:
    t = title.strip()
    first = bare(t.split()[0]) if t.split() else ""
    if _VERSUS.search(t):
        return "versus"
    if _EXPERIENCE.search(t):
        return "experience"
    if _LIST.search(t):
        return "list"
    if "?" in t or first in _Q_START:
        return "question"
    if _QUICK.search(t):
        return "quick"
    return None


def title_words(title: str) -> list[str]:
    """The title's words that carry meaning, in order (lower case; hyphenated words split)."""
    out = []
    for raw in re.split(r"[\s/|]+", title):
        for part in raw.split("-"):
            c = _content(part)
            if c and c not in TITLE_NOISE:
                out.append(c)
            elif part.strip():
                out.append("")  # a break: phrases don't run across dropped words
    return out


def terms_of(title: str, skip: set[str]) -> set[str]:
    """Topics a title is about: its meaningful words, and runs of two or three of them."""
    words = title_words(title)
    out: set[str] = set()
    for n in (1, 2, 3):
        for i in range(len(words) - n + 1):
            run = words[i:i + n]
            if all(run) and not all(w in skip for w in run) and len(set(run)) == n:
                out.add(" ".join(run))
    return out


@dataclass
class Measured:
    video: dict
    speed: float  # views an hour
    ratio: Optional[float]  # views against the channel's usual
    usual_kind: str  # "usual" (watched channel's recent median) or "average" (channel statistics)
    age_h: float


def measure(v: dict, channels: dict[str, dict], now: float) -> Measured:
    age_h = max(1.0, (now - v["published_at"]) / 3600)
    views = v.get("views") or 0.0
    ch = channels.get(v["channel_id"]) or {}
    usual, kind = ch.get("median_recent"), "usual"
    if not usual:
        usual, kind = ch.get("avg_views"), "average"
    ratio = min(views / usual, 100.0) if usual else None
    return Measured(v, views / age_h, ratio, kind, age_h)


@dataclass
class Trend:
    term: str
    items: list[Measured]
    score: float
    keywords: list[str] = field(default_factory=list)  # the user's keywords whose searches found it
    from_channels: bool = False  # found among the watched channels' uploads
    before: Optional[int] = None  # videos about it in the week before, when ClipMaker was looking then

    @property
    def channels(self) -> int:
        return len({m.video["channel_id"] for m in self.items})

    @property
    def median_ratio(self) -> float:
        return statistics.median(m.ratio for m in self.items if m.ratio is not None)

    @property
    def top_speed(self) -> float:
        return max(m.speed for m in self.items)

    @property
    def newest_h(self) -> float:
        return min(m.age_h for m in self.items)

    @property
    def style(self) -> Optional[str]:
        counts = Counter(s for m in self.items if (s := style_of(m.video["title"])))
        if not counts:
            return None
        s, n = counts.most_common(1)[0]
        return s if n >= 2 else None

    @property
    def median_seconds(self) -> Optional[float]:
        secs = [m.video["duration_s"] for m in self.items if m.video.get("duration_s")]
        return statistics.median(secs) if secs else None


def recent(videos: list[dict], now: float) -> list[dict]:
    return [v for v in videos if 0 <= now - v["published_at"] <= WEEK and v.get("views") is not None]


def find(videos: list[dict], channels: dict[str, dict], keywords: list[str], now: float,
         history: Optional[list[dict]] = None, looked_a_week_ago: bool = False) -> list[Trend]:
    """The topics rising this week, best first (at most MAX_TRENDS). `history` is every stored video (for the
    week before); `looked_a_week_ago` says ClipMaker was already refreshing then, so a count for it is fair."""
    skip = {w for k in keywords for w in title_words(k) if w}
    by_term: dict[str, list[Measured]] = defaultdict(list)
    for v in recent(videos, now):
        m = measure(v, channels, now)
        if m.ratio is None:
            continue
        for t in terms_of(v["title"], skip):
            by_term[t].append(m)
    found: list[Trend] = []
    for term, items in by_term.items():
        ratios = [m.ratio for m in items if m.ratio is not None]
        if (len(items) < MIN_VIDEOS or len({m.video["channel_id"] for m in items}) < MIN_CHANNELS
                or statistics.median(ratios) < MIN_MEDIAN_RATIO or sum(r >= STRONG for r in ratios) < 2):
            continue
        score = sum(math.log2(1 + min(r, 20)) for r in ratios) * (1 + 0.1 * len({m.video["channel_id"] for m in items}))
        found.append(Trend(term, sorted(items, key=lambda m: -(m.ratio or 0)), score))
    found.sort(key=lambda t: (-round(t.score, 6), -len(t.term.split()), t.term))
    chosen: list[Trend] = []
    for t in found:
        ids = {m.video["video_id"] for m in t.items}
        if any(len(ids & (o := {m.video["video_id"] for m in c.items})) / len(ids | o) >= 0.6 for c in chosen):
            continue
        chosen.append(t)
        if len(chosen) == MAX_TRENDS:
            break
    for t in chosen:
        found_by = [str(k) for m in t.items for k in m.video.get("found_by") or []]
        t.keywords = [k for k in dict.fromkeys(found_by) if k != "channel"]
        t.from_channels = "channel" in found_by
        if history is not None and looked_a_week_ago:
            t.before = sum(1 for v in history if WEEK < now - v["published_at"] <= 2 * WEEK
                           and t.term in terms_of(v["title"], skip))
    return chosen


# --- formats --------------------------------------------------------------------------------------------------------

@dataclass
class Format:
    title: str
    words: str


def formats(videos: list[dict], channels: dict[str, dict], watched: list[str], now: float) -> list[Format]:
    """Patterns in the week's fastest videos, against all of them (metadata only)."""
    week = recent(videos, now)
    out: list[Format] = []
    if len(week) >= 8:
        ranked = sorted(week, key=lambda v: -measure(v, channels, now).speed)
        top = ranked[: max(5, len(ranked) // 4)]
        secs = [v["duration_s"] for v in top if v.get("duration_s")]
        if secs:
            shorts = sum(1 for s in secs if s <= SHORT_MAX)
            out.append(Format("Length", f"The fastest {len(top)} videos this week are usually about "
                                        f"{_seconds(statistics.median(secs))} long; {shorts} of {len(secs)} are "
                                        f"Shorts (3 minutes or less)."))
        for s in STYLES:
            k_top = sum(1 for v in top if style_of(v["title"]) == s)
            k_all = sum(1 for v in week if style_of(v["title"]) == s)
            share_top, share_all = k_top / len(top), k_all / len(week)
            if k_top >= 2 and share_top >= 0.25 and share_top >= 1.2 * share_all:
                out.append(Format(f"{STYLE_WORDS[s]} titles", f"{k_top} of the {len(top)} fastest videos "
                                  f"({round(share_top * 100)}%), against {round(share_all * 100)}% of all "
                                  f"{len(week)} videos found this week."))
        words = [len([w for w in re.split(r"\s+", v["title"]) if w]) for v in top]
        out.append(Format("Title length", f"The fastest videos' titles are about {round(statistics.median(words))} "
                                          f"words long."))
    per_week = [channels[c]["uploads_per_week"] for c in watched
                if c in channels and channels[c].get("uploads_per_week") is not None]
    if per_week:
        n = statistics.median(per_week)
        many = len(per_week) != 1
        out.append(Format("How often they post", f"The {len(per_week)} channel{'s' if many else ''} you watch "
                                                  f"post{'' if many else 's'} about {_times(n)} a week."))
    return out


def _seconds(s: float) -> str:
    if s < 90:
        return f"{int(round(s / 5) * 5) or 5} s"
    return f"{round(s / 60)} minutes"


def _times(n: float) -> str:
    n = round(n * 2) / 2
    if n == 1:
        return "once"
    if n == 2:
        return "twice"
    return f"{n:g} times"


# --- words -----------------------------------------------------------------------------------------------------------

def compact(n: float) -> str:
    """12,300 → "12K"; 1,250,000 → "1.3M"."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 10_000:
        return f"{round(n / 1000)}K"
    if n >= 1000:
        return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(int(round(n)))


def ago(hours: float) -> str:
    if hours < 1.5:
        return "an hour ago"
    if hours < 36:
        return f"{round(hours)} hours ago"
    return f"{round(hours / 24)} days ago"


def label(term: str) -> str:
    return term[:1].upper() + term[1:]


def why_words(t: Trend) -> str:
    usual = "usual" if all(m.usual_kind == "usual" for m in t.items) else "average"
    out = (f"{len(t.items)} videos from {t.channels} channels in the last 7 days, typically "
           f"{t.median_ratio:.1f}× their channel's {usual} views. The fastest is getting about "
           f"{compact(t.top_speed)} views an hour.")
    if t.before is not None:
        out += f" The week before: {t.before} video{'s' if t.before != 1 else ''} about it."
    return out


def fresh_words(t: Trend) -> str:
    return f"Newest video {ago(t.newest_h)}."


def fit(t: Trend, mentions: Callable[[str], int]) -> tuple[str, str]:
    """How well the topic fits the user's niche: ("strong" | "good" | "loose", words)."""
    n = mentions(t.term)
    if n:
        return "strong", f"You talk about it in {n} of your videos."
    if t.keywords:
        quoted = ", ".join(f"“{k}”" for k in t.keywords[:3])
        return "good", f"Comes up in searches for your keyword{'s' if len(t.keywords) > 1 else ''} {quoted}."
    return "loose", "From the channels you watch."


ANGLES = {
    "question": "Answer the question people are asking about {t}, straight away, from your own experience.",
    "list": "A quick list: three things about {t} you've learned.",
    "experience": "Your own experience with {t}: what happened, then what you learned.",
    "versus": "Compare two ways of doing {t} and say which you'd pick.",
    "quick": "{T} done fast: the whole thing in under a minute.",
    None: "Your take on {t}, with one concrete example.",
}


def angle(t: Trend) -> str:
    return ANGLES[t.style].format(t=t.term, T=label(t.term))


def length_seconds(t: Trend) -> Optional[int]:
    s = t.median_seconds
    if s is None or s > SHORT_MAX:
        return None
    return max(15, min(90, int(round(s / 5) * 5)))
