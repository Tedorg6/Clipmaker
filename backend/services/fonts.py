"""Caption fonts: which bundled font to use for a text, and how wide a text is in it.

Widths come from the font file itself (cmap + hmtx tables), so line breaks match what the renderer
draws. Kerning and complex shaping are ignored; callers keep a small safety margin.
"""

from __future__ import annotations

import struct
import threading
from dataclasses import dataclass, field
from pathlib import Path

from backend import config

# preset family name (as the font file declares it), file, bold flag for ASS
LATIN_FONTS: dict[str, tuple[str, str, bool]] = {
    "bold": ("Montserrat Black", "Montserrat-Black.ttf", False),
    "pop": ("Montserrat ExtraBold", "Montserrat-ExtraBold.ttf", False),
    "karaoke": ("Montserrat Black", "Montserrat-Black.ttf", False),
    "typewriter": ("Montserrat ExtraBold", "Montserrat-ExtraBold.ttf", False),
    "box": ("Inter", "Inter-Bold.ttf", True),
    "clean": ("Inter", "Inter-Bold.ttf", True),
    "minimal": ("Inter Medium", "Inter-Medium.ttf", False),
    "none": ("Inter", "Inter-Bold.ttf", True),
}

# (first code point, last code point, family, file)
SCRIPT_FONTS: list[tuple[int, int, str, str]] = [
    (0x0590, 0x05FF, "Noto Sans Hebrew", "NotoSansHebrew-Bold.ttf"),
    (0x0600, 0x06FF, "Noto Sans Arabic", "NotoSansArabic-Bold.ttf"),
    (0x0750, 0x077F, "Noto Sans Arabic", "NotoSansArabic-Bold.ttf"),
    (0x0900, 0x097F, "Noto Sans Devanagari", "NotoSansDevanagari-Bold.ttf"),
    (0x0E00, 0x0E7F, "Noto Sans Thai", "NotoSansThai-Bold.ttf"),
    (0x3040, 0x30FF, "Noto Sans JP", "NotoSansJP-Bold.ttf"),
    (0x1100, 0x11FF, "Noto Sans KR", "NotoSansKR-Bold.ttf"),
    (0xAC00, 0xD7AF, "Noto Sans KR", "NotoSansKR-Bold.ttf"),
    (0x4E00, 0x9FFF, "Noto Sans SC", "NotoSansSC-Bold.ttf"),
    (0x3400, 0x4DBF, "Noto Sans SC", "NotoSansSC-Bold.ttf"),
]

RTL_FAMILIES = {"Noto Sans Hebrew", "Noto Sans Arabic"}


@dataclass(frozen=True)
class VideoFont:
    """A font for text on the video (separate from the interface fonts). All are OFL or Apache 2.0, with
    their licence files in assets/licenses. `family` is the name libass looks the file up by."""

    id: str
    name: str  # shown in the font picker
    file: str
    family: str
    bold: bool = False


VIDEO_FONTS: dict[str, VideoFont] = {f.id: f for f in [
    VideoFont("anton", "Anton", "Anton-Regular.ttf", "Anton"),
    VideoFont("archivo-black", "Archivo Black", "ArchivoBlack-Regular.ttf", "Archivo Black"),
    VideoFont("bricolage", "Bricolage Grotesque", "BricolageGrotesque-ExtraBold.ttf", "Bricolage Grotesque ExtraBold"),
    VideoFont("montserrat-black", "Montserrat Black", "Montserrat-Black.ttf", "Montserrat Black"),
    VideoFont("montserrat", "Montserrat", "Montserrat-ExtraBold.ttf", "Montserrat ExtraBold"),
    VideoFont("inter", "Inter", "Inter-Bold.ttf", "Inter", bold=True),
    VideoFont("inter-medium", "Inter Medium", "Inter-Medium.ttf", "Inter Medium"),
    VideoFont("permanent-marker", "Permanent Marker", "PermanentMarker-Regular.ttf", "Permanent Marker"),
    VideoFont("dm-serif", "DM Serif Display", "DMSerifDisplay-Regular.ttf", "DM Serif Display"),
]}


def script_font(text: str) -> "FontChoice | None":
    """The Noto font for text that is mostly in a non-Latin script (the same rule as captions), else None."""
    choice = choose("bold", text)
    return choice if choice.family not in {f[0] for f in LATIN_FONTS.values()} else None


@dataclass
class FontChoice:
    family: str
    file: str
    bold: bool
    folder: Path | None = None  # an imported font's folder; empty: the bundled fonts

    @property
    def path(self) -> Path:
        return (self.folder or config.FONTS_DIR) / self.file

    @property
    def rtl(self) -> bool:
        return self.family in RTL_FAMILIES


