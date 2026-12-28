"""The bundled emoji pictures (Noto Emoji, see assets/licenses/Noto-Emoji-LICENSE.txt), made by
scripts/fetch_emoji.py. Emoji are always drawn as pictures, in the preview and in the export."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from backend import config

DIR = config.ASSETS_DIR / "emoji"
CALLOUTS_DIR = config.ASSETS_DIR / "callouts"

# Generic Follow, Like and Comment buttons, drawn for ClipMaker (scripts/make_callouts.mjs): no platform's logo.
# They are placed and exported like emoji, so each has a character of its own, from Unicode's private use area.
CALLOUTS: list[dict[str, str]] = [
    {"cp": "callout-follow", "char": "\ue001", "name": "Follow", "group": "Callouts"},
    {"cp": "callout-like", "char": "\ue002", "name": "Like", "group": "Callouts"},
    {"cp": "callout-comment", "char": "\ue003", "name": "Comment", "group": "Callouts"},
]


@lru_cache(maxsize=1)
def index() -> list[dict[str, str]]:
    """Every emoji: code point (hex), the character, its Unicode name and its group, in picker order. Then the
    callouts, whose "code point" is their file name."""
    return [*json.loads((DIR / "index.json").read_text(encoding="utf-8")), *CALLOUTS]


def _file(cp: str) -> Path:
    return (CALLOUTS_DIR if cp.startswith("callout-") else DIR) / f"{cp}.webp"


@lru_cache(maxsize=1)
def _by_char() -> dict[str, str]:
    return {e["char"]: e["cp"] for e in index()}


def normalize(char: str) -> str:
    """The emoji without variation selectors (U+FE0F), the way the index stores it."""
    return char.replace("\ufe0f", "").replace("\ufe0e", "")


def known(char: str) -> bool:
    return normalize(char) in _by_char()


def file_for(char: str) -> Path | None:
    cp = _by_char().get(normalize(char))
    return _file(cp) if cp else None


def file_for_cp(cp: str) -> Path | None:
    """The picture for a code point given in hex (or a callout's name), only if it is one of ours (no path tricks)."""
    if cp in {e["cp"] for e in index()}:
        return _file(cp)
    return None


# Words that suggest an emoji over a caption. Matched on the word's letters, lowercased, with a plural or
# -ing/-ed ending allowed; only emoji in the bundled set are used.
KEYWORDS: dict[str, str] = {
    "fire": "🔥", "hot": "🔥", "lit": "🔥", "burn": "🔥", "love": "❤", "heart": "❤", "money": "💰", "cash": "💰",
    "dollar": "💵", "rich": "🤑", "pay": "💵", "price": "💲", "cost": "💲", "laugh": "😂", "funny": "😂", "lol": "😂",
    "joke": "😂", "crazy": "🤯", "insane": "🤯", "mind": "🤯", "think": "🤔", "idea": "💡", "question": "❓",
    "why": "🤔", "how": "🤔", "secret": "🤫", "quiet": "🤫", "cry": "😭", "sad": "😢", "angry": "😠", "mad": "😠",
    "scared": "😨", "fear": "😨", "shock": "😱", "wow": "😮", "cool": "😎", "happy": "😀", "smile": "😊",
    "win": "🏆", "winner": "🏆", "champion": "🏆", "first": "🥇", "best": "🥇", "goal": "🎯", "target": "🎯",
    "focus": "🎯", "rocket": "🚀", "launch": "🚀", "fast": "⚡", "speed": "⚡", "quick": "⚡", "power": "⚡",
    "energy": "⚡", "strong": "💪", "gym": "💪", "muscle": "💪", "work": "💼", "job": "💼", "business": "💼",
    "office": "💼", "time": "⏰", "clock": "⏰", "late": "⏰", "morning": "🌅", "night": "🌙", "sleep": "😴",
    "tired": "😴", "eat": "🍽", "food": "🍽", "hungry": "🍽", "cook": "🍳", "cooking": "🍳", "pizza": "🍕",
    "burger": "🍔", "coffee": "☕", "tea": "🍵", "beer": "🍺", "wine": "🍷", "cake": "🎂", "birthday": "🎂",
    "party": "🎉", "celebrate": "🎉", "congrats": "🎉", "gift": "🎁", "present": "🎁", "music": "🎵", "song": "🎵",
    "sing": "🎤", "dance": "💃", "movie": "🎬", "film": "🎬", "camera": "📷", "photo": "📷", "phone": "📱",
    "call": "📞", "computer": "💻", "code": "💻", "email": "📧", "book": "📚", "read": "📚", "learn": "📚",
    "school": "🎓", "study": "📚", "write": "✍", "plan": "📝", "list": "📝", "chart": "📈", "growth": "📈",
    "grow": "📈", "up": "📈", "down": "📉", "drop": "📉", "lose": "📉", "check": "✅", "yes": "✅", "right": "✅",
    "correct": "✅", "done": "✅", "no": "❌", "wrong": "❌", "never": "🚫", "stop": "🛑", "warning": "⚠",
    "danger": "⚠", "careful": "⚠", "star": "⭐", "amazing": "🤩", "perfect": "💯", "hundred": "💯", "100": "💯",
    "brain": "🧠", "smart": "🧠", "eye": "👀", "look": "👀", "see": "👀", "watch": "👀", "listen": "👂",
    "hand": "✋", "clap": "👏", "thanks": "🙏", "please": "🙏", "pray": "🙏", "ok": "👌", "good": "👍",
    "great": "👍", "bad": "👎", "car": "🚗", "drive": "🚗", "plane": "✈", "fly": "✈", "travel": "✈", "trip": "✈",
    "home": "🏠", "house": "🏠", "world": "🌍", "earth": "🌍", "sun": "☀", "rain": "🌧", "snow": "❄", "cold": "🥶",
    "water": "💧", "dog": "🐶", "cat": "🐱", "baby": "👶", "kid": "👶", "family": "👪", "friend": "🤝",
    "deal": "🤝", "team": "🤝", "king": "👑", "queen": "👑", "game": "🎮", "play": "🎮", "ball": "⚽",
    "soccer": "⚽", "football": "🏈", "basketball": "🏀", "run": "🏃", "running": "🏃", "bomb": "💣",
    "explode": "💥", "boom": "💥", "magic": "✨", "new": "✨", "clean": "✨", "sparkle": "✨", "key": "🔑",
    "lock": "🔒", "safe": "🔒", "tool": "🔧", "fix": "🔧", "build": "🔨", "light": "💡", "bulb": "💡",
    "sick": "🤒", "doctor": "🩺", "health": "🩺", "skull": "💀", "dead": "💀", "ghost": "👻", "devil": "😈",
    "angel": "😇", "kiss": "😘", "hug": "🤗", "shh": "🤫", "sweat": "😅", "nervous": "😬", "awkward": "😬",
    "gold": "🥇", "diamond": "💎", "100%": "💯", "calendar": "📅", "today": "📅", "tomorrow": "📅",
    "point": "👉", "here": "👉", "this": "👉", "pizza": "🍕", "apple": "🍎", "tree": "🌳", "plant": "🌱",
    "flower": "🌸", "ocean": "🌊", "wave": "🌊", "mountain": "⛰",
}


def _stem(word: str) -> str:
    w = "".join(c for c in word.lower() if c.isalnum() or c == "%")
    return w


def suggest_for(word: str) -> str | None:
    """An emoji for a word, if one fits."""
    w = _stem(word)
    if not w:
        return None
    for cand in (w, w[:-1] if w.endswith("s") else "", w[:-2] if w.endswith("es") else "", w[:-3] if w.endswith("ing") else "",
                 w[:-2] if w.endswith("ed") else "", w[:-1] if w.endswith("d") else ""):
        if cand and cand in KEYWORDS and known(KEYWORDS[cand]):
            return normalize(KEYWORDS[cand])
    return None
