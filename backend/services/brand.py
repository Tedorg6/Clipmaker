"""The brand kit and the files templates carry (brief section 5.6).

Brand colors, fonts and a logo belong to no single project, and neither do the pictures and fonts a template
uses. Those files are kept once in the data folder ("shared", named by their SHA-256), checked exactly as an
import is (pictures re-encoded, fonts parsed carefully). Before a project uses one, it is imported into that
project's assets folder like any other import (the same file twice is kept once), so a project never depends
on a file outside its own folder.

In a stored template, a shared file is named by an asset of the form
`{"kind": "font", "source": "builtin", "name": "shared:<sha256>.ttf"}`; `localize` turns those into the
project's own imports.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from backend import config, db
from backend.services import assets, fonts

SHARED_NAME = re.compile(r"^shared:([0-9a-f]{64})\.(png|ttf|otf)$")
FILE_NAME = re.compile(r"^([0-9a-f]{64})\.(png|ttf|otf)$")
MAX_COLORS = 8
MAX_FONTS = 4


def folder() -> Path:
    d = config.DATA_DIR / "shared"
    d.mkdir(parents=True, exist_ok=True)
    return d


class SharedFile(BaseModel):
    kind: Literal["image", "font"]
    name: str = Field(max_length=120)  # what it was called when imported
    file: str  # <sha256>.<ext> in the shared folder
    family: str = ""  # fonts
    width: int = 0  # pictures
    height: int = 0

    @property
    def path(self) -> Path:
        return folder() / self.file


def keep(kind: str, filename: str, data: bytes) -> SharedFile:
    """Check a picture or font and keep it in the shared folder. Raises assets.AssetError with a plain reason."""
    name = (Path(filename).stem or kind)[:120]
    if kind == "image":
        body, w, h, _ = assets.clean_image(data)
        ext, meta = ".png", {"width": w, "height": h}
    elif kind == "font":
        m = assets.check_font(data)
        body, ext, meta = data, (".otf" if data[:4] == b"OTTO" else ".ttf"), {"family": m.family}
    else:
        raise assets.AssetError("only pictures and fonts can be kept for the brand kit and templates")
    digest = hashlib.sha256(body).hexdigest()
    path = folder() / f"{digest}{ext}"
    if not path.exists():
        tmp = path.with_suffix(".part")
        tmp.write_bytes(body)
        tmp.replace(path)
    return SharedFile(kind=kind, name=name, file=path.name, **meta)  # type: ignore[arg-type]


def keep_asset(stored: assets.Stored) -> SharedFile:
    return keep(stored.kind, stored.name + stored.path.suffix, stored.path.read_bytes())


def ref_name(f: SharedFile) -> str:
    return f"shared:{f.file}"


def from_ref_name(kind: str, name: str) -> Optional[SharedFile]:
    m = SHARED_NAME.match(name or "")
    if not m or not (folder() / f"{m.group(1)}.{m.group(2)}").is_file():
        return None
    return describe(kind, f"{m.group(1)}.{m.group(2)}")


def describe(kind: str, file: str, name: str = "") -> Optional[SharedFile]:
    if not FILE_NAME.match(file):
        return None
    path = folder() / file
    if not path.is_file():
        return None
    if kind == "font":
        try:
            m = assets.check_font(path.read_bytes())
        except assets.AssetError:
            return None
        return SharedFile(kind="font", name=name or m.family, file=file, family=m.family)
    data = path.read_bytes()
    w, h = assets.image_size(data, "png")
    return SharedFile(kind="image", name=name or "Logo", file=file, width=w, height=h)


def into_project(conn: sqlite3.Connection, project: dict, f: SharedFile) -> assets.Stored:
    """Import a shared file into a project (once: the same file again gives the first import back)."""
    return assets.add(conn, project, f.kind, f.name + Path(f.file).suffix, f.path.read_bytes())


# --- the brand kit --------------------------------------------------------------------------------------------


class BrandFont(BaseModel):
    builtin: Optional[str] = None  # a built-in video font id
    shared: Optional[SharedFile] = None  # an imported font


class BrandKit(BaseModel):
    colors: list[str] = Field(default_factory=list)
    fonts: list[BrandFont] = Field(default_factory=list)
    logo: Optional[SharedFile] = None


def load() -> BrandKit:
    raw = db.get_setting("brand_kit")
    try:
        kit = BrandKit.model_validate(raw) if isinstance(raw, dict) else BrandKit()
    except ValueError:
        kit = BrandKit()
    # Files removed from the shared folder by hand are dropped, not shown broken.
    kit.fonts = [f for f in kit.fonts if (f.builtin and f.builtin in fonts.VIDEO_FONTS) or (f.shared and f.shared.path.is_file())]
    if kit.logo and not kit.logo.path.is_file():
        kit.logo = None
    return kit


def save(kit: BrandKit) -> BrandKit:
    db.set_setting("brand_kit", kit.model_dump())
    return load()


def font_key(f: BrandFont) -> str:
    """How the API names a brand font: a built-in font id, or shared:<file>."""
    return f.builtin if f.builtin else ref_name(f.shared)  # type: ignore[arg-type]


def for_titles(kit: BrandKit) -> dict:
    """The brand kit as the export's cover titles read it (pipeline/exports.title_item)."""
    return {"colors": kit.colors, "fonts": [f.builtin for f in kit.fonts if f.builtin]}
