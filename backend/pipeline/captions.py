"""Stage 7: captions. Lays out word-by-word captions once, then writes them as ASS (burned into the
video) and SRT (a separate file). The editor preview asks for the same layout, so it matches the render.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend import config
from backend.models import CaptionGroup, CaptionLabel, CaptionLayout, CaptionLine, CaptionLook, CaptionStyle, Transcript, Word
from backend.services import fonts


@dataclass(frozen=True)
class Preset:
    em_px: float  # size of the letters (em) in pixels at 1080 px short side
    max_words: int
    max_lines: int
    outline: float
    shadow: float
    border_style: int = 1  # 1 outline + shadow, 3 opaque box
    pop_scale: int = 100  # % size of the word being spoken
    strip_punct: bool = True
    mode: str = "highlight"  # highlight: the spoken word changes colour; karaoke: it fills as it's spoken;
    #                          typewriter: words appear as they're spoken


PRESETS: dict[str, Preset] = {
    "bold": Preset(em_px=82, max_words=3, max_lines=1, outline=7, shadow=3, pop_scale=100),
    "pop": Preset(em_px=86, max_words=2, max_lines=1, outline=6, shadow=0, pop_scale=115),
    "box": Preset(em_px=50, max_words=7, max_lines=2, outline=14, shadow=0, border_style=3),
    "clean": Preset(em_px=50, max_words=8, max_lines=2, outline=3, shadow=2, strip_punct=False),
    "karaoke": Preset(em_px=64, max_words=5, max_lines=2, outline=6, shadow=2, mode="karaoke"),
    "typewriter": Preset(em_px=58, max_words=6, max_lines=2, outline=5, shadow=2, mode="typewriter"),
    "minimal": Preset(em_px=42, max_words=10, max_lines=2, outline=3, shadow=2, strip_punct=False),
    "none": Preset(em_px=50, max_words=8, max_lines=2, outline=3, shadow=2, strip_punct=False),
}

SENTENCE_END = re.compile(r"[.!?。！？…]$")
GROUP_PAUSE = 0.5  # a silence this long starts a new caption
HOLD_AFTER = 0.5  # keep a caption on screen this long after its last word, unless the next one starts
MIN_SHOW = 0.25
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def default_style(preset: str) -> CaptionStyle:
    """The look a new clip gets for a caption preset."""
    return CaptionStyle(preset=preset, uppercase=preset in ("bold", "pop"))  # type: ignore[arg-type]


def clip_words(transcript: Transcript, start: float, end: float) -> list[tuple[int, Word]]:
    """Words whose middle falls inside the clip, with their index in the transcript."""
    out = []
    for i, w in enumerate(transcript.words):
        mid = (w.start + w.end) / 2
        if start <= mid <= end:
            out.append((i, w))
        elif w.start > end:
            break
    return out


def display_text(raw: str, style: CaptionStyle) -> str:
    text = raw.strip()
    if PRESETS.get(style.preset, PRESETS["bold"]).strip_punct:
        text = text.rstrip(",.;:、，。")
        text = text.lstrip("\"'“‘«(").rstrip("\"'”’»)") or text
    if style.uppercase:
        text = text.upper()
    return text


def _areas(w: int, h: int, style: CaptionStyle) -> tuple[int, int, int, int]:
    """Left margin, right margin, vertical margin and ASS alignment for a frame size."""
    tall = h > w * 1.5
    margin_l = round(w * 0.07)
    margin_r = round(w * (config.SAFE_RIGHT if tall else 0.07))
    if style.y is not None:  # dragged on the preview: the bottom edge sits there
        return margin_l, margin_r, round(h * (1 - style.y)), 2
    if style.position == "high":
        return margin_l, margin_r, round(h * config.SAFE_TOP) + 10, 8
    if style.position == "middle":
        return margin_l, margin_r, 0, 5
    return margin_l, margin_r, round(h * (config.SAFE_BOTTOM if tall else 0.08)) + 10, 2


def look(style: CaptionStyle, w: int, h: int) -> CaptionLook:
    """Outline, shadow, box and highlight mode: the preset's, changed by the editor's own choices."""
    preset = PRESETS.get(style.preset, PRESETS["bold"])
    scale = min(w, h) / 1080
    boxed = preset.border_style == 3 or style.background is not None
    outline = preset.outline if style.outline is None else style.outline
    return CaptionLook(
        mode=preset.mode,  # type: ignore[arg-type]
        outline=round(outline * scale, 2), outline_color=style.outline_color if HEX.match(style.outline_color) else "#000000",
        shadow=0.0 if boxed else round(preset.shadow * scale, 2), box=boxed,
        box_color=style.background if style.background and HEX.match(style.background) else "#000000",
        box_opacity=style.background_opacity if style.background else 0.75, pop=preset.pop_scale,
    )


def layout(
    transcript: Transcript,
    start: float,
    end: float,
    w: int,
    h: int,
    style: CaptionStyle,
    edits: dict[str, str] | None = None,
    breaks: set[int] | None = None,
    joins: set[int] | None = None,
    font: fonts.FontChoice | None = None,
) -> CaptionLayout:
    """Split the clip's words into caption groups that fit the frame, with their timings.

    `breaks` are word indexes that always start a new caption and `joins` ones that never do (unless the
    caption would not fit). `font` replaces the preset's font for text in Latin script."""
    edits = edits or {}
    breaks = breaks or set()
    joins = joins or set()
    preset = PRESETS.get(style.preset, PRESETS["bold"])
    max_words = style.words_per_group or preset.max_words
    words = clip_words(transcript, start, end)
    texts: dict[str, str] = {}
    shown: list[tuple[int, Word]] = []
    for i, word in words:
        raw = edits.get(str(i), word.text)
        text = display_text(raw, style)
        if text:
            texts[str(i)] = text
            shown.append((i, word))

    sample = " ".join(texts.values()) or "A"
    chosen = fonts.choose(style.preset, sample)
    if font is not None and fonts.script_font(sample) is None:
        chosen = font
    font = chosen
    em_scale = fonts.em_scale(font)
    scale = min(w, h) / 1080
    base_size = max(8, round(preset.em_px * style.size * scale / em_scale))
    margin_l, margin_r, margin_v, alignment = _areas(w, h, style)
    max_width = (w - margin_l - margin_r) * (100 / preset.pop_scale)
    lk = look(style, w, h)
    if lk.box:
        max_width -= 2 * lk.outline
    joiner = "" if transcript.language in ("ja", "zh", "th", "lo", "my", "km") else " "

    def width(text: str, size: int) -> float:
        return fonts.text_width(font, text, size)

    groups: list[CaptionGroup] = []
    current: list[list[int]] = [[]]  # lines of word indexes
    current_words: list[tuple[int, Word]] = []

    def flush() -> None:
        nonlocal current, current_words
        if current_words:
            groups.append(_make_group(current, current_words, start, base_size, width, max_width, texts, joiner))
        current, current_words = [[]], []

    for n, (i, word) in enumerate(shown):
        if current_words:
            prev_i, prev = current_words[-1]
            ends_sentence = bool(SENTENCE_END.search(edits.get(str(prev_i), prev.text).strip()))
            natural = len(current_words) >= max_words or ends_sentence or word.start - prev.end >= GROUP_PAUSE
            new_voice = word.speaker is not None and prev.speaker is not None and word.speaker != prev.speaker
            if i in breaks or new_voice or (natural and i not in joins):
                flush()
        line = current[-1]
        candidate = joiner.join(texts[str(k)] for k in [*line, i])
        if line and width(candidate, base_size) > max_width:
            if len(current) < preset.max_lines:
                current.append([i])
            else:
                flush()
                current[-1].append(i)
        else:
            line.append(i)
        current_words.append((i, word))
    flush()

    # Timing: no gaps that flash, no overlaps, nothing past the end of the clip.
    duration = end - start
    for k, g in enumerate(groups):
        nxt = groups[k + 1].start if k + 1 < len(groups) else duration
        g.end = round(min(g.end + HOLD_AFTER, nxt, duration), 3)
        if g.end - g.start < MIN_SHOW:
            g.end = round(min(g.start + MIN_SHOW, nxt if nxt > g.start else g.start + MIN_SHOW, duration), 3)
    groups = [g for g in groups if g.end > g.start]
    if style.speaker_names and len(transcript.speakers) > 1:
        _name_labels(groups, transcript, w, h, margin_l, margin_r, margin_v, alignment)

    return CaptionLayout(
        width=w, height=h, font_family=font.family, font_file=font.file, font_bold=font.bold, font_size=base_size,
        em_scale=round(em_scale, 4),
        ascent=round(fonts.ascent_share(font), 4),
        margin_v=margin_v, margin_l=margin_l, margin_r=margin_r, alignment=alignment, rtl=font.rtl,
        groups=groups, texts=texts, look=lk,
    )


