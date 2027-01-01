"""The monthly AI budget: what Claude has cost this month, by feature, against the cap (set in Settings)."""

from __future__ import annotations

from fastapi import APIRouter

from backend.models import Out
from backend.services import budget

router = APIRouter(prefix="/api", tags=["budget"])


class FeatureSpend(Out):
    feature: str
    label: str
    requests: int
    cost: float


class BudgetOut(Out):
    month: str  # YYYY-MM
    cap: float  # dollars
    spent: float
    share: float  # spent / cap
    warn: bool  # 80% or more used
    paused: bool  # the cap is reached: AI features are paused and free mode is used
    resets_on: str  # the first day of next month
    note: str  # what to tell the user, if anything
    by_feature: list[FeatureSpend]


@router.get("/budget", response_model=BudgetOut)
def get_budget() -> BudgetOut:
    s = budget.status()
    if s["paused"]:
        note = budget.pause_note()
    elif s["warn"]:
        note = (f"{round(s['share'] * 100)}% of this month's AI budget is used ({budget.money(s['spent'])} of "
                f"{budget.money(s['cap'])}). At the cap, AI features pause and free mode takes over.")
    else:
        note = ""
    return BudgetOut(note=note, **s)
