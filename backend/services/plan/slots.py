"""Time maths for the plan: local times in the user's time zone, the rules, and the next free slot.

Every planned time is stored as UTC seconds with the IANA time zone it was planned in (brief section 9). Local
times are turned into UTC with `zoneinfo`, so daylight saving is handled by the time zone database:

- a local time that doesn't exist (the hour skipped when the clocks go forward) becomes the first time that does,
  and the caller is told;
- a local time that happens twice (the hour repeated when the clocks go back) means the first of the two.

Nothing here reads the clock or the database: callers pass `now` and the other posts, so the tests can try any
date, time zone and rule.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta
from typing import Iterable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SHORT_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HORIZON_DAYS = 60  # how far ahead a free slot is looked for


@dataclass(frozen=True)
class Rules:
    platform: str
    posts_per_day: int = 1
    gap_minutes: int = 180
    quiet_start: Optional[str] = "23:00"  # both None: no quiet hours
    quiet_end: Optional[str] = "08:00"
    days_off: tuple[int, ...] = ()  # 0 = Monday
    times: tuple[str, ...] = field(default=())  # suggested times of day, "HH:MM", best first


def zone(name: str) -> ZoneInfo:
    try:
        if not name or "\x00" in name or ".." in name:
            raise ValueError(name)
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(f"Unknown time zone: {name[:60]}") from None


def hhmm(text: str) -> tuple[int, int]:
    """"18:30" -> (18, 30). Raises ValueError for anything else."""
    parts = text.split(":") if isinstance(text, str) else []
    if len(parts) != 2 or not all(p.isdigit() and len(p) == 2 for p in parts):
        raise ValueError(f"not a time: {text!r}")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"not a time: {text!r}")
    return h, m


def to_utc(day: date, at: str, tz: ZoneInfo) -> tuple[float, Optional[str]]:
    """A local date and time in `tz` as UTC seconds. The second value says what happened when that time doesn't
    exist that day (the clocks go forward): it becomes the same moment one jump later, like 2:30 -> 3:30."""
    h, m = hhmm(at)
    naive = datetime.combine(day, dtime(h, m))
    ts = naive.replace(tzinfo=tz, fold=0).timestamp()
    back = datetime.fromtimestamp(ts, tz).replace(tzinfo=None)
    if back != naive:
        return ts, f"{at} doesn't exist on {day_words(day)} because the clocks go forward, so it's {back:%H:%M}."
    return ts, None


def local(ts: float, tz: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(ts, tz)


def local_day(ts: float, tz: ZoneInfo) -> date:
    return local(ts, tz).date()


def minutes_of(at: str) -> int:
    h, m = hhmm(at)
    return h * 60 + m


def is_quiet(rules: Rules, when: datetime) -> bool:
    """Whether a local time falls in the quiet hours (which may run past midnight, like 23:00 to 08:00)."""
    if not rules.quiet_start or not rules.quiet_end or rules.quiet_start == rules.quiet_end:
        return False
    t = when.hour * 60 + when.minute
    start, end = minutes_of(rules.quiet_start), minutes_of(rules.quiet_end)
    return (start <= t or t < end) if start > end else (start <= t < end)


def clock_words(when: datetime, h12: bool = True) -> str:
    if not h12:
        return f"{when:%H:%M}"
    h = when.hour % 12 or 12
    return f"{h}:{when.minute:02d} {'am' if when.hour < 12 else 'pm'}"


def day_words(day: date) -> str:
    return f"{SHORT_DAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"


def when_words(ts: float, tz: ZoneInfo, h12: bool = True) -> str:
    """"Tue 5 Jan, 6:00 pm" in the plan's time zone."""
    d = local(ts, tz)
    return f"{day_words(d.date())}, {clock_words(d, h12)}"


def quiet_words(rules: Rules, h12: bool = True) -> str:
    def w(at: str) -> str:
        h, m = hhmm(at)
        return clock_words(datetime(2000, 1, 1, h, m), h12)

    return f"{w(rules.quiet_start or '00:00')} to {w(rules.quiet_end or '00:00')}"


def problem(rules: Rules, ts: float, tz: ZoneInfo, others: Iterable[float], name: str, h12: bool = True) -> Optional[str]:
    """What breaks the rules if a post goes at `ts`, in plain words, or None. `others` are the platform's other
    posts (planned, on their way or out there), as UTC seconds."""
    when = local(ts, tz)
    if when.weekday() in rules.days_off:
        return f"{DAY_NAMES[when.weekday()]}s are a day off for {name}. Change the rules or pick another day."
    if is_quiet(rules, when):
        return (f"That's inside the quiet hours for {name} ({quiet_words(rules, h12)}). Change the rules or pick "
                "another time.")
    others = list(others)
    day = when.date()
    same_day = [o for o in others if local_day(o, tz) == day]
    if len(same_day) >= rules.posts_per_day:
        n = rules.posts_per_day
        return (f"{name} already has {len(same_day)} post{'' if len(same_day) == 1 else 's'} on {day_words(day)}, "
                f"and the rules allow {n} a day. Change the rules or pick another day.")
    gap = rules.gap_minutes * 60
    for o in sorted(others, key=lambda o: abs(o - ts)):
        if abs(o - ts) < gap:
            hours = rules.gap_minutes / 60
            span = f"{hours:g} hour{'' if hours == 1 else 's'}" if rules.gap_minutes % 60 == 0 else f"{rules.gap_minutes} minutes"
            return (f"That's less than {span} from another {name} post ({when_words(o, tz, h12)}). The rules keep "
                    f"{span} between posts.")
        break
    return None


def candidates(rules: Rules, day: date) -> list[str]:
    """The times of day to try, in order: the suggested times (earliest first), then every hour on the hour."""
    suggested = sorted(set(rules.times), key=minutes_of)
    hourly = [f"{h:02d}:00" for h in range(24) if f"{h:02d}:00" not in suggested]
    return suggested + hourly


def next_free(rules: Rules, tz: ZoneInfo, after: float, others: Iterable[float], name: str = "", *,
              on_day: Optional[date] = None, lead: float = 60.0) -> Optional[float]:
    """The first time after `after` (by at least `lead` seconds) that keeps every rule: on the first day that has
    room, a suggested time if one is free, otherwise the first free hour. With `on_day`, only that day is tried."""
    others = list(others)
    start = on_day or local_day(after, tz)
    days = 1 if on_day else HORIZON_DAYS
    for i in range(days):
        day = start + timedelta(days=i)
        if day.weekday() in rules.days_off:
            continue
        for at in candidates(rules, day):
            ts, moved = to_utc(day, at, tz)
            if moved or ts < after + lead:
                continue
            if problem(rules, ts, tz, others, name) is None:
                return ts
    return None


def week_days(first: date) -> list[date]:
    return [first + timedelta(days=i) for i in range(7)]
