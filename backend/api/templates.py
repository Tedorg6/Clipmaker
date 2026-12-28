"""Templates, the brand kit and Apply to all (brief section 5.6). The document work is in timeline/templates.py;
the shared files (brand fonts and logo, a template's pictures and fonts) in services/brand.py."""

from __future__ import annotations

import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from backend import db
from backend.api.common import fail, get_clip_row, get_project_row
from backend.models import Out
from backend.pipeline import exports
from backend.services import assets, brand, fonts
from backend.timeline import store, upgrade
from backend.timeline import templates as tpl
from backend.timeline.document import HEX, AssetRef, CaptionStyleDoc, TimelineDoc

router = APIRouter(prefix="/api", tags=["templates"])

Part = Literal["captions", "text", "look", "layout", "logo", "music", "intro", "outro"]
MAX_TEMPLATES = 50
LOGO_SHARE = 0.2  # a brand logo put on a clip is this share of the canvas width


# --- shared files in fragments --------------------------------------------------------------------------------


def _rename_font(frag: tpl.Fragment, old: str, new: str) -> None:
    if frag.captions and frag.captions.font == old:
        frag.captions.font = new
    for style in (frag.text, frag.intro.style if frag.intro else None, frag.outro.style if frag.outro else None):
        if style is not None and style.font == old:
            style.font = new


def to_shared(conn: sqlite3.Connection, frag: tpl.Fragment, project_id: int) -> tpl.Fragment:
    """A fragment that no longer depends on its project: imported fonts and the logo become shared files."""
    out = frag.model_copy(deep=True)
    out.assets = {}
    for key, ref in frag.assets.items():
        s = assets.get(conn, ref.library_id, project_id) if ref.source == "library" and ref.library_id else None
        if s is None:
            _rename_font(out, key, "anton")  # gone: the template uses a built-in font instead
            continue
        f = brand.keep_asset(s)
        new = f"{ref.kind}-{f.file[:12]}"
        out.assets[new] = AssetRef(kind=ref.kind, source="builtin", name=brand.ref_name(f))
        _rename_font(out, key, new)
    if out.logo is not None:
        ref = out.logo.asset
        s = assets.get(conn, ref.library_id, project_id) if ref.source == "library" and ref.library_id else None
        if s is None:
            out.logo = None
        else:
            out.logo.asset = AssetRef(kind="image", source="builtin", name=brand.ref_name(brand.keep_asset(s)))
    return out


def localize(conn: sqlite3.Connection, frag: tpl.Fragment, project: dict) -> tpl.Fragment:
    """The fragment with its shared files imported into `project` (each file once)."""
    out = frag.model_copy(deep=True)
    out.assets = {}
    for key, ref in frag.assets.items():
        f = brand.from_ref_name(ref.kind, ref.name or "") if ref.source == "builtin" else None
        if f is None:
            if ref.source == "library":
                out.assets[key] = ref
            else:
                _rename_font(out, key, "anton")
            continue
        s = brand.into_project(conn, project, f)
        new = f"font-{s.id}"
        out.assets[new] = AssetRef(kind=ref.kind, source="library", library_id=s.id, name=s.family or s.name)
        _rename_font(out, key, new)
    if out.logo is not None and out.logo.asset.source == "builtin":
        f = brand.from_ref_name("image", out.logo.asset.name or "")
        if f is None:
            out.logo = None
        else:
            s = brand.into_project(conn, project, f)
            out.logo.asset = AssetRef(kind="image", source="library", library_id=s.id, name=s.name)
    return out


def _brand_logo(conn: sqlite3.Connection, project: dict, canvas_width: int) -> Optional[tpl.LogoPart]:
    kit = brand.load()
    if kit.logo is None:
        return None
    s = brand.into_project(conn, project, kit.logo)
    return tpl.LogoPart(asset=AssetRef(kind="image", source="library", library_id=s.id, name=s.name),
                        width=round(canvas_width * LOGO_SHARE))


def _brand_font(conn: sqlite3.Connection, project: dict, kit: brand.BrandKit) -> tuple[Optional[str], dict[str, AssetRef]]:
    """The brand kit's first font as a font key for `project` (an imported one is copied into it), or None."""
    if kit.fonts and kit.fonts[0].builtin:
        return kit.fonts[0].builtin, {}
    if kit.fonts and kit.fonts[0].shared:
        s = brand.into_project(conn, project, kit.fonts[0].shared)
        key = f"font-{s.id}"
        return key, {key: AssetRef(kind="font", source="library", library_id=s.id, name=s.family)}
    return None, {}


