"""The platform limits file, `backend/assets/platforms.json`: caption and title lengths, hashtags, video length and
size, posts per day, each with the date it was checked and its source. Everything that needs a limit reads it here.
"""

from __future__ import annotations

import functools
import json
from typing import Optional

from backend import config

PATH = config.ASSETS_DIR / "platforms.json"
ORDER = ("youtube", "instagram", "facebook", "tiktok")


@functools.lru_cache(maxsize=1)
def load() -> dict:
    with open(PATH, encoding="utf-8") as f:
        data = json.load(f)
    assert list(data["platforms"]) == list(ORDER), "platforms.json lists the platforms in ORDER"
    return data


def platform(pid: str) -> dict:
    return load()["platforms"][pid]


def name(pid: str) -> str:
    return platform(pid)["name"]


def text_limit(pid: str, part: str) -> Optional[dict]:
    """The limit for a part of the post text (title, caption, hashtags), or None when the platform has no such part."""
    return platform(pid)["text"].get(part)


def has_title(pid: str) -> bool:
    return "title" in platform(pid)["text"]


def measure(text: str, count: str = "chars") -> int:
    """Length as the platforms count it: UTF-16 code units for characters, or UTF-8 bytes."""
    if count == "bytes":
        return len(text.encode("utf-8"))
    return len(text.encode("utf-16-le")) // 2


def hashtag_room(pid: str) -> tuple[Optional[int], int]:
    """(the most hashtags allowed or None when no limit is documented, how many ClipMaker suggests)."""
    lim = text_limit(pid, "hashtags") or {}
    most = lim.get("value")
    return most, min(most or 99, lim.get("suggest") or 3)
