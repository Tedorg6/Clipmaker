"""Fetch the bundled emoji pictures (Noto Emoji, Apache 2.0) once, for the sticker picker and caption emoji.

Run from the project folder:  uv run python scripts/fetch_emoji.py
It takes about 500 common single-character emoji, in the order below, from the Noto Emoji repository (2D/png/512), shrinks
each to 192 pixels with ffmpeg, and writes backend/assets/emoji/<codepoint>.webp and index.json. Each picture is
kept as lossless or high-quality WebP, whichever is smaller (the whole set stays under 4 MB), always with its
transparency. The app never downloads emoji itself.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "backend" / "assets" / "emoji"
SIZE = 192
LIMIT = 500  # about 500, as agreed: small enough to ship, enough to find the usual ones
URL = "https://raw.githubusercontent.com/googlefonts/noto-emoji/main/2D/png/512/emoji_u{cp}.png"

# Groups in priority order: (group name, ranges of code points).
GROUPS: list[tuple[str, list[tuple[int, int]]]] = [
    ("Faces", [(0x1F600, 0x1F637), (0x1F641, 0x1F644), (0x1F910, 0x1F92F), (0x1F970, 0x1F97A), (0x1F9D0, 0x1F9D0), (0x1FAE0, 0x1FAE8),
               (0x1F608, 0x1F608), (0x1F47B, 0x1F47D), (0x1F480, 0x1F480), (0x1F4A9, 0x1F4A9), (0x1F921, 0x1F921), (0x1F916, 0x1F916)]),
    ("Hands", [(0x1F44A, 0x1F450), (0x1F446, 0x1F449), (0x1F64C, 0x1F64F), (0x1F918, 0x1F91F), (0x1F932, 0x1F933), (0x1F4AA, 0x1F4AA),
               (0x1F590, 0x1F590), (0x1F596, 0x1F596), (0x270A, 0x270D), (0x1FAF0, 0x1FAF8), (0x1F440, 0x1F445), (0x1F9E0, 0x1F9E0)]),
    ("Hearts and symbols", [(0x2764, 0x2764), (0x1F493, 0x1F49F), (0x1F9E1, 0x1F9E1), (0x1F90D, 0x1F90E), (0x1F5A4, 0x1F5A4),
                            (0x1F525, 0x1F525), (0x2728, 0x2728), (0x1F4AF, 0x1F4AF), (0x1F4A5, 0x1F4AB), (0x2705, 0x2705), (0x274C, 0x274C),
                            (0x2753, 0x2755), (0x2757, 0x2757), (0x203C, 0x203C), (0x2049, 0x2049), (0x26A1, 0x26A1), (0x2B50, 0x2B50),
                            (0x1F31F, 0x1F31F), (0x1F4A2, 0x1F4A4), (0x1F6AB, 0x1F6AB), (0x26A0, 0x26A0), (0x1F51D, 0x1F51D), (0x1F195, 0x1F195),
                            (0x1F199, 0x1F199), (0x1F192, 0x1F192), (0x27A1, 0x27A1), (0x2B05, 0x2B07), (0x2195, 0x2199), (0x1F504, 0x1F504),
                            (0x1F534, 0x1F535), (0x1F7E0, 0x1F7EB), (0x2B1B, 0x2B1C), (0x1F536, 0x1F53D)]),
    ("Celebration", [(0x1F381, 0x1F393), (0x1F3C6, 0x1F3C6), (0x1F947, 0x1F94F), (0x1F396, 0x1F397), (0x1F399, 0x1F39B), (0x1F39E, 0x1F3A0),
                     (0x1F380, 0x1F380), (0x1FA85, 0x1FA87)]),
    ("Things", [(0x1F4F1, 0x1F4F2), (0x1F4BB, 0x1F4BB), (0x1F4F7, 0x1F4F9), (0x1F3A5, 0x1F3A5), (0x1F3AC, 0x1F3AC), (0x1F3A4, 0x1F3A4),
                (0x1F3A7, 0x1F3A7), (0x1F3B5, 0x1F3B6), (0x1F4B0, 0x1F4B8), (0x1F4C8, 0x1F4CA), (0x1F4A1, 0x1F4A1), (0x1F4CC, 0x1F4CD),
                (0x1F511, 0x1F514), (0x23F0, 0x23F0), (0x231B, 0x231B), (0x23F3, 0x23F3), (0x1F4DD, 0x1F4DD), (0x1F4DA, 0x1F4DA),
                (0x1F4E2, 0x1F4E3), (0x1F4E6, 0x1F4E6), (0x1F4E7, 0x1F4E7), (0x1F4F8, 0x1F4F8), (0x1F50D, 0x1F50E), (0x1F517, 0x1F517),
                (0x1F6D2, 0x1F6D2), (0x1F48E, 0x1F48E), (0x1F451, 0x1F453), (0x1F45F, 0x1F460), (0x1F455, 0x1F457), (0x1F3AE, 0x1F3AE),
                (0x1F579, 0x1F579), (0x1F3AF, 0x1F3B2), (0x1F9E9, 0x1F9E9), (0x1F52E, 0x1F52E), (0x1F4BE, 0x1F4BF), (0x1F5A5, 0x1F5A5),
                (0x2328, 0x2328), (0x1F5B1, 0x1F5B1), (0x1F4FA, 0x1F4FA), (0x1F4FB, 0x1F4FB), (0x1F50B, 0x1F50C), (0x1F4C5, 0x1F4C6),
                (0x1F4CB, 0x1F4CB), (0x1F4CE, 0x1F4CE), (0x2702, 0x2702), (0x1F58A, 0x1F58D), (0x1F9F2, 0x1F9F2), (0x1F6E0, 0x1F6E0),
                (0x1F527, 0x1F528), (0x2699, 0x2699), (0x1F9EA, 0x1F9EA), (0x1F489, 0x1F48A), (0x1F9FB, 0x1F9FB), (0x1F6BF, 0x1F6BF)]),
    ("Food", [(0x1F32D, 0x1F37F), (0x1F950, 0x1F96F), (0x1F9C0, 0x1F9CB)]),
    ("Animals and nature", [(0x1F400, 0x1F43F), (0x1F980, 0x1F9AE), (0x1F331, 0x1F33F), (0x1F340, 0x1F344), (0x1F300, 0x1F320),
                            (0x2600, 0x2601), (0x26C4, 0x26C5), (0x2614, 0x2614), (0x1F308, 0x1F308), (0x1F30A, 0x1F30A), (0x1F333, 0x1F335)]),
    ("Travel and places", [(0x1F680, 0x1F6A5), (0x1F6B2, 0x1F6B2), (0x1F6F4, 0x1F6FC), (0x2708, 0x2708), (0x1F3E0, 0x1F3F0), (0x1F5FA, 0x1F5FF),
                           (0x26F0, 0x26FA), (0x1F3D4, 0x1F3DF)]),
    ("Activities", [(0x26BD, 0x26BE), (0x1F3C0, 0x1F3D3), (0x1F93C, 0x1F93E), (0x1F94A, 0x1F94B), (0x1F3BE, 0x1F3BF), (0x1F6F9, 0x1F6F9),
                    (0x1F3A8, 0x1F3AB), (0x1F3AD, 0x1F3AD), (0x1F3B7, 0x1F3BC), (0x1F941, 0x1F941), (0x1FA80, 0x1FA84)]),
]


# The most taken from each group, so one big group (food) doesn't crowd out the rest.
CAPS = {"Faces": 105, "Hands": 40, "Hearts and symbols": 75, "Celebration": 30, "Things": 75, "Food": 50,
        "Animals and nature": 60, "Travel and places": 35, "Activities": 30}


# Everyday emoji that are always in the set, before the rest of their group: the ones caption words suggest
# (backend/services/emoji.py KEYWORDS) and a few more people look for first.
EVERYDAY = [0x1F3E0, 0x1F30D, 0x2708, 0x2615, 0x1F375, 0x1F37A, 0x1F377, 0x1F37D, 0x1F373, 0x1F4BC, 0x1F305, 0x1F319,
            0x1F483, 0x1F4DE, 0x1F6D1, 0x2600, 0x1F327, 0x2744, 0x1F476, 0x1F46A, 0x1F527, 0x1F528, 0x1FA7A, 0x1F480,
            0x1F47B, 0x1F30A, 0x26F0, 0x1F976, 0x1F697, 0x1F436, 0x1F431, 0x1F91D, 0x1F3C3, 0x1F3E2, 0x1F3E5, 0x1F48A,
            0x1F4C9, 0x1F4B5, 0x1F4B2, 0x1F911, 0x1F929, 0x1F92B, 0x1F62C, 0x1F607, 0x1F618, 0x1F917, 0x1F912, 0x1F355,
            0x1F354, 0x1F34E, 0x1F333, 0x1F331, 0x1F338, 0x1F382, 0x1F389, 0x1F381, 0x1F3B5, 0x1F3A4, 0x1F3AC, 0x1F4F7,
            0x1F4F1, 0x1F4BB, 0x1F4E7, 0x1F4DA, 0x1F393, 0x270D, 0x1F4DD, 0x1F4C8, 0x1F4C5, 0x1F449, 0x1F3C8, 0x1F3C0,
            0x26BD, 0x1F3AE, 0x1F451, 0x1F48E, 0x1F947, 0x1F511, 0x1F512, 0x1F4A1, 0x1F4A3, 0x1F4A5, 0x2728, 0x1F6AB,
            0x26A0, 0x2B50, 0x1F4AF, 0x1F9E0, 0x1F4B0, 0x1F602, 0x1F92F, 0x1F914, 0x2753, 0x1F62D, 0x1F622, 0x1F620,
            0x1F628, 0x1F631, 0x1F62E, 0x1F60E, 0x1F600, 0x1F60A, 0x1F3C6, 0x1F3AF, 0x1F680, 0x26A1, 0x1F4AA, 0x23F0,
            0x1F634, 0x2764, 0x1F525, 0x1F4A7, 0x1F440, 0x1F442, 0x270B, 0x1F44F, 0x1F64F, 0x1F44C, 0x1F44D, 0x1F44E,
            0x2705, 0x274C, 0x1F605, 0x1F608, 0x1F4E6]
OTHER_GROUPS = {0x1F4BC: "Things", 0x1F483: "Activities", 0x1F4DE: "Things", 0x1F6D1: "Travel and places", 0x1F327: "Animals and nature",
                0x2744: "Animals and nature", 0x1F476: "Faces", 0x1F46A: "Faces", 0x1FA7A: "Things", 0x2615: "Food",
                0x1F91D: "Hands", 0x1F3C3: "Activities"}


def group_of(cp: int) -> str:
    for group, ranges in GROUPS:
        if any(a <= cp <= b for a, b in ranges):
            return group
    return OTHER_GROUPS.get(cp, "Things")


def wanted() -> list[tuple[str, int]]:
    seen: set[int] = set()
    out: list[tuple[str, int]] = []
    taken_in: dict[str, int] = {}
    for cp in EVERYDAY:
        if cp not in seen:
            seen.add(cp)
            g = group_of(cp)
            out.append((g, cp))
            taken_in[g] = taken_in.get(g, 0) + 1
    for group, ranges in GROUPS:
        taken = taken_in.get(group, 0)
        for a, b in ranges:
            for cp in range(a, b + 1):
                if cp in seen or taken >= CAPS[group]:
                    continue
                try:
                    unicodedata.name(chr(cp))
                except ValueError:
                    continue
                seen.add(cp)
                out.append((group, cp))
                taken += 1
    return out


def has_transparency(path: Path) -> bool:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                         check=True, capture_output=True).stdout
    return any(a == 0 for a in raw[3::4])


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    index: list[dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        for group, cp in wanted():
            if len(index) >= LIMIT:
                break
            hexcp = f"{cp:x}"
            dest = OUT / f"{hexcp}.webp"
            if dest.exists():  # made by an earlier run
                index.append({"cp": hexcp, "char": chr(cp), "name": unicodedata.name(chr(cp)).lower(), "group": group})
                continue
            raw = Path(tmp) / f"{hexcp}.png"
            try:
                with urllib.request.urlopen(URL.format(cp=hexcp), timeout=30) as r:
                    raw.write_bytes(r.read())
            except urllib.error.HTTPError:
                continue
            # The originals are palette PNGs; going through rgba first keeps their transparency.
            scale = ["-vf", f"format=rgba,scale={SIZE}:{SIZE}:flags=lanczos"]
            lossless, lossy = Path(tmp) / "a.webp", Path(tmp) / "b.webp"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), *scale, "-pix_fmt", "bgra", "-c:v", "libwebp",
                            "-lossless", "1", "-compression_level", "6", str(lossless)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), *scale, "-pix_fmt", "yuva420p", "-c:v", "libwebp",
                            "-quality", "92", str(lossy)], check=True)
            best = min((lossless, lossy), key=lambda f: f.stat().st_size)
            if not has_transparency(best):
                raise SystemExit(f"{hexcp}: the picture lost its transparency")
            dest.write_bytes(best.read_bytes())
            index.append({"cp": hexcp, "char": chr(cp), "name": unicodedata.name(chr(cp)).lower(), "group": group})
            print(len(index), hexcp, index[-1]["name"])
    keep = {f"{e['cp']}.webp" for e in index}
    for old in OUT.glob("*.webp"):
        if old.name not in keep:
            old.unlink()
    # Picker order: by group, then the everyday ones first.
    order = {g: n for n, (g, _) in enumerate(GROUPS)}
    index.sort(key=lambda e: order.get(e["group"], 99))
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