def choose(preset: str, text: str) -> FontChoice:
    """Pick the font for a caption: the preset's font, or a Noto font if the text is in another script."""
    counts: dict[tuple[str, str], int] = {}
    for ch in text:
        cp = ord(ch)
        for lo, hi, family, file in SCRIPT_FONTS:
            if lo <= cp <= hi:
                counts[(family, file)] = counts.get((family, file), 0) + 1
                break
    if counts:
        (family, file), n = max(counts.items(), key=lambda kv: kv[1])
        # Japanese text mixes kana with Chinese characters: prefer JP if any kana is present.
        if family == "Noto Sans SC" and any(0x3040 <= ord(c) <= 0x30FF for c in text):
            family, file = "Noto Sans JP", "NotoSansJP-Bold.ttf"
        letters = sum(1 for c in text if c.isalpha())
        if n >= max(1, letters * 0.3):
            return FontChoice(family, file, True)
    family, file, bold = LATIN_FONTS.get(preset, LATIN_FONTS["bold"])
    return FontChoice(family, file, bold)


class FontError(ValueError):
    """A font file that can't be used, with the reason in plain words."""


@dataclass
class _Metrics:
    units_per_em: int
    advances: list[int]
    cmap: dict[int, int] = field(default_factory=dict)
    default_advance: int = 0
    # libass sizes text so that winAscent + winDescent equals the font size, not the em.
    em_scale: float = 1.0
    ascent_share: float = 0.8  # winAscent / (winAscent + winDescent): where the baseline sits in a line
    family: str = ""  # name ID 1, as libass matches it
    full_name: str = ""  # name ID 4
    weight: int = 400  # OS/2 usWeightClass

    def advance(self, ch: str) -> int:
        gid = self.cmap.get(ord(ch))
        if gid is None:
            return self.default_advance
        return self.advances[min(gid, len(self.advances) - 1)]

    def width(self, text: str, size: float) -> float:
        return sum(self.advance(ch) for ch in text) * size * self.em_scale / self.units_per_em


_cache: dict[str, _Metrics] = {}
_lock = threading.Lock()

MAX_FONT_BYTES = 30 * 1024 * 1024
MAX_TABLES = 64
MAX_CMAP_SEGMENTS = 8192
MAX_MAPPED = 200_000  # code points; real fonts map far fewer


class _Data:
    """Bounds-checked reads: a broken or hostile file raises FontError, never reads past the end."""

    def __init__(self, data: bytes):
        self.data = data

    def take(self, fmt: str, off: int):
        size = struct.calcsize(fmt)
        if off < 0 or off + size > len(self.data):
            raise FontError("the font file is cut short or damaged")
        return struct.unpack_from(fmt, self.data, off)

    def u16(self, off: int) -> int:
        return self.take(">H", off)[0]

    def u32(self, off: int) -> int:
        return self.take(">I", off)[0]

    def raw(self, off: int, length: int) -> bytes:
        if off < 0 or length < 0 or off + length > len(self.data):
            raise FontError("the font file is cut short or damaged")
        return self.data[off: off + length]


def parse_font(data: bytes) -> _Metrics:
    """Read what ClipMaker needs from a TrueType or OpenType font, checking every offset on the way."""
    if len(data) > MAX_FONT_BYTES:
        raise FontError("the font file is too big (the limit is 30 MB)")
    d = _Data(data)
    if len(data) < 12:
        raise FontError("this isn't a font file")
    tag = d.raw(0, 4)
    if tag == b"ttcf":
        raise FontError("font collections (.ttc) aren't supported: add one font file (.ttf or .otf)")
    if tag in (b"wOFF", b"wOF2"):
        raise FontError("web fonts (.woff) aren't supported: add the .ttf or .otf file")
    if tag not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
        raise FontError("this isn't a font file")
    num_tables = d.u16(4)
    if not 1 <= num_tables <= MAX_TABLES:
        raise FontError("the font file is damaged")
    tables: dict[str, tuple[int, int]] = {}
    for i in range(num_tables):
        tag_b, _, offset, length = d.take(">4sIII", 12 + 16 * i)
        d.raw(offset, length)  # the table must be inside the file
        tables[tag_b.decode("latin-1")] = (offset, length)
    for need in ("head", "hhea", "hmtx", "cmap", "name"):
        if need not in tables:
            raise FontError(f"the font file has no {need!r} table, so it can't be used")
    head = tables["head"][0]
    units_per_em = d.u16(head + 18)
    if not 16 <= units_per_em <= 16384:
        raise FontError("the font file is damaged")
    num_hmetrics = d.u16(tables["hhea"][0] + 34)
    hmtx, hmtx_len = tables["hmtx"]
    if num_hmetrics < 1 or 4 * num_hmetrics > hmtx_len:
        raise FontError("the font file is damaged")
    advances = [d.u16(hmtx + 4 * i) for i in range(num_hmetrics)]
    cmap = _read_cmap(d, tables["cmap"][0])
    if not cmap:
        raise FontError("the font has no characters ClipMaker can use")
    em_scale = 1.0
    ascent_share = 0.8
    weight = 400
    if "OS/2" in tables and tables["OS/2"][1] >= 78:
        os2 = tables["OS/2"][0]
        weight = d.u16(os2 + 4)
        win_ascent, win_descent = d.take(">HH", os2 + 74)
        if win_ascent + win_descent > 0:
            em_scale = units_per_em / (win_ascent + win_descent)
            ascent_share = win_ascent / (win_ascent + win_descent)
    space = cmap.get(0x20)
    m_gid = cmap.get(ord("M"), cmap.get(0x4E00))
    default = advances[min(m_gid, len(advances) - 1)] if m_gid is not None else units_per_em
    if space is None:
        cmap[0x20] = 0
    names = _read_names(d, *tables["name"])
    family = names.get(1, "")
    if not family:
        raise FontError("the font has no name, so it can't be used")
    return _Metrics(units_per_em, advances, cmap, default, em_scale, ascent_share, family, names.get(4, family), weight)


