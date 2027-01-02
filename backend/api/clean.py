"""Clean language settings (brief section 6.5): the swear word list, and what happens to swear words in clips
you download and in clips for each platform. A clip can still choose for itself in the editor."""

from __future__ import annotations

from fastapi import APIRouter

from backend.pipeline import clean

router = APIRouter(prefix="/api", tags=["clean"])


@router.get("/clean-language", response_model=clean.CleanSettings)
def get_clean() -> clean.CleanSettings:
    return clean.settings()


@router.put("/clean-language", response_model=clean.CleanSettings)
def put_clean(body: clean.CleanSettings) -> clean.CleanSettings:
    return clean.save(body)


@router.post("/clean-language/reset-words", response_model=clean.CleanSettings)
def reset_words() -> clean.CleanSettings:
    """Put the starting word list back (the choices stay)."""
    return clean.save(clean.settings().model_copy(update={"words": list(clean.DEFAULT_WORDS)}))
