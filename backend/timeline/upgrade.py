"""Reading timeline documents written by older (or newer) versions of ClipMaker.

Every change to the document's shape bumps SCHEMA_VERSION and adds one function here that turns a
version-N document (plain JSON) into version N+1. Reading runs them in order, then checks the result.
"""

from __future__ import annotations

import copy
from typing import Any, Callable

from backend.timeline.document import SCHEMA_VERSION, TimelineDoc


class TooNew(ValueError):
    """Written by a newer ClipMaker: it may use things this version doesn't know, so it isn't opened."""


class Unreadable(ValueError):
    """Not a timeline document, or a broken one."""


def _v1_to_v2(doc: dict[str, Any]) -> dict[str, Any]:
    """Version 2 adds text styling, shapes, progress bars and caption editing; all new fields have defaults.
    Text styles lose bold and italic (the video fonts come in one weight each, so they did nothing)."""
    for track in doc.get("tracks", []):
        if track.get("kind") != "overlay":
            continue
        for item in track.get("items", []):
            style = item.get("style")
            if isinstance(style, dict):
                style.pop("bold", None)
                style.pop("italic", None)
                if style.get("font") == "Anton":
                    style["font"] = "anton"
    doc["schemaVersion"] = 2
    return doc


# version N -> function that turns a version-N document into version N+1.
UPGRADES: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {1: _v1_to_v2}


def upgrade(data: Any) -> dict[str, Any]:
    """Bring a stored document up to the current version (plain JSON in, plain JSON out)."""
    if not isinstance(data, dict):
        raise Unreadable("a timeline document is a JSON object")
    version = data.get("schemaVersion")
    if not isinstance(version, int) or version < 1:
        raise Unreadable("the document has no valid schemaVersion")
    if version > SCHEMA_VERSION:
        raise TooNew(f"this clip was edited with a newer version of ClipMaker (document version {version})")
    doc = copy.deepcopy(data)
    while doc["schemaVersion"] < SCHEMA_VERSION:
        step = UPGRADES.get(doc["schemaVersion"])
        if step is None:
            raise Unreadable(f"no way to read document version {doc['schemaVersion']}")
        doc = step(doc)
    return doc


def load(data: Any) -> TimelineDoc:
    """Upgrade, then check. Raises Unreadable or TooNew with a plain reason."""
    doc = upgrade(data)
    try:
        return TimelineDoc.model_validate(doc)
    except ValueError as exc:
        raise Unreadable(str(exc)) from exc


def dump(doc: TimelineDoc) -> dict[str, Any]:
    """The JSON form that is stored and sent to the browser."""
    return doc.model_dump(by_alias=True, mode="json")
