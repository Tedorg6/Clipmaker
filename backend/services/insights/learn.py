"""What ClipMaker learns from how the user's posts did (brief section 12), small, local and explainable.

- **Outcome** of a post: the log of its fair score (views against the user's usual at the same age, section 11),
  blended 80/20 with a watch measure where the platform gives one (YouTube's average percentage viewed, Instagram's
  estimated skip rate turned around, or the average watch time as a share of the clip's length), each against the
  median of that measure on the same platform. Centred on the average post, clamped to ±3 so one viral post
  can't decide anything.
- **Bayesian**: each option of a rule (a 4-hour block on one platform, a length band, an opening, a kind of clip, a
  topic) starts from a neutral prior, "about your usual" (normal, mean 0, sd PRIOR_SD on the log scale), and is
  updated with its posts' outcomes (normal noise, its spread measured from all posts). The estimate shown is the
  posterior mean, so a few lucky posts are pulled back toward the usual; it is always labelled as an estimate.
- **Choosing** (Thompson sampling with a Try new things share): most of the time the option with the best estimate;
  with the share the user set (default 20%), one of the others, drawn by sampling each from its posterior, so
  promising or little-tried options are tried most. Choices are seeded by what they're for (a platform and a day),
  so a suggestion doesn't jump around each time the page loads.
- A rule suggests nothing until MIN_RULE posts stand behind it; an option with fewer than 8 posts is only an early
  signal (12.2). Every rule can be turned off (`learn_off` setting). Nothing leaves the computer.
- Once a week a snapshot of the model is saved (`learn_snapshots`), and "What changed this week" compares the model
  now with the last one from an earlier week, in plain words.
"""

from __future__ import annotations

import logging
import math
import random
import statistics
import threading
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Optional

from backend import db
from backend.services import platforms
from backend.services.insights import maths

log = logging.getLogger(__name__)

PRIOR_SD = 0.5  # neutral prior on an option's mean log outcome: most likely within ×0.6 to ×1.65 of your usual
NOISE_DEFAULT = 0.6  # spread of one post's log outcome until there are enough posts to measure it
NOISE_FLOOR = 0.2
MIN_RULE = 5  # scored posts behind a rule before it suggests anything
EARLY = maths.EARLY  # posts per option before it is more than an early signal
EXPLORE_DEFAULT = 0.2
EXPLORE_MAX = 0.5
DRAWS = 4000  # posterior draws for "chance it's the best"
WATCH_SHARE = 0.2
PLATFORMS = ("youtube", "instagram", "facebook", "tiktok")
LENGTHS = ("under 20 s", "20 to 40 s", "40 to 60 s", "over 60 s")
HOOKS = ("teaser", "question", "statement")


# --- the rules -----------------------------------------------------------------------------------------------------

def rule_ids() -> list[str]:
    return [*(f"time:{p}" for p in PLATFORMS), "length", "hook", "category", "topic"]


def title_of(rule: str) -> str:
    if rule.startswith("time:"):
        return f"Best times on {platforms.name(rule[5:])}"
    return {"length": "Clip length", "hook": "How it opens", "category": "Kind of clip", "topic": "Topics"}[rule]


def used_for(rule: str) -> str:
    """Where ClipMaker uses the rule, in words (shown beside it, so turning it off is an informed choice)."""
    if rule.startswith("time:"):
        return "Plan suggests these times."
    return {
        "length": "Plan's suggested next clip and the order new clips are ranked in.",
        "hook": "Plan's suggested next clip.",
        "category": "The order new clips are ranked in.",
        "topic": "The order new clips are ranked in.",
    }[rule]


def label_of(rule: str, value: str) -> str:
    if rule.startswith("time:"):
        return maths.block_words(int(value))
    if rule == "hook":
        return maths.HOOKS.get(value, value)
    if rule == "topic":
        return f"“{value}”"
    return value


