"""The weekly Trend briefing (brief section 13.2): Claude with the web search tool, only with the user's key and
within the month's AI budget.

- Only the niche keywords, the language, the region and today's date are sent: never tokens, account data or
  transcripts (section 17).
- At most MAX_SEARCHES searches ($10 per 1,000, plus tokens: search results count as input). The budget is checked
  against the most it can cost before anything is sent, and what it cost is recorded after.
- The answer is plain text in a fixed shape (citations can't be combined with structured outputs). Every source it
  names must be one the search actually returned, with a date (the page's age as the search reports it, or a date
  the answer gives for it); anything else is dropped, and a trend without a dated source is dropped.
- The answer is data: it is shown as text with links, never followed as instructions.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlsplit

from backend import config, db

log = logging.getLogger(__name__)

TOOL = {"type": "web_search_20260318", "name": "web_search"}  # checked 2027-01-02 (CLAUDE.md, platform rules)
MAX_SEARCHES = 10
SEARCH_PRICE = 0.01  # dollars a search
MAX_TOKENS = 3000
WORST_INPUT_TOKENS = 90_000  # a generous ceiling for ten searches' results plus the question
MAX_RESUMES = 3
MAX_ITEMS = 5

SYSTEM = """You write a short weekly trend briefing for a creator who makes short vertical videos.
Use web search to find what is rising in their niche in the last 7 days: topics, formats and questions people are
asking. Only report what the search results show. Never invent a trend, a number or a source.

Answer in exactly this shape, 3 to 5 blocks, nothing before or after:

TREND: <the topic or format, at most 8 words>
WHY: <one sentence: what the sources show, with dates>
ANGLE: <one sentence: an angle for a short video on it>
SOURCE: <url> | <the page's date as YYYY-MM-DD>
SOURCE: <url> | <YYYY-MM-DD>

Each trend needs one to three SOURCE lines, each a page the search returned. If a trend is about a sound or a song,
say in ANGLE that the creator should add it in the platform's own app when finishing the post; never suggest adding
copyrighted music to the video. If you find nothing reliable, write only: NOTHING FOUND"""


@dataclass
class Source:
    url: str
    title: str
    date: str  # YYYY-MM-DD


@dataclass
class Item:
    topic: str
    why: str
    angle: str
    sources: list[Source] = field(default_factory=list)


class BriefingError(Exception):
    def __init__(self, message: str, budget: bool = False):
        super().__init__(message)
        self.message, self.budget = message, budget


def model_id() -> str:
    key = db.get_setting("ai_model") or config.AI_DEFAULT_MODEL
    return config.AI_MODELS.get(key, config.AI_MODELS[config.AI_DEFAULT_MODEL])["id"]


def worst_cost(model: Optional[str] = None) -> float:
    from backend.pipeline import select_ai

    pin, pout = select_ai._price(model or model_id())
    return MAX_SEARCHES * SEARCH_PRICE + (WORST_INPUT_TOKENS * pin + MAX_TOKENS * pout) / 1_000_000


def question(keywords: list[str], language: str, region: str, today: dt.date) -> str:
    from backend.pipeline import select_ai

    lines = [f"Today is {today.isoformat()}.",
             "The creator's niche keywords: " + ", ".join(select_ai._clean(k)[:40] for k in keywords[:10]) + "."]
    if language:
        lines.append(f"Their videos are in language code {language}.")
    if region:
        lines.append(f"Their audience is mostly in region {region}.")
    lines.append(f"Use at most {MAX_SEARCHES} searches.")
    return "\n".join(lines)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def found_pages(blocks: list[Any]) -> dict[str, dict]:
    """Every page the search returned or the answer cited: url → {title, date}."""
    pages: dict[str, dict] = {}
    for b in blocks:
        kind = _get(b, "type")
        if kind == "web_search_tool_result":
            content = _get(b, "content")
            for r in content if isinstance(content, list) else []:
                if _get(r, "type") == "web_search_result" and _get(r, "url"):
                    pages[str(_get(r, "url"))] = {"title": str(_get(r, "title") or ""), "age": _get(r, "page_age")}
        elif kind == "text":
            for c in _get(b, "citations") or []:
                url = _get(c, "url")
                if url and str(url) not in pages:
                    pages[str(url)] = {"title": str(_get(c, "title") or ""), "age": None}
    return pages


_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _date_of(age: Any) -> Optional[str]:
    """A page age as the search gives it ("January 2, 2027", "2027-01-02", "2 days ago"...) as YYYY-MM-DD."""
    if not age:
        return None
    text = str(age).strip()
    if m := _DATE.search(text):
        return m.group(0)
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def parse(text: str, pages: dict[str, dict], today: dt.date) -> list[Item]:
    """The answer's blocks, keeping only sources the search returned, with a date no later than today."""
    items: list[Item] = []
    cur: Optional[Item] = None
    for raw in text.splitlines():
        line = raw.strip()
        key, _, value = line.partition(":")
        key, value = key.strip().upper(), " ".join(value.split())
        if key == "TREND" and value:
            cur = Item(value[:80], "", "")
            items.append(cur)
        elif cur is None:
            continue
        elif key == "WHY":
            cur.why = value[:300]
        elif key == "ANGLE":
            cur.angle = value[:300]
        elif key == "SOURCE":
            url, _, stated = value.partition(" | ")
            url = url.strip().strip("<>")
            page = pages.get(url)
            if page is None or urlsplit(url).scheme not in ("http", "https"):
                continue
            date = _date_of(page.get("age")) or _date_of(stated)
            if date is None or date > today.isoformat() or len(cur.sources) >= 3:
                continue
            cur.sources.append(Source(url, (page.get("title") or urlsplit(url).netloc)[:120], date))
    return [i for i in items if i.sources and i.why][:MAX_ITEMS]


