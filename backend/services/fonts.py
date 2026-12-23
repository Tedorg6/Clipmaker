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


@dataclass
class FontChoice:
    family: str
    file: str
    bold: bool

    @property
    def path(self) -> Path:
        return config.FONTS_DIR / self.file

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


@dataclass
class _Metrics:
    units_per_em: int
    advances: list[int]
    cmap: dict[int, int] = field(default_factory=dict)
    default_advance: int = 0
    # libass sizes text so that winAscent + winDescent equals the font size, not the em.
    em_scale: float = 1.0
    ascent_share: float = 0.8  # winAscent / (winAscent + winDescent): where the baseline sits in a line

    def width(self, text: str, size: float) -> float:
        total = 0
        for ch in text:
            gid = self.cmap.get(ord(ch))
            if gid is None:
                total += self.default_advance
            else:
                total += self.advances[min(gid, len(self.advances) - 1)]
        return total * size * self.em_scale / self.units_per_em


_cache: dict[str, _Metrics] = {}
_lock = threading.Lock()


def _read_metrics(path: Path) -> _Metrics:
    data = path.read_bytes()
    num_tables = struct.unpack(">H", data[4:6])[0]
    tables: dict[str, tuple[int, int]] = {}
    for i in range(num_tables):
        tag, _, offset, length = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
        tables[tag.decode("latin-1")] = (offset, length)
    head = tables["head"][0]
    units_per_em = struct.unpack(">H", data[head + 18: head + 20])[0]
    hhea = tables["hhea"][0]
    num_hmetrics = struct.unpack(">H", data[hhea + 34: hhea + 36])[0]
    hmtx = tables["hmtx"][0]
    advances = [struct.unpack(">H", data[hmtx + 4 * i: hmtx + 4 * i + 2])[0] for i in range(num_hmetrics)]
    cmap = _read_cmap(data, tables["cmap"][0])
    em_scale = 1.0
    ascent_share = 0.8
    if "OS/2" in tables:
        os2 = tables["OS/2"][0]
        win_ascent, win_descent = struct.unpack(">HH", data[os2 + 74: os2 + 78])
        if win_ascent + win_descent > 0:
            em_scale = units_per_em / (win_ascent + win_descent)
            ascent_share = win_ascent / (win_ascent + win_descent)
    space = cmap.get(0x20)
    m_gid = cmap.get(ord("M"), cmap.get(0x4E00))
    default = advances[min(m_gid, len(advances) - 1)] if m_gid is not None else units_per_em
    if space is None:
        cmap[0x20] = 0
    return _Metrics(units_per_em, advances, cmap, default, em_scale, ascent_share)


def _read_cmap(data: bytes, base: int) -> dict[int, int]:
    n = struct.unpack(">H", data[base + 2: base + 4])[0]
    subtables = []
    for i in range(n):
        platform, encoding, offset = struct.unpack(">HHI", data[base + 4 + 8 * i: base + 12 + 8 * i])
        fmt = struct.unpack(">H", data[base + offset: base + offset + 2])[0]
        subtables.append((platform, encoding, fmt, base + offset))
    # Prefer the full-Unicode table (format 12), then the BMP table (format 4).
    for wanted in (12, 4):
        for platform, encoding, fmt, off in subtables:
            if fmt == wanted and platform in (0, 3):
                return _cmap12(data, off) if fmt == 12 else _cmap4(data, off)
    return {}


def _cmap4(data: bytes, off: int) -> dict[int, int]:
    seg_x2 = struct.unpack(">H", data[off + 6: off + 8])[0]
    segs = seg_x2 // 2
    ends_off = off + 14
    starts_off = ends_off + seg_x2 + 2
    deltas_off = starts_off + seg_x2
    ranges_off = deltas_off + seg_x2
    result: dict[int, int] = {}
    for s in range(segs):
        end = struct.unpack(">H", data[ends_off + 2 * s: ends_off + 2 * s + 2])[0]
        start = struct.unpack(">H", data[starts_off + 2 * s: starts_off + 2 * s + 2])[0]
        delta = struct.unpack(">h", data[deltas_off + 2 * s: deltas_off + 2 * s + 2])[0]
        range_offset = struct.unpack(">H", data[ranges_off + 2 * s: ranges_off + 2 * s + 2])[0]
        if start == 0xFFFF:
            continue
        for cp in range(start, end + 1):
            if range_offset == 0:
                gid = (cp + delta) & 0xFFFF
            else:
                addr = ranges_off + 2 * s + range_offset + 2 * (cp - start)
                gid = struct.unpack(">H", data[addr: addr + 2])[0]
                if gid:
                    gid = (gid + delta) & 0xFFFF
            if gid:
                result[cp] = gid
    return result


def _cmap12(data: bytes, off: int) -> dict[int, int]:
    groups = struct.unpack(">I", data[off + 12: off + 16])[0]
    result: dict[int, int] = {}
    for g in range(groups):
        start, end, gid = struct.unpack(">III", data[off + 16 + 12 * g: off + 28 + 12 * g])
        for i, cp in enumerate(range(start, end + 1)):
            result[cp] = gid + i
    return result


def metrics(font: FontChoice) -> _Metrics:
    with _lock:
        m = _cache.get(font.file)
        if m is None:
            m = _read_metrics(font.path)
            _cache[font.file] = m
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