def values_of(rule: str, post: dict, local_hour: Optional[int]) -> list[str]:
    """The option(s) a post counts for under a rule (a post can have several topics)."""
    f = maths.facts_of(post)
    if rule.startswith("time:"):
        return [str(local_hour // 4)] if post["platform"] == rule[5:] and local_hour is not None else []
    if rule == "length":
        band = maths.length_band(f.get("length_s"))
        return [band] if band else []
    if rule == "hook":
        return [f["hook"]] if f.get("hook") in HOOKS else []
    if rule == "category":
        return [f["category"]] if f.get("category") else []
    if rule == "topic":
        return [t for t in (f.get("topics") or []) if isinstance(t, str) and t][:3]
    return []


def switched_off() -> set[str]:
    return {str(x) for x in (db.get_setting("learn_off") or [])}


def explore_share() -> float:
    try:
        return max(0.0, min(EXPLORE_MAX, float(db.get_setting("learn_explore"))))
    except (TypeError, ValueError):
        return EXPLORE_DEFAULT


def set_rule(rule: str, on: bool) -> None:
    if rule not in rule_ids():
        raise ValueError(rule)
    off = switched_off()
    off = off - {rule} if on else off | {rule}
    db.set_setting("learn_off", sorted(off))
    forget()


def set_explore(share: float) -> None:
    db.set_setting("learn_explore", round(max(0.0, min(EXPLORE_MAX, float(share))), 2))
    forget()


# --- the model -----------------------------------------------------------------------------------------------------

@dataclass
class Option:
    value: str
    label: str
    n: int
    mean: float  # posterior mean of the log outcome against the average post
    sd: float
    p_best: float = 0.0

    @property
    def effect(self) -> float:
        return math.exp(self.mean) - 1

    def as_dict(self) -> dict:
        return {"n": self.n, "mean": round(self.mean, 4), "sd": round(self.sd, 4), "p_best": round(self.p_best, 3)}


@dataclass
class Rule:
    id: str
    posts: int  # posts behind the rule
    options: list[Option]  # best estimate first (only options with posts)
    noise: float
    on: bool = True

    @property
    def enough(self) -> bool:
        return self.posts >= MIN_RULE and len(self.options) >= 2

    @property
    def best(self) -> Optional[Option]:
        return self.options[0] if self.options else None

    def option(self, value: str) -> Option:
        """An option's posterior, or the prior for one with no posts yet."""
        for o in self.options:
            if o.value == value:
                return o
        return Option(value, label_of(self.id, value), 0, 0.0, PRIOR_SD)

    def sure(self) -> str:
        """How sure the rule is of its best option, in words: early signal, clear, likely or unclear."""
        b = self.best
        if b is None or b.n < EARLY:
            return "Early signal"
        return "Clear" if b.p_best >= 0.9 else "Likely" if b.p_best >= 0.7 else "Unclear"


@dataclass
class Model:
    rules: dict[str, Rule]
    scored: int  # posts with an outcome
    recent: list[float] = field(default_factory=list)  # fair scores of posts from the last 7 days

    def rule(self, rid: str) -> Optional[Rule]:
        return self.rules.get(rid)

    def as_json(self) -> dict:
        return {rid: {"posts": r.posts, "best": r.best.value if r.best and r.enough else None,
                      "options": {o.value: o.as_dict() for o in r.options}} for rid, r in self.rules.items()}


def posterior(ys: list[float], noise: float) -> tuple[float, float]:
    """Normal prior N(0, PRIOR_SD²), normal noise with known spread: the posterior mean and sd."""
    prec = 1 / PRIOR_SD ** 2 + len(ys) / noise ** 2
    return (sum(ys) / noise ** 2) / prec, math.sqrt(1 / prec)


def chance_best(options: list[Option], seed: int = 12) -> None:
    """Each option's chance of being the best, from posterior draws (a fixed seed, so it doesn't wobble)."""
    if not options:
        return
    rng = random.Random(seed)
    wins = [0] * len(options)
    for _ in range(DRAWS):
        draws = [rng.gauss(o.mean, o.sd) for o in options]
        wins[draws.index(max(draws))] += 1
    for o, w in zip(options, wins):
        o.p_best = w / DRAWS


def outcomes(posts: list[dict], snaps: dict[int, list[dict]], scores: dict[int, maths.Scored]) -> dict[int, float]:
    """post id -> outcome (see the module's notes), for scored posts."""
    watch: dict[int, float] = {}
    for p in posts:
        if p["id"] not in scores or not snaps.get(p["id"]):
            continue
        m = snaps[p["id"]][-1]["metrics"]
        length = maths.facts_of(p).get("length_s")
        if isinstance(m.get("avg_view_pct"), (int, float)):
            watch[p["id"]] = float(m["avg_view_pct"]) / 100
        elif isinstance(m.get("skip_rate"), (int, float)):
            watch[p["id"]] = 1 - float(m["skip_rate"]) / 100
        elif isinstance(m.get("avg_watch_s"), (int, float)) and length:
            watch[p["id"]] = min(1.5, float(m["avg_watch_s"]) / float(length))
    usual_watch: dict[str, float] = {}
    for pid in {p["platform"] for p in posts}:
        vals = [watch[p["id"]] for p in posts if p["platform"] == pid and p["id"] in watch]
        if len(vals) >= maths.MIN_BASELINE:
            usual_watch[pid] = statistics.median(vals)
    out: dict[int, float] = {}
    for p in posts:
        s = scores.get(p["id"])
        if s is None:
            continue
        y = math.log(max(s.score, 1e-3))
        w, u = watch.get(p["id"]), usual_watch.get(p["platform"])
        if w is not None and u and w > 0:
            y = (1 - WATCH_SHARE) * y + WATCH_SHARE * max(-1.5, min(1.5, math.log(w / u)))
        out[p["id"]] = max(-3.0, min(3.0, y))
    if out:
        mid = statistics.fmean(out.values())
        out = {k: v - mid for k, v in out.items()}
    return out


def build(posts: list[dict], snaps: dict[int, list[dict]], scores: dict[int, maths.Scored], hours: dict[int, int],
          off: set[str], now: float) -> Model:
    ys = outcomes(posts, snaps, scores)
    spread = statistics.pstdev(ys.values()) if len(ys) >= 5 else NOISE_DEFAULT
    noise = max(NOISE_FLOOR, spread)
    rules: dict[str, Rule] = {}
    by_id = {p["id"]: p for p in posts}
    for rid in rule_ids():
        groups: dict[str, list[float]] = {}
        behind: set[int] = set()
        for pid_, y in ys.items():
            for v in values_of(rid, by_id[pid_], hours.get(pid_)):
                groups.setdefault(v, []).append(y)
                behind.add(pid_)
        opts = []
        for v, vals in groups.items():
            mean, sd = posterior(vals, noise)
            opts.append(Option(v, label_of(rid, v), len(vals), mean, sd))
        opts.sort(key=lambda o: (-o.mean, -o.n))
        chance_best(opts)
        rules[rid] = Rule(rid, len(behind), opts, noise, on=rid not in off)
    recent = [scores[p["id"]].score for p in posts if p["id"] in scores and now - p["posted_at"] <= 7 * 86400]
    return Model(rules, len(ys), recent)


_lock = threading.Lock()
_cache: dict[str, Any] = {}


def forget() -> None:
    with _lock:
        _cache.clear()


def model() -> Model:
    """The model from every scored post, kept until the numbers, the switches or the time zone change."""
    from backend.services.insights.data import Data

    with db.db() as conn:
        key = tuple(conn.execute("SELECT COALESCE(MAX(id), 0), COUNT(*) FROM post_stats").fetchone()) + tuple(
            conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), 0) FROM posts").fetchone())
    from backend.services.plan import rules as plan_rules

    key = (*key, tuple(sorted(switched_off())), plan_rules.zone_name()[0])  # times are local: a new zone, a new model
    with _lock:
        if _cache.get("key") == key and "model" in _cache:
            return _cache["model"]
    d = Data()
    m = build(d.posts, d.snaps, d.scores, {p["id"]: d.local(p)[0] for p in d.posts}, switched_off(), d.now)
    with _lock:
        _cache.update(key=key, model=m)
    return m


# --- choosing ------------------------------------------------------------------------------------------------------

@dataclass
class Choice:
    value: str
    kind: str  # "best" or "trying"
    why: str


def effect_words(o: Option) -> str:
    pct = round(o.effect * 100)
    if abs(pct) < 5:
        return "about your usual"
    return f"about {abs(pct)}% {'above' if pct > 0 else 'below'} your usual"


def posts_words(n: int) -> str:
    return f"{n} post" + ("" if n == 1 else "s")


def best_words(r: Rule, o: Option) -> str:
    """'4 pm to 8 pm has done best: about 30% above your usual (an estimate from 11 posts; likely).'"""
    return (f"{o.label[:1].upper() + o.label[1:]} has done best: {effect_words(o)} (an estimate from "
            f"{posts_words(o.n)}; {r.sure().lower()}).")


def choose(rid: str, allowed: list[str], seed: str, m: Optional[Model] = None,
           explore: Optional[float] = None) -> Optional[Choice]:
    """Pick one of `allowed` for a rule: the best estimate most of the time, another one (by Thompson sampling)
    with the Try new things share. None when the rule is off or hasn't enough posts (the caller keeps its default)."""
    m = m or model()
    r = m.rule(rid)
    if r is None or not r.on or not r.enough or not allowed:
        return None
    share = explore_share() if explore is None else explore
    rng = random.Random(f"{rid}|{seed}")
    best = max(allowed, key=lambda v: (r.option(v).mean, r.option(v).n))
    others = [v for v in allowed if v != best]
    if not others or rng.random() >= share:
        o = r.option(best)
        if o.n == 0:  # nothing allowed has posts yet: say so rather than claim a best
            return Choice(best, "trying", f"Trying {o.label}: none of your posts have it yet.")
        if r.best is not None and r.best.value != best:  # the best overall isn't on offer here
            return Choice(best, "best", f"{o.label[:1].upper() + o.label[1:]} is the best of what's on offer here: "
                                        f"{effect_words(o)} (an estimate from {posts_words(o.n)}). The best so far, "
                                        f"{r.best.label}, isn't.")
        return Choice(best, "best", best_words(r, o))
    draws = {v: rng.gauss(r.option(v).mean, r.option(v).sd) for v in others}
    pick = max(draws, key=lambda v: draws[v])
    o = r.option(pick)
    tried = f"{posts_words(o.n)} so far" if o.n else "no posts yet"
    return Choice(pick, "trying", f"Trying something new: {o.label} ({tried}). About {round(share * 100)}% of "
                                  "suggestions try something other than the best, so ClipMaker keeps learning.")


def predicted(m: Model, rid: str, value: Optional[str], min_posts: int = 3) -> Optional[Option]:
    """An option's estimate for ranking, when its rule is on and enough stands behind it."""
    r = m.rule(rid)
    if value is None or r is None or not r.on or not r.enough:
        return None
    o = r.option(value)
    return o if o.n >= min_posts else None


# --- the weekly snapshot and what changed --------------------------------------------------------------------------

def week_of(now: float) -> str:
    from backend.services.plan import rules as plan_rules
    from backend.services.plan import slots

    day = slots.local(now, plan_rules.tz()).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def snapshot_if_due(now: float) -> bool:
    """Save this week's snapshot once (from the worker's insights tick). True when one was saved."""
    week = week_of(now)
    with db.db() as conn:
        if conn.execute("SELECT 1 FROM learn_snapshots WHERE week=?", (week,)).fetchone():
            return False
    m = model()
    if m.scored == 0:
        return False
    with db.db() as conn:
        conn.execute("INSERT OR IGNORE INTO learn_snapshots(week, taken_at, model) VALUES(?,?,?)",
                     (week, now, db.dumps(snapshot_json(m))))
    return True


def snapshot_json(m: Model) -> dict:
    from backend.services.plan import rules as plan_rules

    return {"scored": m.scored, "zone": plan_rules.zone_name()[0], "rules": m.as_json()}


def last_snapshot(before_week: str) -> Optional[dict]:
    with db.db() as conn:
        row = conn.execute("SELECT * FROM learn_snapshots WHERE week < ? ORDER BY week DESC LIMIT 1",
                           (before_week,)).fetchone()
    if row is None:
        return None
    return {"week": row["week"], "taken_at": row["taken_at"], **(db.loads(row["model"], {}) or {})}


def changes(now: float, m: Optional[Model] = None) -> tuple[list[str], Optional[str]]:
    """What changed since the last snapshot from an earlier week, in plain words, and that snapshot's week."""
    m = m or model()
    prev = last_snapshot(week_of(now))
    out: list[str] = []
    if m.recent and len(m.recent) >= 2:
        g = math.exp(statistics.fmean(math.log(max(s, 1e-3)) for s in m.recent))
        n = posts_words(len(m.recent))
        if g < 0.8:
            out.append(f"This week's {n} did about {round((1 - g) * 100)}% below your usual. Numbers like these are "
                       "noisy from week to week: keep to your best times, and try a shorter clip or a stronger opening "
                       "next.")
        elif g > 1.25:
            out.append(f"This week's {n} did about {round((g - 1) * 100)}% above your usual.")
    if prev is None:
        out.append("ClipMaker saves what it has learned once a week; from next week it says here what changed.")
        return out, None
    from backend.services.plan import rules as plan_rules

    before = prev.get("rules") or {}
    same_zone = prev.get("zone") in (None, plan_rules.zone_name()[0])
    moved = False
    for rid, r in m.rules.items():
        if not r.enough or r.best is None or (rid.startswith("time:") and not same_zone):
            continue  # times saved in another time zone can't be compared
        title = title_of(rid)
        was = before.get(rid) or {}
        if not was.get("best"):
            out.append(f"{title}: enough posts now to suggest {r.best.label}.")
            moved = True
        elif was["best"] != r.best.value:
            out.append(f"{title}: {r.best.label} took over from {label_of(rid, was['best'])}.")
            moved = True
        for o in r.options:
            old = (was.get("options") or {}).get(o.value) or {}
            if o.n >= EARLY > int(old.get("n") or 0):
                out.append(f"{title}: {o.label} has {o.n} posts behind it now, so it's more than an early signal.")
                moved = True
    if not moved:
        out.append("Nothing else changed much since last week." if out else "Nothing changed much since last week.")
    return out, prev["week"]


# --- where it's used: Plan's times ---------------------------------------------------------------------------------

def _block_hours(r) -> dict[int, int]:
    """Each 4-hour block with an hour outside the quiet hours -> the hour to suggest (its middle when allowed)."""
    from datetime import datetime

    from backend.services.plan import slots

    out: dict[int, int] = {}
    for b in range(6):
        for h in (4 * b + 2, 4 * b + 1, 4 * b + 3, 4 * b):
            if not slots.is_quiet(r, datetime(2000, 1, 3, h, 0)):
                out[b] = h
                break
    return out


def plan_times(pid: str, day, r, m: Optional[Model] = None) -> Optional[list[tuple[str, str, str]]]:
    """The times Plan suggests on a day for a platform, from what was learned: [(HH:MM, why, best|trying)], one
    per post the rules allow that day (at most two), each in a different block. None: keep the common times."""
    m = m or model()
    hours = _block_hours(r)
    pool = [str(b) for b in hours]
    out: list[tuple[str, str, str]] = []
    for i in range(max(1, min(2, r.posts_per_day))):
        c = choose(f"time:{pid}", pool, f"{day.isoformat()}#{i}", m)
        if c is None:
            break
        out.append((f"{hours[int(c.value)]:02d}:00", c.why, c.kind))
        pool.remove(c.value)
    return sorted(out) or None


def best_times(pid: str, r, m: Optional[Model] = None) -> Optional[tuple[tuple[str, ...], str]]:
    """The platform's best learned times (no trying), for placing a post automatically, with the reason. None
    when the rule is off or hasn't enough posts."""
    m = m or model()
    rule = m.rule(f"time:{pid}")
    if rule is None or not rule.on or not rule.enough:
        return None
    hours = _block_hours(r)
    tried = [o for o in rule.options if int(o.value) in hours]
    if not tried:
        return None
    times = tuple(f"{hours[int(o.value)]:02d}:00" for o in tried[:2])
    return times, "Learned from your posts. " + best_words(rule, tried[0])


# --- where it's used: the suggested next clip ----------------------------------------------------------------------

@dataclass
class NextClip:
    clip_id: int
    kind: str  # "best" or "trying"
    why: str


def next_clip(clips: list[dict], pid: str, seed: str, m: Optional[Model] = None, hook_of=None) -> Optional[NextClip]:
    """Which ready clip to post next on a platform: a length band chosen from what was learned (Thompson with the
    Try new things share), then, when the openings have enough posts, an opening among that band's clips, then the
    best-scored clip left. `clips`: dicts with id, duration, score. `hook_of(clip_id)` gives a clip's opening
    (teaser, question or statement) or None. None when nothing learned applies."""
    m = m or model()
    if not clips:
        return None
    bands = {c["id"]: maths.length_band(c["duration"]) for c in clips}
    pool = list(clips)
    why: list[str] = []
    kinds: list[str] = []
    c_len = choose("length", sorted({b for b in bands.values() if b}, key=LENGTHS.index), f"next|{pid}|{seed}", m)
    if c_len is not None:
        pool = [c for c in pool if bands[c["id"]] == c_len.value]
        why.append(f"Length: {c_len.why}")
        kinds.append(c_len.kind)
    hook_rule = m.rule("hook")
    if hook_of is not None and hook_rule is not None and hook_rule.on and hook_rule.enough:
        top = sorted(pool, key=lambda c: -c["score"])[:12]
        hooks = {c["id"]: hook_of(c["id"]) for c in top}
        present = sorted({h for h in hooks.values() if h in HOOKS}, key=HOOKS.index)
        c_hook = choose("hook", present, f"next|{pid}|{seed}|hook", m) if len(present) >= 1 else None
        if c_hook is not None:
            pool = [c for c in top if hooks[c["id"]] == c_hook.value]
            why.append(f"Opening: {c_hook.why}")
            kinds.append(c_hook.kind)
    if not why or not pool:
        return None
    pick = max(pool, key=lambda c: (c["score"], -c["id"]))
    return NextClip(pick["id"], "trying" if "trying" in kinds else "best", " ".join(why))


# --- where it's used: ranking new clips ----------------------------------------------------------------------------

POINTS_PER_LOG = 25.0  # ranking points for a log outcome of 1 (about 2.7× your usual)
MAX_POINTS = 8.0  # how far how posted clips did can move a new clip's ranking, either way


def blend(candidates: list, transcript=None, m: Optional[Model] = None) -> list:
    """Move each new clip's ranking by how posted clips like it did: its length band, its kind and its topic,
    each when its rule is on and at least 3 posts stand behind that option (brief 12.1, "picks ... combined with
    how posted clips perform"). One more part of its "Why this clip", so the parts still add up."""
    from backend.models import WhyPart
    from backend.pipeline import post_text

    if not candidates:
        return candidates
    m = m or model()
    if m.scored == 0:
        return candidates
    out = []
    for c in candidates:
        found: list[tuple[str, Option]] = []
        o = predicted(m, "length", maths.length_band(c.end - c.start))
        if o:
            found.append((f"clips {o.label}", o))
        o = predicted(m, "category", c.category or None)
        if o:
            found.append((f"{o.label} clips", o))
        if transcript is not None:
            words = [w.text for w in transcript.words if c.start - 0.05 <= w.start < c.end]
            tops = [t for t in (predicted(m, "topic", t) for t in post_text.topics(words)) if t]
            if tops:
                best = max(tops, key=lambda t: abs(t.mean))
                found.append((f"clips about {best.label}", best))
        total = sum(o.mean for _, o in found)
        delta = round(max(-MAX_POINTS, min(MAX_POINTS, POINTS_PER_LOG * total)), 1)
        new = max(0.0, min(100.0, round(c.score + delta, 1)))
        delta = round(new - c.score, 1)
        if abs(delta) < 0.5:
            out.append(c)
            continue
        said = "; ".join(f"{what} did {effect_words(o)}" for what, o in found)
        part = WhyPart(key="performed", label="Did well when posted" if delta > 0 else "Hasn't done well when posted",
                       detail=f"Your {said[0].lower() + said[1:]} (estimates from your posts' numbers).",
                       points=delta, kind="good" if delta > 0 else "weak")
        why = c.why
        if why is not None:
            why = why.model_copy(update={"total": new, "parts": [*why.parts, part]})
        out.append(c.model_copy(update={"score": new, "scores": {**c.scores, "performed": delta}, "why": why}))
    return out
