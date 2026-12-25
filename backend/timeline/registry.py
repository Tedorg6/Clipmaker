"""The list of looks, effects, transitions and text animations, each with its settings and how it is
exported. The editor reads the same list (GET /api/registry) for names, settings and its preview code.

Entries whose preview doesn't match the export closely enough (tests/test_registry_parity.py) are marked
hidden, and the editor doesn't offer them. Effects and looks arrive with milestone 8; this is the start.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class Setting(BaseModel):
    key: str
    label: str
    kind: Literal["number", "color", "choice", "toggle"]
    default: float | str | bool
    min: Optional[float] = None
    max: Optional[float] = None
    step: Optional[float] = None
    choices: list[str] = Field(default_factory=list)


class RegistryEntry(BaseModel):
    id: str
    kind: Literal["transition", "look", "effect", "animation"]
    name: str
    settings: list[Setting] = Field(default_factory=list)
    hidden: bool = False
    # Export: for transitions, the ffmpeg xfade transition name.
    xfade: Optional[str] = None


TRANSITIONS: list[RegistryEntry] = [
    RegistryEntry(id="crossfade", kind="transition", name="Crossfade", xfade="fade"),
    RegistryEntry(id="dip-black", kind="transition", name="Dip to black", xfade="fadeblack"),
    RegistryEntry(id="dip-white", kind="transition", name="Dip to white", xfade="fadewhite"),
    RegistryEntry(id="slide-left", kind="transition", name="Slide left", xfade="slideleft"),
    RegistryEntry(id="slide-up", kind="transition", name="Slide up", xfade="slideup"),
    RegistryEntry(id="wipe-left", kind="transition", name="Wipe", xfade="wipeleft"),
    RegistryEntry(id="zoom-in", kind="transition", name="Zoom in", xfade="zoomin"),
    RegistryEntry(id="circle-open", kind="transition", name="Circle", xfade="circleopen"),
]

ENTRIES: dict[str, RegistryEntry] = {e.id: e for e in TRANSITIONS}


def get(entry_id: str, kind: str) -> Optional[RegistryEntry]:
    e = ENTRIES.get(entry_id)
    return e if e and e.kind == kind else None


def public() -> list[RegistryEntry]:
    return [e for e in ENTRIES.values() if not e.hidden]