def _card_style(conn: sqlite3.Connection, project: dict) -> tuple[dict, dict[str, AssetRef]]:
    """Intro and outro cards in the brand kit's colors and first font."""
    kit = brand.load()
    color = kit.colors[0] if kit.colors else "#FFFFFF"
    box = kit.colors[1] if len(kit.colors) > 1 else "#000000"
    font, extra = _brand_font(conn, project, kit)
    return tpl.card_style(color, box, font or "anton").model_dump(by_alias=True), extra


def _brand_captions(conn: sqlite3.Connection, project: dict, doc) -> tuple[Optional[CaptionStyleDoc], dict[str, AssetRef]]:
    """The clip's caption style in the brand kit's first font, with its first color for the highlighted word."""
    kit = brand.load()
    capt = doc.captions() if doc is not None else None
    if capt is None or not (kit.colors or kit.fonts):
        return None, {}
    style = capt.style.model_copy(deep=True)
    if kit.colors:
        style.highlight_color = kit.colors[0]
    font, extra = _brand_font(conn, project, kit)
    if font:
        style.font = font
    return style, extra


# --- templates ------------------------------------------------------------------------------------------------


class TemplateOut(Out):
    id: int
    name: str
    parts: list[str]
    part_labels: list[str]
    fragment: dict
    created_at: float
    updated_at: float


class CardIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    duration: float = Field(2.0, ge=0.5, le=6)


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    clip_id: int
    parts: list[Part] = Field(min_length=1)
    document: Optional[dict] = None  # the edit as it is now; the saved one when left out
    intro: Optional[CardIn] = None
    outro: Optional[CardIn] = None


class TemplateRename(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class ApplyToDocument(BaseModel):
    clip_id: int
    document: dict
    parts: Optional[list[Part]] = None  # some of the template's parts; all when left out


class DocumentOut(Out):
    document: TimelineDoc
    parts: list[str]


def _fragment(row) -> tpl.Fragment:
    return tpl.Fragment.model_validate(db.loads(row["fragment"], {}))


def _template_out(row) -> TemplateOut:
    frag = _fragment(row)
    parts = frag.parts()
    return TemplateOut(id=row["id"], name=row["name"], parts=parts, part_labels=[tpl.PART_LABELS[p] for p in parts],
                       fragment=frag.model_dump(by_alias=True, exclude_none=True), created_at=row["created_at"],
                       updated_at=row["updated_at"])


def _template_row(conn: sqlite3.Connection, template_id: int):
    row = conn.execute("SELECT * FROM templates WHERE id=?", (template_id,)).fetchone()
    if row is None:
        raise fail("unexpected", status=404, message="That template isn't here any more.")
    return row


def _reason(exc: Exception) -> str:
    lines = [t.strip() for t in str(exc).split("\n") if t.strip() and not t.strip().startswith("For further")]
    first = next((t for t in lines if t.startswith("Value error,")), lines[-1] if lines else "it isn't a timeline")
    return f"That can't be used: {first.removeprefix('Value error, ').split(' [type=')[0]}."


def _doc(conn: sqlite3.Connection, clip_id: int, posted: Optional[dict]) -> TimelineDoc:
    if posted is None:
        doc, _, _ = store.load(conn, clip_id)
        return doc
    try:
        return upgrade.load(posted)
    except (upgrade.Unreadable, upgrade.TooNew, ValidationError) as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))


@router.get("/templates", response_model=list[TemplateOut])
def list_templates() -> list[TemplateOut]:
    with db.db() as conn:
        return [_template_out(r) for r in conn.execute("SELECT * FROM templates ORDER BY updated_at DESC")]