NAME_SIZE = 0.5  # a speaker's name is this size of the caption's letters


def _name_labels(groups: list[CaptionGroup], transcript: Transcript, w: int, h: int, margin_l: int, margin_r: int,
                 margin_v: int, alignment: int) -> None:
    """The speaker's name just above each caption they say, in their colour."""
    by_id = {sp.id: sp for sp in transcript.speakers}
    cx = (margin_l + (w - margin_r)) / 2
    for g in groups:
        sp = by_id.get(g.speaker) if g.speaker is not None else None
        if sp is None:
            continue
        lines = len(g.lines)
        if alignment == 8:
            top = margin_v
        elif alignment == 5:
            top = h / 2 - lines * g.font_size / 2
        else:
            top = h - margin_v - lines * g.font_size
        size = max(8, round(g.font_size * NAME_SIZE))
        g.label = CaptionLabel(text=sp.label, color=sp.color, x=round(cx, 2), y=round(top - 0.12 * g.font_size, 2), size=size)


def _make_group(lines, group_words, clip_start, base_size, width, max_width, texts, joiner) -> CaptionGroup:
    size = base_size
    widest = max(width(joiner.join(texts[str(i)] for i in line), base_size) for line in lines)
    if widest > max_width:  # one very long word: shrink this caption to fit
        size = max(8, int(base_size * max_width / widest))
    first, last = group_words[0][1], group_words[-1][1]
    times = []
    for i, w in group_words:
        times.append((i, round(max(0.0, w.start - clip_start), 3), round(max(0.0, w.end - clip_start), 3)))
    voices = [w.speaker for _, w in group_words if w.speaker is not None]
    return CaptionGroup(
        start=round(max(0.0, first.start - clip_start), 3),
        end=round(max(0.0, last.end - clip_start), 3),
        lines=[CaptionLine(words=line) for line in lines if line],
        word_times=times,
        font_size=size,
        speaker=max(set(voices), key=voices.count) if voices else None,
    )


