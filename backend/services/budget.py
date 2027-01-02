"""The monthly AI budget (brief section 17): every request to Claude is checked against it before it is sent and
recorded after, with the usage the API reports. At 80% the app warns; at the cap AI features pause and free mode
takes over, with a message that says so. The check uses the most a request could cost (its input plus the longest
answer allowed), so spending never passes the cap."""

from __future__ import annotations

import calendar
import datetime as dt
import logging
import threading
from typing import Optional

from backend import config, db

log = logging.getLogger(__name__)

WARN_AT = 0.8
FEATURES = {
    "clips": "Picking clips",
    "titles": "Hook titles",
    "fit": "Fit to length",
    "keywords": "Key words and emoji",
    "emphasis": "Key words",
    "post_text": "Post text",
    "translate": "Translations",
    "trends": "Trend briefing",
    "other": "Other",
}
_lock = threading.Lock()  # checks and records from several requests at once add up in order


class BudgetReached(Exception):
    """This request would take the month's AI spending past the cap."""

    def __init__(self, cap: float, spent: float):
        self.cap, self.spent = cap, spent
        super().__init__(f"this month's AI budget of {money(cap)} is used up")


def money(v: float) -> str:
    return f"${v:,.2f}"


def month_of(when: Optional[dt.datetime] = None) -> str:
    return (when or dt.datetime.now()).strftime("%Y-%m")


def next_month_start(when: Optional[dt.datetime] = None) -> dt.date:
    d = (when or dt.datetime.now()).date()
    days = calendar.monthrange(d.year, d.month)[1]
    return d.replace(day=1) + dt.timedelta(days=days)


def cap() -> float:
    try:
        return max(0.0, float(db.get_setting("ai_budget")))
    except (TypeError, ValueError):
        return float(config.DEFAULT_SETTINGS["ai_budget"])


def spent(month: Optional[str] = None) -> float:
    with db.db() as conn:
        row = conn.execute("SELECT COALESCE(SUM(cost), 0) AS s FROM budget_usage WHERE month=?", (month or month_of(),)).fetchone()
    return float(row["s"])


def worst_case(model: str, text_chars: int, max_tokens: int = config.AI_MAX_OUTPUT_TOKENS) -> float:
    """The most one request can cost: its text at 3 characters a token (English is nearer 4) plus the longest
    answer allowed, at the model's prices."""
    from backend.pipeline import select_ai

    pin, pout = select_ai._price(model)
    return ((text_chars / 3 + 50) * pin + max_tokens * pout) / 1_000_000


def check(estimate: float) -> None:
    """Raise BudgetReached if a request that may cost `estimate` doesn't fit in what is left this month."""
    with _lock:
        c, s = cap(), spent()
    if s + estimate > c:
        raise BudgetReached(c, s)


def record(feature: str, model: str, usage, cost: float, estimate: float) -> None:
    """Keep what a request cost, with the tokens the API reported."""
    tokens_in = (getattr(usage, "input_tokens", 0) or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) \
        + (getattr(usage, "cache_read_input_tokens", 0) or 0)
    tokens_out = getattr(usage, "output_tokens", 0) or 0
    with _lock, db.db() as conn:
        before = _spent(conn)
        conn.execute(
            "INSERT INTO budget_usage (month, feature, model, estimated, cost, input_tokens, output_tokens, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (month_of(), feature if feature in FEATURES else "other", model, round(estimate, 6), round(cost, 6),
             int(tokens_in), int(tokens_out), db.now()))
        after = before + cost
    c = cap()
    if c > 0 and before < c * WARN_AT <= after:
        log.info("AI spending passed %d%% of this month's budget", round(WARN_AT * 100))


def _spent(conn) -> float:
    row = conn.execute("SELECT COALESCE(SUM(cost), 0) AS s FROM budget_usage WHERE month=?", (month_of(),)).fetchone()
    return float(row["s"])


def status() -> dict:
    """This month's spending, the cap, and whether the app warns or has paused AI."""
    month = month_of()
    c = cap()
    with db.db() as conn:
        rows = conn.execute(
            "SELECT feature, COUNT(*) AS n, SUM(cost) AS cost FROM budget_usage WHERE month=? GROUP BY feature ORDER BY cost DESC",
            (month,)).fetchall()
    s = sum(float(r["cost"] or 0) for r in rows)
    share = s / c if c > 0 else (1.0 if s > 0 else 0.0)
    paused = c <= 0 or s >= c
    return {
        "month": month,
        "cap": round(c, 2),
        "spent": round(s, 4),
        "share": round(share, 4),
        "warn": share >= WARN_AT,
        "paused": paused,
        "resets_on": next_month_start().isoformat(),
        "by_feature": [{"feature": r["feature"], "label": FEATURES.get(r["feature"], "Other"), "requests": int(r["n"]),
                        "cost": round(float(r["cost"] or 0), 4)} for r in rows],
    }


def paused() -> bool:
    c = cap()
    return c <= 0 or spent() >= c


def pause_note() -> str:
    c = cap()
    if c <= 0:
        return "The AI budget is set to $0, so AI features are off and free mode is used."
    when = next_month_start()
    return (f"This month's AI budget of {money(c)} is used up, so AI features are paused and free mode is used until "
            f"{when.strftime('%B')} {when.day}. You can raise the budget in Settings.")
