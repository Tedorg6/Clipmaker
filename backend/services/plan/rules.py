"""Each platform's plan rules (brief section 9), the time zone, and the suggested times.

Rules: posts a day (default 1, always below the platform's own limit from platforms.json), the smallest gap between
posts (default 3 hours), quiet hours (default 11 pm to 8 am) and days off. Kept in the `plan_rules` table.

The time zone is the one the user's computer uses: the page sends it (the browser knows the IANA name on every
system) and it is kept in the `time_zone` setting. Until then ClipMaker asks the system, and falls back to UTC.
"""

from __future__ import annotations

import logging
import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from backend import db
from backend.services import platforms
from backend.services.plan import slots

log = logging.getLogger(__name__)

PLATFORMS = ("youtube", "instagram", "facebook", "tiktok")
MAX_PER_DAY = 10
GAPS = (30, 60, 90, 120, 180, 240, 360, 480, 720, 1440)  # minutes the page offers
# Suggested times before ClipMaker has learned anything (then each platform's own best times replace them, from
# backend/services/insights/learn.py).
# They're common starting points, not measurements, and the page says exactly that.
DEFAULT_TIMES: dict[str, tuple[str, ...]] = {
    "youtube": ("12:00", "18:00"),
    "instagram": ("11:00", "19:00"),
    "facebook": ("13:00", "20:00"),
    "tiktok": ("19:00", "21:00"),
}
TIMES_WHY = ("A common time to start with, not something ClipMaker measured. Once your posts have stats, the plan "
             "suggests your own best times and says why.")


def platform_limit(pid: str) -> Optional[int]:
    value = ((platforms.load()["platforms"].get(pid) or {}).get("posts_per_day") or {}).get("value")
    return int(value) if isinstance(value, (int, float)) else None


def max_per_day(pid: str) -> int:
    """The most posts a day the rules allow: always below the platform's own limit, and never more than 10."""
    limit = platform_limit(pid)
    return MAX_PER_DAY if limit is None else max(1, min(MAX_PER_DAY, limit - 1))


def get(pid: str, conn=None, learned: bool = True) -> slots.Rules:
    def read(c) -> Optional[Any]:
        return c.execute("SELECT * FROM plan_rules WHERE platform=?", (pid,)).fetchone()

    if conn is None:
        with db.db() as c:
            row = read(c)
    else:
        row = read(conn)
    times = DEFAULT_TIMES.get(pid, ())
    if row is None:
        r = slots.Rules(platform=pid, times=times)
    else:
        r = slots.Rules(platform=pid, posts_per_day=min(int(row["posts_per_day"]), max_per_day(pid)),
                        gap_minutes=int(row["gap_minutes"]), quiet_start=row["quiet_start"],
                        quiet_end=row["quiet_end"],
                        days_off=tuple(sorted({int(d) for d in db.loads(row["days_off"], []) if 0 <= int(d) <= 6})),
                        times=times)
    if learned:
        found = learned_times(pid, r)
        if found:
            r = replace(r, times=found[0])
    return r


def learned_times(pid: str, r: slots.Rules) -> Optional[tuple[tuple[str, ...], str]]:
    """The platform's best times learned from its posts (milestone 9), or None to keep the common ones. Learning
    never stops planning: anything going wrong here leaves the common times."""
    try:
        from backend.services.insights import learn

        return learn.best_times(pid, r)
    except Exception:  # noqa: BLE001
        log.warning("couldn't read the learned times for %s", pid, exc_info=True)
        return None


def times_why(pid: str, r: slots.Rules) -> str:
    found = learned_times(pid, r)
    return found[1] if found else TIMES_WHY


def save(pid: str, posts_per_day: int, gap_minutes: int, quiet_start: Optional[str], quiet_end: Optional[str],
         days_off: list[int]) -> slots.Rules:
    if pid not in PLATFORMS:
        raise ValueError("unknown platform")
    if not 1 <= posts_per_day <= max_per_day(pid):
        raise ValueError(f"{platforms.name(pid)} allows 1 to {max_per_day(pid)} posts a day here.")
    if gap_minutes not in GAPS:
        raise ValueError("Pick one of the gaps offered.")
    if (quiet_start is None) != (quiet_end is None):
        raise ValueError("Quiet hours need a start and an end.")
    if quiet_start is not None:
        slots.hhmm(quiet_start)
        slots.hhmm(quiet_end or "")
        if quiet_start == quiet_end:
            quiet_start = quiet_end = None
    days = sorted({int(d) for d in days_off})
    if any(not 0 <= d <= 6 for d in days):
        raise ValueError("Days off are Monday (0) to Sunday (6).")
    if len(days) == 7:
        raise ValueError("Leave at least one day to post on.")
    with db.db() as conn:
        conn.execute(
            "INSERT INTO plan_rules(platform, posts_per_day, gap_minutes, quiet_start, quiet_end, days_off, updated_at)"
            " VALUES(?,?,?,?,?,?,?) ON CONFLICT(platform) DO UPDATE SET posts_per_day=excluded.posts_per_day,"
            " gap_minutes=excluded.gap_minutes, quiet_start=excluded.quiet_start, quiet_end=excluded.quiet_end,"
            " days_off=excluded.days_off, updated_at=excluded.updated_at",
            (pid, posts_per_day, gap_minutes, quiet_start, quiet_end, db.dumps(days), db.now()))
    return get(pid)


# --- the time zone --------------------------------------------------------------------------------------------------

def system_zone() -> Optional[str]:
    """The IANA name of the computer's time zone, where the system says it (Linux and macOS); None on Windows,
    where the page's answer is used instead."""
    candidates: list[str] = []
    tz_env = os.environ.get("TZ", "").lstrip(":")
    if tz_env:
        candidates.append(tz_env)
    try:
        candidates.append(Path("/etc/timezone").read_text(encoding="utf-8").strip())
    except OSError:
        pass
    try:
        target = str(Path("/etc/localtime").resolve())
        if "zoneinfo/" in target:
            candidates.append(target.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    for name in candidates:
        try:
            slots.zone(name)
            return name
        except ValueError:
            continue
    return None


def zone_name() -> tuple[str, str]:
    """(name, where it came from): "set" when the page or the user chose it, "system" or "fallback" otherwise."""
    saved = db.get_setting("time_zone")
    if isinstance(saved, str):
        try:
            slots.zone(saved)
            return saved, "set"
        except ValueError:
            pass
    found = system_zone()
    return (found, "system") if found else ("UTC", "fallback")


def tz() -> ZoneInfo:
    return slots.zone(zone_name()[0])


def clock_12h() -> bool:
    value = db.get_setting("clock_12h")
    return True if value is None else bool(value)


def set_zone(name: str, h12: Optional[bool] = None) -> None:
    slots.zone(name)  # raises ValueError for an unknown name
    db.set_setting("time_zone", name)
    if h12 is not None:
        db.set_setting("clock_12h", bool(h12))