@router.post("/templates", response_model=TemplateOut)
def create_template(body: TemplateCreate) -> TemplateOut:
    """Save the chosen parts of a clip's style as a template, to use on any clip of any project."""
    with db.db() as conn:
        clip = get_clip_row(conn, body.clip_id)
        project = get_project_row(conn, clip["project_id"])
        doc = _doc(conn, body.clip_id, body.document)
        if conn.execute("SELECT COUNT(*) FROM templates").fetchone()[0] >= MAX_TEMPLATES:
            raise fail("unexpected", status=409, message=f"You can keep {MAX_TEMPLATES} templates. Delete one first.")
        cards = {}
        if body.intro or body.outro:
            style, extra = _card_style(conn, project)
            doc.assets.update(extra)
            for which in ("intro", "outro"):
                card = getattr(body, which)
                if card is not None:
                    cards[which] = tpl.CardPart(text=" ".join(card.text.split()), duration=card.duration, style=style)
        frag = tpl.extract(doc, body.parts, cards.get("intro"), cards.get("outro"))
        if "logo" in body.parts and frag.logo is None:
            frag.logo = _brand_logo(conn, project, doc.canvas.width)
        for key in list(frag.assets):
            if key not in doc.assets:
                del frag.assets[key]
        if not frag.parts():
            raise fail("unexpected", status=422, message="This clip has none of those parts to save (no text layer, music or logo).")
        stored = to_shared(conn, frag, project["id"])
        now = db.now()
        cur = conn.execute("INSERT INTO templates(name, fragment, created_at, updated_at) VALUES(?,?,?,?)",
                           (body.name.strip(), stored.model_dump_json(by_alias=True, exclude_none=True), now, now))
        return _template_out(_template_row(conn, int(cur.lastrowid)))


@router.put("/templates/{template_id}", response_model=TemplateOut)
def rename_template(template_id: int, body: TemplateRename) -> TemplateOut:
    with db.db() as conn:
        _template_row(conn, template_id)
        conn.execute("UPDATE templates SET name=?, updated_at=? WHERE id=?", (body.name.strip(), db.now(), template_id))
        return _template_out(_template_row(conn, template_id))


@router.delete("/templates/{template_id}", response_model=list[TemplateOut])
def delete_template(template_id: int) -> list[TemplateOut]:
    with db.db() as conn:
        _template_row(conn, template_id)
        conn.execute("DELETE FROM templates WHERE id=?", (template_id,))
    return list_templates()


@router.post("/templates/{template_id}/apply", response_model=DocumentOut, response_model_by_alias=True)
def apply_template(template_id: int, body: ApplyToDocument) -> DocumentOut:
    """The edit with the template's style. Nothing is saved: the editor puts it in as one step you can undo."""
    with db.db() as conn:
        frag = _fragment(_template_row(conn, template_id))
        clip = get_clip_row(conn, body.clip_id)
        project = get_project_row(conn, clip["project_id"])
        doc = _doc(conn, body.clip_id, body.document)
        if body.parts is not None:
            frag = tpl.only(frag, body.parts)
        frag = localize(conn, frag, project)
    try:
        return DocumentOut(document=tpl.apply(doc, frag), parts=frag.parts())
    except ValidationError as exc:
        raise fail("timeline_invalid", status=422, message=_reason(exc))


# --- Apply to all --------------------------------------------------------------------------------------------


class ProjectApply(BaseModel):
    source: Literal["clip", "template", "brand"]
    parts: list[Part] = Field(min_length=1)
    clip_id: Optional[int] = None  # source "clip": the clip whose style goes to the others
    document: Optional[dict] = None  # that clip's edit as it is now
    template_id: Optional[int] = None
    preview: bool = False  # True: change nothing; make pictures of the first three clips with the change


class ApplyPreview(Out):
    clip_id: int
    title: str
    export_id: int  # a picture being made; follow it with GET /exports/{id}


class ProjectApplyOut(Out):
    parts: list[str]
    part_labels: list[str]
    clips: int  # how many clips it goes to
    changed: list[int] = Field(default_factory=list)  # clips that changed (after applying)
    previews: list[ApplyPreview] = Field(default_factory=list)