def _read_metrics(path: Path) -> _Metrics:
    return parse_font(path.read_bytes())


def _read_names(d: _Data, base: int, length: int) -> dict[int, str]:
    """Family (1), style (2) and full (4) names, preferring the Windows English ones, as libass does."""
    count, string_off = d.u16(base + 2), d.u16(base + 4)
    if count > 2048:
        raise FontError("the font file is damaged")
    best: dict[int, tuple[int, str]] = {}
    for i in range(count):
        platform, encoding, language, name_id, n_len, n_off = d.take(">HHHHHH", base + 6 + 12 * i)
        if name_id not in (1, 2, 4):
            continue
        raw = d.raw(base + string_off + n_off, n_len)
        if platform == 3 and encoding in (0, 1, 10):
            rank = 0 if language == 0x409 else 1
            text = raw.decode("utf-16-be", errors="replace")
        elif platform == 0:
            rank, text = 2, raw.decode("utf-16-be", errors="replace")
        elif platform == 1 and encoding == 0:
            rank, text = 3, raw.decode("mac_roman", errors="replace")
        else:
            continue
        text = "".join(c for c in text if c.isprintable()).strip()[:100]
        if text and (name_id not in best or rank < best[name_id][0]):
            best[name_id] = (rank, text)
    return {k: v for k, (_, v) in best.items()}


def _read_cmap(d: _Data, base: int) -> dict[int, int]:
    n = d.u16(base + 2)
    if n > 64:
        raise FontError("the font file is damaged")
    subtables = []
    for i in range(n):
        platform, encoding, offset = d.take(">HHI", base + 4 + 8 * i)
        fmt = d.u16(base + offset)
        subtables.append((platform, encoding, fmt, base + offset))
    # Prefer the full-Unicode table (format 12), then the BMP table (format 4).
    for wanted in (12, 4):
        for platform, encoding, fmt, off in subtables:
            if fmt == wanted and platform in (0, 3):
                return _cmap12(d, off) if fmt == 12 else _cmap4(d, off)
    return {}


def _cmap4(d: _Data, off: int) -> dict[int, int]:
    seg_x2 = d.u16(off + 6)
    segs = seg_x2 // 2
    if segs > MAX_CMAP_SEGMENTS:
        raise FontError("the font file is damaged")
    ends_off = off + 14
    starts_off = ends_off + seg_x2 + 2
    deltas_off = starts_off + seg_x2
    ranges_off = deltas_off + seg_x2
    result: dict[int, int] = {}
    for s in range(segs):
        end = d.u16(ends_off + 2 * s)
        start = d.u16(starts_off + 2 * s)
        delta = d.take(">h", deltas_off + 2 * s)[0]
        range_offset = d.u16(ranges_off + 2 * s)
        if start == 0xFFFF or end < start:
            continue
        for cp in range(start, end + 1):
            if range_offset == 0:
                gid = (cp + delta) & 0xFFFF
            else:
                gid = d.u16(ranges_off + 2 * s + range_offset + 2 * (cp - start))
                if gid:
                    gid = (gid + delta) & 0xFFFF
            if gid:
                result[cp] = gid
    return result


def _cmap12(d: _Data, off: int) -> dict[int, int]:
    groups = d.u32(off + 12)
    if groups > MAX_MAPPED:
        raise FontError("the font file is damaged")
    result: dict[int, int] = {}
    for g in range(groups):
        start, end, gid = d.take(">III", off + 16 + 12 * g)
        if end < start or end > 0x10FFFF:
            raise FontError("the font file is damaged")
        if len(result) + (end - start + 1) > MAX_MAPPED:
            raise FontError("the font maps too many characters to be read safely")
        for i, cp in enumerate(range(start, end + 1)):
            result[cp] = gid + i
    return result


def metrics(font: FontChoice) -> _Metrics:
    key = str(font.path)
    with _lock:
        m = _cache.get(key)
        if m is None:
            m = _read_metrics(font.path)
            _cache[key] = m
        return m


def text_width(font: FontChoice, text: str, size: float) -> float:
    """Width in pixels of `text` at ASS font size `size`, with a 4% safety margin."""
    return metrics(font).width(text, size) * 1.04


def em_scale(font: FontChoice) -> float:
    """CSS font-size = ASS font size x this, so the browser preview matches the render."""
    return metrics(font).em_scale


def ascent_share(font: FontChoice) -> float:
    """Where the baseline sits in a caption line (0 top .. 1 bottom), as libass places it."""
    return metrics(font).ascent_share
