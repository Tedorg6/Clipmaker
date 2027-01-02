"""What ClipMaker learned from the clips kept and dropped (brief section 6.4): how far along it is, and a way to
forget it all. Everything stays on this computer."""

from __future__ import annotations

from fastapi import APIRouter

from backend.models import Out
from backend.services import learning

router = APIRouter(prefix="/api/learning", tags=["learning"])


class LearningOut(Out):
    enabled: bool
    decisions: int  # clips kept or dropped so far
    needed: int  # decisions before it starts to count
    weight: float  # share of the ranking it has now, 0..0.35
    summary: list[str]  # what stands out ("More often keeps short clips")


class ResetOut(Out):
    removed: int


@router.get("", response_model=LearningOut)
def get_learning() -> LearningOut:
    return LearningOut(**learning.status())


@router.post("/reset", response_model=ResetOut)
def reset_learning() -> ResetOut:
    """Forget every kept, edited, deleted and thumbs record. The clips stay; their thumbs marks go too, as they no longer count."""
    from backend import db

    removed = learning.reset()
    with db.db() as conn:
        conn.execute("UPDATE clips SET rating=0")
    return ResetOut(removed=removed)