@router.post("/projects/{project_id}/apply", response_model=ProjectApplyOut)
def apply_to_all(project_id: int, body: ProjectApply) -> ProjectApplyOut:
    """Apply captions, look, layout, logo or a template to every clip of a project. With `preview`, nothing changes:
    pictures of three of the clips with the change are made first. Each changed clip gets a restore point."""
    with db.db() as conn:
        project = get_project_row(conn, project_id)
        rows = conn.execute("SELECT id, title, rank FROM clips WHERE project_id=? ORDER BY rank", (project_id,)).fetchall()
        if body.source == "template":
            if body.template_id is None:
                raise fail("unexpected", status=422, message="Choose a template.")
            frag = localize(conn, tpl.only(_fragment(_template_row(conn, body.template_id)), body.parts), project)
        elif body.source == "clip":
            if body.clip_id is None:
                raise fail("unexpected", status=422, message="Choose the clip to copy from.")
            source = get_clip_row(conn, body.clip_id)
            if source["project_id"] != project_id:
                raise fail("unexpected", status=422, message="That clip is in another project.")
            src_doc = _doc(conn, body.clip_id, body.document)
            frag = tpl.extract(src_doc, body.parts)
            frag.assets = {k: v for k, v in src_doc.assets.items() if k in frag.assets}
            if "logo" in body.parts and frag.logo is None:
                frag.logo = _brand_logo(conn, project, src_doc.canvas.width)
        else:  # the brand kit: its logo, and captions in its font and color
            frag = tpl.Fragment()
            first = store.load(conn, rows[0]["id"])[0] if rows else None
            if "logo" in body.parts and first is not None:
                frag.logo = _brand_logo(conn, project, first.canvas.width)
            if "captions" in body.parts and first is not None:
                frag.captions, extra = _brand_captions(conn, project, first)
                frag.assets.update(extra)
        if not frag.parts():
            raise fail("unexpected", status=422, message="There's nothing to apply: the clip or template has none of those parts.")
        targets = [r for r in rows if not (body.source == "clip" and r["id"] == body.clip_id)]
        parts = frag.parts()
        out = ProjectApplyOut(parts=parts, part_labels=[tpl.PART_LABELS[p] for p in parts], clips=len(targets))
        if body.preview:
            for r in targets[:3]:
                doc = store.load(conn, r["id"])[0]
                try:
                    changed = tpl.apply(doc, frag)
                except ValidationError as exc:
                    raise fail("timeline_invalid", status=422, message=_reason(exc))
                at = 0.6 if frag.intro else round(changed.duration * 0.35, 2)
                eid = exports.request(conn, r["id"], "still", changed, params={"t": at})
                out.previews.append(ApplyPreview(clip_id=r["id"], title=r["title"] or f"Clip {r['rank']}", export_id=eid))
            return out
        conn.execute("BEGIN IMMEDIATE")
        try:
            for r in targets:
                doc, version, _ = store.load(conn, r["id"])
                changed = tpl.apply(doc, frag)
                if not tpl.changed_parts(doc, changed):
                    continue
                store.mark(conn, r["id"], doc, "before apply")
                store.save(conn, r["id"], changed, version)
                out.changed.append(r["id"])
            conn.execute("COMMIT")
        except ValidationError as exc:
            conn.execute("ROLLBACK")
            raise fail("timeline_invalid", status=422, message=_reason(exc))
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return out


# --- brand kit -------------------------------------------------------------------------------------------------


class BrandFontOut(Out):
    key: str  # a built-in font id, or shared:<file> for an imported one
    family: str
    builtin: bool
    url: Optional[str] = None  # the font file, for the preview


class BrandLogoOut(Out):
    url: str
    width: int
    height: int
    name: str


class BrandKitOut(Out):
    colors: list[str]
    fonts: list[BrandFontOut]
    logo: Optional[BrandLogoOut] = None


class BrandKitIn(BaseModel):
    colors: list[str] = Field(default_factory=list, max_length=brand.MAX_COLORS)
    fonts: list[str] = Field(default_factory=list, max_length=brand.MAX_FONTS)  # keys from BrandKitOut


class BrandUse(BaseModel):
    project_id: int
    key: str  # "logo", or a font key from BrandKitOut


def _kit_out(kit: brand.BrandKit) -> BrandKitOut:
    out = []
    for f in kit.fonts:
        if f.builtin:
            vf = fonts.VIDEO_FONTS[f.builtin]
            out.append(BrandFontOut(key=f.builtin, family=vf.name, builtin=True))
        elif f.shared:
            out.append(BrandFontOut(key=brand.ref_name(f.shared), family=f.shared.family, builtin=False,
                                    url=f"/api/shared/{f.shared.file}"))
    logo = None
    if kit.logo:
        logo = BrandLogoOut(url=f"/api/shared/{kit.logo.file}", width=kit.logo.width, height=kit.logo.height, name=kit.logo.name)
    return BrandKitOut(colors=kit.colors, fonts=out, logo=logo)


@router.get("/brand-kit", response_model=BrandKitOut)
def get_brand_kit() -> BrandKitOut:
    return _kit_out(brand.load())