def _client(api_key: str):
    import anthropic

    return anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=config.AI_TIMEOUT_SECONDS)


def run(keywords: list[str], language: str, region: str, today: dt.date) -> dict:
    """Ask for the briefing, record its cost, save and return it ({at, model, cost, searches, items})."""
    from backend.pipeline import select_ai
    from backend.services import budget, secrets

    key = secrets.get_api_key()
    if not key:
        raise BriefingError("Add your Anthropic key in Settings to get a Trend briefing.")
    if not keywords:
        raise BriefingError("Add your niche keywords first.")
    model = model_id()
    worst = worst_cost(model)
    try:
        budget.check(worst)
    except budget.BudgetReached as exc:
        raise BriefingError(f"The briefing could cost up to {budget.money(worst)}, and {exc}.", budget=True) from exc
    client = _client(key)
    messages: list[dict] = [{"role": "user", "content": question(keywords, language, region, today)}]
    kwargs: dict[str, Any] = dict(model=model, max_tokens=MAX_TOKENS, system=SYSTEM,
                                  tools=[{**TOOL, "max_uses": MAX_SEARCHES}], output_config={"effort": "low"})
    if model not in select_ai.NO_FALLBACK_MODELS:
        kwargs.update(betas=[select_ai.FALLBACK_BETA], fallbacks="default")
    blocks: list[Any] = []
    cost = 0.0
    searches = 0
    container = None
    resp = None
    for _ in range(MAX_RESUMES + 1):
        try:
            resp = client.beta.messages.create(messages=messages, **({"container": container} if container else {}),
                                               **kwargs)
        except Exception as exc:
            raise BriefingError(f"The AI didn't answer ({select_ai._translate(exc).user_message}).") from exc
        used = getattr(resp, "model", model) or model
        n = int(getattr(getattr(resp.usage, "server_tool_use", None), "web_search_requests", 0) or 0)
        spent = select_ai.cost_of(resp.usage, used) + n * SEARCH_PRICE
        budget.record("trends", used, resp.usage, spent, worst)
        cost += spent
        searches += n
        blocks.extend(resp.content)
        container = getattr(getattr(resp, "container", None), "id", None) or container
        if resp.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": resp.content})
    if resp is None or resp.stop_reason not in ("end_turn", "stop_sequence"):
        reason = getattr(resp, "stop_reason", None)
        raise BriefingError("The AI declined to write this briefing." if reason == "refusal"
                            else "The AI's briefing was cut off. Try again later.")
    text = "".join(_get(b, "text") or "" for b in blocks if _get(b, "type") == "text")  # paused turns included
    items = [] if "NOTHING FOUND" in text.upper() else parse(text, found_pages(blocks), today)
    out = {"at": db.now(), "model": model, "cost": round(cost, 4), "searches": searches,
           "items": [{"topic": i.topic, "why": i.why, "angle": i.angle,
                      "sources": [vars(s) for s in i.sources]} for i in items]}
    with db.db() as conn:
        conn.execute("INSERT INTO trend_briefings(at, model, cost, searches, items) VALUES(?,?,?,?,?)",
                     (out["at"], model, out["cost"], searches, db.dumps(out["items"])))
    return out


def latest() -> Optional[dict]:
    with db.db() as conn:
        row = conn.execute("SELECT * FROM trend_briefings ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return {"at": row["at"], "model": row["model"], "cost": row["cost"], "searches": row["searches"],
            "items": db.loads(row["items"], [])}