# --- ASS (burned-in captions) -----------------------------------------------------------------

def _ass_color(hex_color: str, fallback: str, alpha: int = 0) -> str:
    c = hex_color if HEX.match(hex_color or "") else fallback
    r, g, b = c[1:3], c[3:5], c[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_time(t: float) -> str:
    cs = max(0, round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_escape(text: str) -> str:
    """Transcript text is untrusted: it must never be read as ASS override tags."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(lay: CaptionLayout, style: CaptionStyle) -> str:
    lk = lay.look
    primary = _ass_color(style.text_color, "#FFFFFF")
    highlight = _ass_color(style.highlight_color, "#FFD60A")
    key_colour = _ass_color(style.keyword_color, "#4ADE80")
    keys = set(lay.keywords)
    outline_colour = _ass_color(lk.outline_color, "#000000")
    box_colour = _ass_color(lk.box_color, "#000000", alpha=round(255 * (1 - lk.box_opacity)))
    shadow_colour = "&H80000000"
    b = -1 if lay.font_bold else 0
    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {lay.width}",
        f"PlayResY: {lay.height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "Kerning: yes",  # libass leaves kerning out unless asked; the preview (a browser canvas) kerns
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding",
    ]
    where = f"{lay.alignment},{lay.margin_l},{lay.margin_r},{lay.margin_v},1"
    if lk.box:
        # The box goes on its own layer, drawn once per caption from the plain text. Drawing it with the
        # words (which change colour one by one) would box each piece separately, and the boxes would
        # overlap into darker patches.
        header.append(f"Style: Main,{lay.font_family},{lay.font_size},{primary},{primary},&H00000000,&H00000000,{b},0,0,0,"
                      f"100,100,0,0,1,0,0,{where}")
        header.append(f"Style: Box,{lay.font_family},{lay.font_size},&HFF000000,&HFF000000,{box_colour},{box_colour},{b},0,0,0,"
                      f"100,100,0,0,3,{lk.outline:.1f},0,{where}")
    else:
        header.append(f"Style: Main,{lay.font_family},{lay.font_size},{primary},{primary},{outline_colour},{shadow_colour},{b},0,0,0,"
                      f"100,100,0,0,1,{lk.outline:.1f},{lk.shadow:.1f},{where}")
    if any(g.label for g in lay.groups):
        name_outline = max(2.0, lk.outline * 0.6) if not lk.box else 3.0
        header.append(f"Style: Name,{lay.font_family},{max(8, round(lay.font_size * NAME_SIZE))},{primary},{primary},"
                      f"{outline_colour if not lk.box else '&H00000000'},&H00000000,-1,0,0,0,100,100,0,0,1,{name_outline:.1f},0,"
                      f"2,0,0,0,1")
    header += [
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events: list[str] = []
    joiner = " " if not lay.font_family.startswith(("Noto Sans JP", "Noto Sans SC", "Noto Sans Thai")) else ""
    for g in lay.groups:
        prefix = "" if g.font_size == lay.font_size else f"{{\\fs{g.font_size}}}"
        times = g.word_times
        if g.label is not None:
            lb = g.label
            events.append(f"Dialogue: 2,{_ass_time(g.start)},{_ass_time(g.end)},Name,,0,0,0,,"
                          f"{{\\an2\\pos({lb.x:.1f},{lb.y:.1f})\\fs{lb.size}\\1c{_ass_color(lb.color, '#FFFFFF')}}}"
                          f"{_ass_escape(lb.text)}")
        if lk.box:
            plain = "\\N".join(joiner.join(_ass_escape(lay.texts[str(i)]) for i in line.words) for line in g.lines)
            events.append(f"Dialogue: 0,{_ass_time(g.start)},{_ass_time(g.end)},Box,,0,0,0,,{prefix}{plain}")
        if lk.mode == "karaoke":
            text = _karaoke_text(g, lay.texts, joiner, keys, key_colour, primary)
            events.append(f"Dialogue: 1,{_ass_time(g.start)},{_ass_time(g.end)},Main,,0,0,0,,"
                          f"{{\\1c{highlight}\\2c{primary}}}{prefix}{text}")
            continue
        for k, (word_index, w_start, _w_end) in enumerate(times):
            seg_start = g.start if k == 0 else w_start
            seg_end = times[k + 1][1] if k + 1 < len(times) else g.end
            if seg_end - seg_start < 0.01:
                continue
            text = _group_text(g, lay.texts, joiner, active=word_index, highlight=highlight, pop=lk.pop,
                               hide_after=lk.mode == "typewriter", primary=primary, keys=keys, key_colour=key_colour)
            events.append(f"Dialogue: 1,{_ass_time(seg_start)},{_ass_time(seg_end)},Main,,0,0,0,,{prefix}{text}")
    return "\n".join(header + events) + "\n"


def _group_text(g: CaptionGroup, texts: dict[str, str], joiner: str, active: int, highlight: str, pop: int,
                hide_after: bool = False, primary: str = "&H00FFFFFF", keys: set[int] | None = None,
                key_colour: str = "") -> str:
    """The caption with the spoken word highlighted and the key words in their colour. With `hide_after`, the
    words not yet spoken are there (so nothing moves) but invisible. After a coloured word the colour (and
    size) are set back by hand: a reset (\\r) would also undo the caption's own font size."""
    keys = keys or set()
    lines = []
    hiding = False
    order = [i for line in g.lines for i in line.words]
    later = set(order[order.index(active) + 1:]) if hide_after and active in order else set()
    for line in g.lines:
        parts = []
        for n, i in enumerate(line.words):
            t = _ass_escape(texts[str(i)])
            sep = joiner if n else ""
            if i in later and not hiding:
                hiding = True
                parts.append("{\\alpha&HFF&}" + sep + t)
            elif i == active:
                grow, back = (f"\\fscx{pop}\\fscy{pop}", "\\fscx100\\fscy100") if pop != 100 else ("", "")
                parts.append(f"{sep}{{\\1c{highlight}{grow}}}{t}{{\\1c{primary}{back}}}")
            elif i in keys and not hiding:
                parts.append(f"{sep}{{\\1c{key_colour}}}{t}{{\\1c{primary}}}")
            else:
                parts.append(sep + t)
        lines.append("".join(parts))
    return "\\N".join(lines)


def _karaoke_text(g: CaptionGroup, texts: dict[str, str], joiner: str, keys: set[int] | None = None,
                  key_colour: str = "", primary: str = "") -> str:
    """Each word fills from left to right while it's spoken (\\kf), the pauses between are instant (\\k)."""
    at = {i: (s, e) for i, s, e in g.word_times}
    cursor = g.start
    lines = []
    for line in g.lines:
        parts = []
        for n, i in enumerate(line.words):
            s_, e_ = at.get(i, (cursor, cursor))
            gap = max(0, round((s_ - cursor) * 100))
            dur = max(1, round((max(e_, s_) - max(s_, cursor)) * 100))
            sep = joiner if n else ""
            word = _ass_escape(texts[str(i)])
            if keys and i in keys:  # a key word waits in its own colour, and fills like the others
                word = f"{{\\2c{key_colour}}}{word}{{\\2c{primary}}}"
            parts.append(f"{{\\k{gap}}}{sep}{{\\kf{dur}}}{word}")
            cursor = max(cursor, s_) + dur / 100
        lines.append("".join(parts))
    return "\\N".join(lines)


# --- SRT (separate subtitle file) ---------------------------------------------------------------

def _srt_time(t: float) -> str:
    ms = max(0, round(t * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(transcript: Transcript, start: float, end: float, edits: dict[str, str] | None = None,
              max_chars: int = 42, max_seconds: float = 6.0) -> str:
    """Plain subtitles for the clip, two lines at most, in normal case."""
    edits = edits or {}
    words = [(i, w, edits.get(str(i), w.text).strip()) for i, w in clip_words(transcript, start, end)]
    words = [(i, w, t) for i, w, t in words if t]
    joiner = "" if transcript.language in ("ja", "zh", "th") else " "
    cues: list[list[tuple[int, Word, str]]] = []
    cur: list[tuple[int, Word, str]] = []
    for item in words:
        if cur:
            text = joiner.join(t for _, _, t in cur + [item])
            prev = cur[-1]
            if (len(text) > max_chars * 2 or item[1].end - cur[0][1].start > max_seconds
                    or SENTENCE_END.search(prev[2]) or item[1].start - prev[1].end >= 1.0):
                cues.append(cur)
                cur = []
        cur.append(item)
    if cur:
        cues.append(cur)
    out = []
    for n, cue in enumerate(cues, 1):
        text = joiner.join(t for _, _, t in cue)
        if len(text) > max_chars and joiner:
            cut = _balanced_break(text)
            text = text[:cut].rstrip() + "\n" + text[cut:].lstrip()
        a = max(0.0, cue[0][1].start - start)
        b = min(end - start, cue[-1][1].end - start + 0.2)
        if n < len(cues):
            b = min(b, cues[n][0][1].start - start)
        out.append(f"{n}\n{_srt_time(a)} --> {_srt_time(max(b, a + 0.2))}\n{text}\n")
    return "\n".join(out)


def _balanced_break(text: str) -> int:
    mid = len(text) // 2
    spaces = [i for i, c in enumerate(text) if c == " "]
    return min(spaces, key=lambda i: abs(i - mid)) if spaces else mid