@router.put("/brand-kit", response_model=BrandKitOut)
def put_brand_kit(body: BrandKitIn) -> BrandKitOut:
    """Set the colors, and the fonts (built-in ones by id, imported ones by the key the brand kit gave them)."""
    import re

    kit = brand.load()
    colors: list[str] = []
    for c in body.colors:
        if not re.fullmatch(HEX, c):
            raise fail("unexpected", status=422, message=f"{c!r} isn't a color like #FFD60A.")
        if c.upper() not in colors:
            colors.append(c.upper())
    known = {brand.font_key(f): f for f in kit.fonts}
    chosen: list[brand.BrandFont] = []
    for key in body.fonts:
        if key in known:
            chosen.append(known[key])
        elif key in fonts.VIDEO_FONTS:
            chosen.append(brand.BrandFont(builtin=key))
        else:
            raise fail("unexpected", status=422, message="That font isn't in the brand kit. Import it first.")
    kit.colors, kit.fonts = colors, chosen
    return _kit_out(brand.save(kit))


async def _body(request: Request, limit: int, what: str) -> bytes:
    if int(request.headers.get("content-length") or 0) > limit:
        raise fail("too_big", status=413, message=f"The limit for a {what} is {limit // 1024**2} MB.")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise fail("too_big", status=413, message=f"The limit for a {what} is {limit // 1024**2} MB.")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise fail("bad_asset", message=f"The {what} file is empty.")
    return data


@router.post("/brand-kit/font", response_model=BrandKitOut)
async def add_brand_font(request: Request, filename: str = Query(..., max_length=300)) -> BrandKitOut:
    """Import a font (TTF or OTF) into the brand kit (the raw file as the request body)."""
    from backend.api.assets import LIMIT

    data = await _body(request, LIMIT["font"], "font")
    kit = brand.load()
    if len(kit.fonts) >= brand.MAX_FONTS:
        raise fail("unexpected", status=409, message=f"The brand kit holds {brand.MAX_FONTS} fonts. Remove one first.")
    try:
        f = await run_in_threadpool(brand.keep, "font", filename, data)
    except assets.AssetError as exc:
        reason = str(exc)
        raise fail("bad_asset", message=reason[:1].upper() + reason[1:] + ".")
    if all(not (x.shared and x.shared.file == f.file) for x in kit.fonts):
        kit.fonts.append(brand.BrandFont(shared=f))
    return _kit_out(brand.save(kit))


@router.post("/brand-kit/logo", response_model=BrandKitOut)
async def set_brand_logo(request: Request, filename: str = Query(..., max_length=300)) -> BrandKitOut:
    """Set the logo (PNG, JPEG or WebP; a PNG with a see-through background looks best)."""
    from backend.api.assets import LIMIT

    data = await _body(request, LIMIT["image"], "picture")
    try:
        f = await run_in_threadpool(brand.keep, "image", filename, data)
    except assets.AssetError as exc:
        reason = str(exc)
        raise fail("bad_asset", message=reason[:1].upper() + reason[1:] + ".")
    kit = brand.load()
    kit.logo = f
    return _kit_out(brand.save(kit))


@router.delete("/brand-kit/logo", response_model=BrandKitOut)
def remove_brand_logo() -> BrandKitOut:
    kit = brand.load()
    kit.logo = None
    return _kit_out(brand.save(kit))


@router.post("/brand-kit/use")
def use_brand_file(body: BrandUse) -> dict:
    """Import the logo or a brand font into a project, to use there (the same file twice is kept once).
    Answers like POST /assets does."""
    from backend.api.assets import _out

    kit = brand.load()
    if body.key == "logo":
        f = kit.logo
    else:
        f = next((x.shared for x in kit.fonts if x.shared and brand.ref_name(x.shared) == body.key), None)
    if f is None:
        raise fail("unexpected", status=404, message="That isn't in the brand kit any more.")
    with db.db() as conn:
        project = get_project_row(conn, body.project_id)
        try:
            return _out(brand.into_project(conn, project, f)).model_dump()
        except assets.AssetError as exc:
            raise fail("bad_asset", message=str(exc))


@router.get("/shared/{file}")
def shared_file(file: str) -> FileResponse:
    if not brand.FILE_NAME.match(file) or not (brand.folder() / file).is_file():
        raise fail("unexpected", status=404, message="Not found.")
    media = {"png": "image/png", "ttf": "font/ttf", "otf": "font/otf"}[file.rsplit(".", 1)[1]]
    return FileResponse(brand.folder() / file, media_type=media, headers={"Cache-Control": "max-age=31536000, immutable"})
