"""The export compiler: a timeline document in, one ffmpeg command out.

`compile_export` is a pure function. Everything it needs comes in as arguments: the document, what each
file is (MediaInfo), where the face finder put the crop for each main-track clip (CropPlan), the
transcript for the captions, and the encoder settings. It returns the arguments, the filter graph and
the small files the command reads (graph.txt, captions.ass, overlay*.ass, crop*.cmd) and the font files the
ASS files use; the caller writes those into the job's temp folder (fonts into its "fonts" folder) and runs
ffmpeg there. Golden-file tests in tests/test_compiler.py pin the output.

Each main-track clip gets its own input, cut with input seeking (-ss/-t before -i, which is frame
exact when re-encoding). Its picture is framed (crop, Fit over a blurred copy, or two people stacked),
then sped up or slowed down. Clips are joined end to end, or with an xfade transition. Text, shapes,
stickers and pictures go on next, bottom to top (overlay_export.py), and captions last, through ASS files
and libass with the same font files the preview loads; emoji are always overlaid as pictures. The sound of each clip is
resampled to 48 kHz first, faded in and out where the piece asks, joined the same way (with 10 ms fades at
plain cuts so they don't click), cleaned up if Clean up voice is on (audio.clean_steps), mixed with music,
sound effects and detached sound at full level (amix normalize=0) and finished with two-pass loudnorm. Music
that gets quieter under speech follows the speech times from the transcript (audio.duck_filter), the same
envelope the preview plays.
"""

from __future__ import annotations

import math

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from backend import config
from backend.models import CaptionLayout, CaptionStyle, CropKey, CropPlan, CropSegment, MediaInfo, Transcript, Word
from backend.services import fonts as fontlib
from backend.timeline import audio, effects, grade, layouts, overlay_export, registry
from backend.timeline import motion_export as mx
from backend.timeline.document import AudioItem, AudioTrack, CaptionsTrack, CleanChoice, TimelineDoc, VideoItem, VideoTrack
from backend.timeline.migrate import caption_style

CUT_FADE = 0.01  # seconds of fade out and in at a plain cut, so the sound doesn't click


class CompileError(ValueError):
    """The document asks for something this export can't make (yet). The message is plain words."""


@dataclass(frozen=True)
class Encoder:
    video: list[str]  # codec arguments, e.g. ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
    audio_bitrate: str = config.AUDIO_BITRATE
    # Set: the finished picture is scaled to this size as the very last step (Draft exports, quick previews),
    # so everything on it is drawn exactly as in the full-size export first.
    scale: Optional[tuple[int, int]] = None
    # Set: only this part of the finished video, from `start` for `length` seconds (quick previews). The
    # whole edit is still worked out from its beginning, so what you see is what the export will be.
    window: Optional[tuple[float, float]] = None
    # The one frame at the start of `window` as a picture (cover images): no sound, `video` is ignored.
    still: bool = False


@dataclass(frozen=True)
class Context:
    """What the compiler needs to know about the world, so that it doesn't have to look."""

    files: dict[str, Path]  # asset id -> file on disk
    media: dict[str, MediaInfo]  # asset id -> what the file is (video and audio assets)
    plans: dict[str, CropPlan]  # main-track item id -> where the face finder put the crop
    transcript: Optional[Transcript]  # of the project's own video (asset "src"), for captions and ducking
    caption_asset: str = "src"
    fonts_dir: Path = config.FONTS_DIR
    ffmpeg_major: int = 6
    # ffmpeg 7.0's setpts forgets the frame rate (7.1 stopped that): the rate is then set again where it's needed.
    restore_rate: bool = False
    tonemap: Optional[str] = None  # the HDR-to-SDR filter chain, if this ffmpeg has one
    has_eq: bool = True
    fonts: dict[str, fontlib.FontChoice] = field(default_factory=dict)  # font asset id -> the imported font
    image_sizes: dict[str, tuple[int, int]] = field(default_factory=dict)  # image asset id -> width, height
    noise_floor: float = audio.NOISE_FLOOR  # dB: how loud the background of the project's video is (Clean up voice)
    # Swear words (brief section 6.5): what to do with them, and the word list that finds them.
    clean: Optional[CleanChoice] = None
    clean_words: tuple[str, ...] = ()


@dataclass
class Command:
    args: list[str]  # everything after `ffmpeg`, output path last
    graph: str
    files: dict[str, str | bytes] = field(default_factory=dict)  # name -> text (or bytes), written next to the output first
    duration: float = 0.0
    fonts: set[Path] = field(default_factory=set)  # font files the ASS files use: copy them into fonts_dir


# --- small helpers ------------------------------------------------------------------------------------


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def _t(v: float) -> str:
    return f"{v:.3f}"


def _tick(t: float, fps: float) -> int:
    """The first frame of the finished video at or after time `t`: a piece starting at `t` shows from that frame on,
    and the piece before it up to the frame before (the preview draws frame n at n / fps from the piece there)."""
    return math.ceil(t * fps - 1e-6)


def _lead(start: float, fps: float) -> float:
    """How much earlier than `start` to open a file so its first frame is the one showing at `start`: just under one
    frame (a frame that starts exactly at `start` is still the first). Nothing at the very start or for an unknown rate."""
    if fps <= 0 or start <= 0:
        return 0.0
    return round(min(start, 1 / fps - 0.001), 3)


def filter_path(path: Path) -> str:
    """Write a file path so ffmpeg's filter syntax reads it literally (Windows drive letters included)."""
    value = path.resolve().as_posix()
    for ch in ("\\", "'", ":"):  # level 1: the option value
        value = value.replace(ch, "\\" + ch)
    for ch in ("\\", "'", "[", "]", ",", ";"):  # level 2: the graph
        value = value.replace(ch, "\\" + ch)
    return value


def ffmpeg_major(version: str) -> int:
    m = re.match(r"n?(\d+)", version or "")
    return int(m.group(1)) if m else 6


def forgets_rate(version: str) -> bool:
    """True for ffmpeg 7.0, whose setpts marks the frame rate as unknown. Then the output falls back to 25 frames
    a second (dropping frames to get there) and xfade refuses to start."""
    return re.match(r"n?7\.0(\D|$)", version or "") is not None


def ffmpeg_facts(version: str) -> dict:
    """The Context fields that depend on which ffmpeg is used."""
    return {"ffmpeg_major": ffmpeg_major(version), "restore_rate": forgets_rate(version)}


def source_fps(media: MediaInfo) -> float:
    """The frame rate a file's picture has after the prepare filters (the same rule old clips used)."""
    if media.fps > config.MAX_FPS + 0.5:
        return float(config.MAX_FPS)
    if media.vfr:
        return float(min(config.MAX_FPS, max(1, round(media.fps))))
    return float(media.fps or 30.0)


def prepare_filters(media: MediaInfo, tonemap: Optional[str]) -> list[str]:
    """Filters every picture needs before framing: HDR to normal colours, square pixels, steady frame rate."""
    pre: list[str] = []
    if media.is_hdr and tonemap:
        pre.append(tonemap)
    rotated = media.rotation in (90, 270)
    coded = (media.coded_height, media.coded_width) if rotated else (media.coded_width, media.coded_height)
    if coded != (media.width, media.height):
        pre.append(f"scale={media.width}:{media.height},setsar=1")
    if media.fps > config.MAX_FPS + 0.5:
        pre.append(f"fps={config.MAX_FPS}")
    elif media.vfr:
        pre.append(f"fps={min(config.MAX_FPS, max(1, round(media.fps)))}")
    return pre


def speed_chain(speed: float, keep_pitch: bool = True) -> list[str]:
    """Sound at another speed: voices keep their pitch (atempo), or, when asked, go up and down with the
    speed like a tape (the samples played faster or slower)."""
    if keep_pitch or abs(speed - 1) <= 1e-6:
        return tempo_chain(speed)
    return [f"asetrate={48000 * speed:.6g}", "aresample=48000"]


def tempo_chain(speed: float) -> list[str]:
    """atempo handles 0.5x to 2x cleanly; bigger changes are chained steps of at most 2x."""
    out: list[str] = []
    s = speed
    while s > 2.0 + 1e-9:
        out.append("atempo=2")
        s /= 2.0
    while s < 0.5 - 1e-9:
        out.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-6:
        out.append(f"atempo={s:.6g}")
    return out


# --- framing (the same pictures clips have always had) -----------------------------------------------


def _key_at(keys: list[CropKey], t: float) -> tuple[float, float]:
    if t <= keys[0].t:
        return keys[0].x, keys[0].y
    for a, b in zip(keys, keys[1:]):
        if a.t <= t <= b.t:
            f = (t - a.t) / max(b.t - a.t, 1e-6)
            return a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f
    return keys[-1].x, keys[-1].y


def _crop_cmds(keys: list[CropKey], cw: int, ch: int, plan: CropPlan, duration: float, fps: float, name: str) -> str:
    """sendcmd lines that move the crop window smoothly between the planned positions."""
    lines = []
    step = 1.0 / max(1.0, min(fps, 30.0))
    t = 0.0
    last = None
    while t <= duration + step:
        x, y = _key_at(keys, t)
        x = int(round(min(max(x - cw / 2, 0), plan.src_w - cw)))
        y = int(round(min(max(y - ch / 2, 0), plan.src_h - ch)))
        if (x, y) != last:
            lines.append(f"{t:.3f} [enter] {name} x {x}, [enter] {name} y {y};")
            last = (x, y)
        t += step
    return "\n".join(lines) + "\n"


def _crop_half(plan: CropPlan, out_w: int, half_h: int) -> tuple[int, int]:
    from backend.pipeline.framing import crop_size

    return crop_size(plan.src_w, plan.src_h, out_w, half_h)


@dataclass
class Frame:
    """What framing a piece needs besides its plan: how a split is shared, the background, adding pictures."""

    doc: TimelineDoc
    ctx: Context
    files: dict
    add_picture: object = None  # (path or name, seconds) -> input number
    length: float = 0.0  # seconds of the piece's own clock (for pictures that last as long as it does)
    split: float = 0.5


def _background(tag: str, inp: str, fr: Frame) -> list[str]:
    """Chains that turn `inp` (any size, the piece's clock) into the background `[bg{tag}]` behind a
    picture that doesn't cover the canvas: a blurred copy of it, a colour, a gradient or the user's picture."""
    out_w, out_h = fr.doc.canvas.width, fr.doc.canvas.height
    bg = fr.doc.canvas.background
    if bg.type == "blur":
        bw, bh = _even(out_w / 4), _even(out_h / 4)
        darken = ",eq=brightness=-0.06" if fr.ctx.has_eq else ""
        # A true Gaussian (six steps; one is a sharper, long-tailed blur) on full-size colour, as the preview's own
        # blur: on 4:2:0 the colour would be blurred twice as far as the brightness.
        return [f"{inp}scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},format=gbrp,gblur=sigma=10:steps=6,"
                f"scale={out_w}:{out_h},format=yuv420p{darken}[bg{tag}]"]
    if bg.type == "color":
        return [f"{inp}scale={out_w}:{out_h},drawbox=c={bg.color}@1:t=fill[bg{tag}]"]
    image = None
    if bg.type == "image":
        image = fr.ctx.files.get(bg.asset_id or "")
        if image is None:
            raise CompileError("the background picture is missing")
    chains, pic = mx.picture_background(bg.type, fr.doc, fr.files, image, fr.add_picture, fr.length + 1.0, tag)
    return [*chains, f"{inp}scale={out_w}:{out_h},setsar=1[bgb{tag}]", f"[bgb{tag}]{pic}overlay=0:0:eof_action=repeat[bg{tag}]"]


def _segment_chain(seg: CropSegment, plan: CropPlan, out_w: int, out_h: int, tag: str, fps: float, inp: str, out: str,
                   files: dict[str, str], doc: TimelineDoc, ctx: Context, fr: Optional[Frame] = None) -> list[str]:
    cw, ch = plan.crop_w, plan.crop_h
    fr = fr or Frame(doc, ctx, files)
    if seg.layout == "fit":
        return [
            f"{inp}split=2[bgin{tag}][fgin{tag}]",
            *_background(tag, f"[bgin{tag}]", fr),
            f"[fgin{tag}]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos[fg{tag}]",
            f"[bg{tag}][fg{tag}]overlay=(W-w)/2:(H-h)/2,setsar=1{out}",
        ]
    if seg.layout == "split" and seg.keys and seg.keys_b:
        parts = []
        for side, keys, (_, _, sw, sh) in zip("ab", (seg.keys, seg.keys_b), layouts.slots("split", fr.split, out_w, out_h)):
            hcw, hch = _crop_half(plan, out_w, sh)
            x, y = keys[0].x, keys[0].y
            x0 = int(round(min(max(x - hcw / 2, 0), plan.src_w - hcw)))
            y0 = int(round(min(max(y - hch / 2, 0), plan.src_h - hch)))
            parts.append(f"[s{side}{tag}]crop={hcw}:{hch}:{x0}:{y0},scale={sw}:{sh}:flags=lanczos[h{side}{tag}]")
        return [f"{inp}split=2[sa{tag}][sb{tag}]", *parts,
                f"[ha{tag}][hb{tag}]vstack=inputs=2,setsar=1{out}"]
    keys = seg.keys or [CropKey(t=0, x=plan.src_w / 2, y=plan.src_h / 2)]
    moving = len({(round(k.x), round(k.y)) for k in keys}) > 1
    if moving:
        name = f"crop@move{tag}"
        cmd_name = f"crop{tag}.cmd"  # ffmpeg runs inside the temp folder, so the plain name is enough
        files[cmd_name] = _crop_cmds(keys, cw, ch, plan, seg.end - seg.start, fps, name)
        x0, y0 = _key_at(keys, 0)
        x0 = int(round(min(max(x0 - cw / 2, 0), plan.src_w - cw)))
        y0 = int(round(min(max(y0 - ch / 2, 0), plan.src_h - ch)))
        return [f"{inp}sendcmd=f={cmd_name},{name}={cw}:{ch}:{x0}:{y0},"
                f"scale={out_w}:{out_h}:flags=lanczos,setsar=1{out}"]
    x, y = keys[0].x, keys[0].y
    x0 = int(round(min(max(x - cw / 2, 0), plan.src_w - cw)))
    y0 = int(round(min(max(y - ch / 2, 0), plan.src_h - ch)))
    return [f"{inp}crop={cw}:{ch}:{x0}:{y0},scale={out_w}:{out_h}:flags=lanczos,setsar=1{out}"]


def _framed(item_tag: str, src_label: str, plan: CropPlan, duration: float, fps: float, out: str,
            files: dict[str, str], doc: TimelineDoc, ctx: Context, fr: Optional[Frame] = None) -> list[str]:
    """One clip's picture, framed for the canvas. `duration` is in source seconds."""
    out_w, out_h = doc.canvas.width, doc.canvas.height
    fr = fr or Frame(doc, ctx, files, length=duration)
    segments = [s for s in plan.segments if s.end - s.start > 0.01] or [CropSegment(start=0, end=duration, layout="track")]
    if len(segments) == 1:
        return _segment_chain(segments[0], plan, out_w, out_h, item_tag, fps, src_label, out, files, doc, ctx, fr)
    chains = [f"{src_label}split={len(segments)}" + "".join(f"[seg{item_tag}_{i}]" for i in range(len(segments)))]
    for i, seg in enumerate(segments):
        end = duration if i == len(segments) - 1 else seg.end
        tag = f"{item_tag}_{i}"
        chains.append(f"[seg{tag}]trim=start={seg.start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[segin{tag}]")
        chains += _segment_chain(seg, plan, out_w, out_h, tag, fps, f"[segin{tag}]", f"[segout{tag}]", files, doc, ctx, fr)
    chains.append("".join(f"[segout{item_tag}_{i}]" for i in range(len(segments))) + f"concat=n={len(segments)}:v=1:a=0{out}")
    return chains


# --- captions -----------------------------------------------------------------------------------------


def word_spans(doc: TimelineDoc, transcript: Transcript, asset: str):
    """Each word heard on the main track: (piece, word number in the transcript, start, end on timeline time).

    A word belongs to a piece when its middle is inside the piece's part of the source. A word used by two
    pieces (the same moment twice) comes twice. Words retimed in the caption editor use their new times."""
    track = doc.captions()
    retimed = track.word_times if track else {}
    source = list(transcript.words)
    if retimed:
        source = [w.model_copy(update={"start": retimed[str(i)][0], "end": retimed[str(i)][1]}) if str(i) in retimed else w
                  for i, w in enumerate(source)]
    order = sorted(range(len(source)), key=lambda i: source[i].start) if retimed else range(len(source))
    for item in doc.main().items:
        if item.asset_id != asset or item.freeze or item.reverse:  # a held frame is silent; backwards speech has no words
            continue
        for i in order:
            w = source[i]
            mid = (w.start + w.end) / 2
            if mid > item.source_out:
                if retimed:
                    continue
                break
            if mid < item.source_in:
                continue
            s = item.start + (max(w.start, item.source_in) - item.source_in) / item.speed
            e = item.start + (min(w.end, item.source_out) - item.source_in) / item.speed
            yield item, i, w, round(s, 4), round(max(e, s), 4)


def timeline_words(doc: TimelineDoc, transcript: Transcript, asset: str) -> tuple[Transcript, dict[int, int]]:
    """The words heard in the export, on timeline time, and where each one sits in the real transcript."""
    words: list[Word] = []
    origin: dict[int, int] = {}
    for _item, i, w, s, e in word_spans(doc, transcript, asset):
        origin[len(words)] = i
        words.append(Word(text=w.text, start=s, end=e, prob=w.prob, speaker=w.speaker))
    return Transcript(language=transcript.language, words=words, speakers=transcript.speakers), origin


def caption_font(doc: TimelineDoc, ctx: Context, lay: CaptionLayout) -> fontlib.FontChoice:
    """The font file the captions are drawn with."""
    if lay.font_asset and lay.font_asset in ctx.fonts:
        return ctx.fonts[lay.font_asset]
    return fontlib.FontChoice(lay.font_family, lay.font_file, lay.font_bold)


def caption_files(doc: TimelineDoc, ctx: Context) -> tuple[Optional[str], Optional[CaptionLayout]]:
    """The ASS file for the captions track, or None when there are no captions to show."""
    from backend.pipeline import captions

    if ctx.transcript is None:
        return None, None
    lay, style = caption_layout(doc, ctx.transcript, ctx.caption_asset, ctx.fonts)
    if lay is None or not lay.groups:
        return None, None
    return captions.build_ass(lay, style), lay


def caption_layout(doc: TimelineDoc, transcript: Transcript, asset: str = "src",
                   imported: Optional[dict[str, fontlib.FontChoice]] = None) -> tuple[Optional[CaptionLayout], CaptionStyle]:
    """Where every caption sits and when, on timeline time: the export draws this, the editor's preview too."""
    from backend.pipeline import captions

    track = doc.captions()
    style = caption_style(track)
    if track is None or style.preset == "none":
        return None, style
    words, origin = timeline_words(doc, transcript, asset)
    by_source: dict[int, list[int]] = {}
    for n, i in origin.items():
        by_source.setdefault(i, []).append(n)
    edits = {str(n): track.word_edits[str(i)] for n, i in origin.items() if str(i) in track.word_edits}
    breaks = {n for i in track.breaks for n in by_source.get(i, [])}
    joins = {n for i in track.joins for n in by_source.get(i, [])}
    font, font_asset = None, None
    if style.font:
        vf = fontlib.VIDEO_FONTS.get(style.font)
        if vf is not None:
            font = fontlib.FontChoice(vf.family, vf.file, vf.bold)
        elif imported and style.font in imported:
            font, font_asset = imported[style.font], style.font
    lay = captions.layout(words, 0.0, doc.duration, doc.canvas.width, doc.canvas.height, style, edits, breaks, joins, font)
    if font_asset and lay.font_file == font.file:
        lay.font_asset = font_asset
    lay.emoji = caption_emoji(lay, {n: track.emoji[str(i)] for n, i in origin.items() if track.emoji.get(str(i))})
    for g in lay.groups:  # a name over a caption with an emoji goes above the emoji
        if g.label is not None and any(e.start < g.end and e.end > g.start and abs(e.x - g.label.x) < 1 for e in lay.emoji):
            size = EMOJI_SIZE * g.font_size
            g.label = g.label.model_copy(update={"y": round(g.label.y - size * 1.15, 2)})
    lay.sources = {str(n): i for n, i in origin.items()}
    keys = set(track.keywords)
    lay.keywords = sorted(n for n, i in origin.items() if i in keys)
    return lay, style


EMOJI_SIZE = 1.25  # an emoji over a caption is this many times the caption's line height


def caption_emoji(lay: CaptionLayout, picked: dict[int, str]) -> list:
    """Emoji above their captions: from the word on, until the next emoji in that caption or its end."""
    from backend.models import CaptionEmoji
    from backend.services import emoji

    out: list[CaptionEmoji] = []
    W, H = lay.width, lay.height
    cx = (lay.margin_l + (W - lay.margin_r)) / 2
    for g in lay.groups:
        lines = len(g.lines)
        if lay.alignment == 8:
            top = lay.margin_v
        elif lay.alignment == 5:
            top = H / 2 - lines * g.font_size / 2
        else:
            top = H - lay.margin_v - lines * g.font_size
        size = EMOJI_SIZE * g.font_size
        mine = [(n, s) for n, s, _ in g.word_times if n in picked and emoji.file_for(picked[n])]
        for k, (n, start) in enumerate(mine):
            end = mine[k + 1][1] if k + 1 < len(mine) else g.end
            if end - start < 0.05:
                continue
            ch = emoji.normalize(picked[n])
            cp = emoji.file_for(ch).stem  # type: ignore[union-attr]
            out.append(CaptionEmoji(word=n, char=ch, cp=cp, x=round(cx, 2), y=round(top - size * 0.6, 2),
                                    size=round(size, 2), start=start, end=end))
    return out


def caption_pictures(doc: TimelineDoc, lay: Optional[CaptionLayout]) -> list[overlay_export.Picture]:
    """The caption emoji as pictures that pop in (the preview builds the same items from the layout)."""
    from backend.timeline.document import Animation, Animations, StickerItem, Transform

    if lay is None:
        return []
    out = []
    for k, e in enumerate(lay.emoji):
        item = StickerItem(id=f"caption-emoji-{k}", start=e.start, duration=e.end - e.start, emoji=e.char, size=e.size,
                           transform=Transform(x=e.x / lay.width, y=e.y / lay.height),
                           animation=Animations(**{"in": Animation(id="pop", duration=0.15)}))
        out.append(overlay_export.picture(item, doc, {}, {}))
    return out


# --- the command --------------------------------------------------------------------------------------


def unsupported(doc: TimelineDoc) -> list[str]:
    """Parts of the document that later milestones add to the export. Named, so the editor can say why."""
    out: list[str] = []
    for it in doc.main().items:
        if it.look and not registry.get(it.look.id, "look"):
            out.append(f"the look {it.look.id!r}")
        for e in it.effects:
            if e.enabled and not registry.get(e.id, "effect"):
                out.append(f"the effect {e.id!r}")
        if it.transition_out and not registry.get(it.transition_out.id, "transition"):
            out.append(f"the transition {it.transition_out.id!r}")
    return sorted(set(out))


def _needs_resample(doc: TimelineDoc, ctx: Context) -> bool:
    """Whether clips must be brought to one frame rate (joining clips, speed changes, another rate)."""
    items = doc.main().items
    if len(items) > 1 or any(abs(i.speed - 1) > 1e-6 or i.freeze or i.reverse for i in items):
        return True
    # Effects and grain change from frame to frame: they need frames at exact times, as the preview shows them.
    if any(any(e.enabled for e in i.effects) or grade.has_grain(i.adjust) for i in items):
        return True
    return abs(source_fps(ctx.media[items[0].asset_id]) - doc.canvas.fps) > 0.01


def loudnorm(measured: Optional[dict]) -> str:
    if not measured:
        return "aresample=48000"
    return (f"{config.LOUDNORM}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
            f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
            f"offset={measured['target_offset']}:linear=true:print_format=none,aresample=48000")


def compile_export(doc: TimelineDoc, ctx: Context, encoder: Encoder, output: str = "clip.mp4",
                   measured: Optional[dict] = None, measure: bool = False) -> Command:
    """The ffmpeg command that makes this document's video.

    With `measure`, the command instead plays only the finished sound through loudnorm and prints how loud
    it is (the first loudness pass); give that result back as `measured` for the real export."""
    missing = unsupported(doc)
    if missing:
        raise CompileError("this version can't export " + ", ".join(missing) + " yet")
    from backend.pipeline import clean as clean_words

    swears = clean_words.found(doc, ctx.transcript, list(ctx.clean_words), ctx.caption_asset) \
        if ctx.clean is not None and ctx.clean_words and ctx.transcript is not None else []
    if swears and ctx.clean.stars:
        doc = clean_words.starred(doc, ctx.transcript, swears)
    items = doc.main().items
    duration = doc.duration
    dropped = 0  # frames left out at the start of pieces (an export of only part of the video)
    resample = _needs_resample(doc, ctx)
    fps = doc.canvas.fps
    inputs: list[str] = []
    chains: list[str] = []
    files: dict[str, str] = {}
    n_in = 0

    def add_input(asset: str, start: float, length: float) -> int:
        nonlocal n_in
        if asset not in ctx.files:
            raise CompileError(f"the file for {asset!r} is missing")
        inputs.extend(["-ss", _t(start), "-t", _t(length), "-i", Path(ctx.files[asset]).as_posix()])
        n_in += 1
        return n_in - 1

    def add_picture(path: Path | str, length: float) -> int:
        nonlocal n_in
        # Forward slashes everywhere: ffmpeg on Windows reads them too, and the command is the same on every system.
        inputs.extend(["-loop", "1", "-framerate", f"{fps:.6g}", "-t", _t(length), "-i", Path(path).as_posix()])
        n_in += 1
        return n_in - 1

    def frame_piece(it: VideoItem, tag: str, label: str, plan: CropPlan, src_len: float, src_fps: float, out: str) -> list[str]:
        fr = Frame(doc, ctx, files, add_picture, src_len, it.layout.split)
        if mx.placed_by_hand(it.layout):
            return mx.placed(it.layout, plan.src_w, plan.src_h, doc.canvas.width, doc.canvas.height, tag, label, out)
        return _framed(tag, label, plan, src_len, src_fps, out, files, doc, ctx, fr)

    video_labels: list[str] = []
    audio_labels: list[str] = []
    main_muted = doc.main().muted
    for n, it in enumerate(items):
        media = ctx.media.get(it.asset_id)
        if media is None:
            raise CompileError(f"the file for {it.asset_id!r} hasn't been read")
        src_len = it.source_out - it.source_in
        # The file is opened up to a frame early, so the piece starts on the frame that is showing at its first
        # moment, as the preview (and any player) shows it: ffmpeg would otherwise start on the next whole frame,
        # a frame ahead of the preview and of the sound. The sound is trimmed to start at that moment exactly.
        lead = 0.0 if it.reverse else _lead(it.source_in, media.fps)
        # A held frame needs only its first moment; its sound is silence.
        k = add_input(it.asset_id, it.source_in - lead, (min(src_len, 0.5) if it.freeze else src_len) + lead)
        # The piece's first frame in the finished video comes a little after its start when the start falls between
        # two frames; it shows the moment of the file there. So the picture starts on the frame showing at that
        # moment (the file was opened just under a frame before the piece, so that frame is in it), timed from 0.
        into = 0.0 if it.freeze else (_tick(it.start, fps) / fps - it.start) * it.speed
        # In the opened file's own time: frames from just after one frame before that moment, so the one showing.
        cut = into + lead - (1 / media.fps if media.fps > 0 else 0.0) + 0.0001 if lead > 0 else into
        first = ([f"trim=start={cut:.6f}"] if cut > 1e-6 else []) + (["setpts=PTS-STARTPTS"] if lead > 0 else [])
        length = it.duration
        tag = str(n)
        if not measure:
            pre = prepare_filters(media, ctx.tonemap)
            plan = ctx.plans.get(it.id)
            if plan is None:
                raise CompileError(f"the framing for {it.id!r} hasn't been worked out")
            effects_on = effects.jump_effects(doc.jump_zoom, n, [e for e in it.effects if e.enabled])
            styled = grade.changes_anything(it.look.id if it.look else None, it.look.strength if it.look else 0, it.adjust) or effects_on
            done = f"[v{tag}]" if not styled else f"[vr{tag}]"
            skip = _skip(it, encoder.window, fps, items)  # whole frames
            piece_out = done if skip <= 0 else f"[pw{tag}]"
            framed_out = piece_out if not resample else f"[f{tag}]"
            src_fps = min(media.fps or 30.0, float(config.MAX_FPS))
            if it.reverse:
                # Turned around a few seconds at a time (each part from its own input), last part first: the
                # whole piece is never held in memory at once.
                parts = mx.chunks(src_len, source_fps(media))
                for ci, (c0, c1) in enumerate(parts):
                    kc = add_input(it.asset_id, it.source_in + c0, c1 - c0)
                    chains += frame_piece(it, f"{tag}r{ci}", f"[{kc}:v:0]" + (f"{','.join(pre)}[rp{tag}_{ci}];[rp{tag}_{ci}]" if pre else ""),
                                          mx.sub_plan(plan, c0, c1), c1 - c0, src_fps, f"[rf{tag}_{ci}]")
                    chains.append(f"[rf{tag}_{ci}]reverse[rr{tag}_{ci}]")
                chains.append("".join(f"[rr{tag}_{ci}]" for ci in reversed(range(len(parts))))
                              + f"concat=n={len(parts)}:v=1:a=0{framed_out}")
            else:
                # A held frame is that one picture repeated for the piece's length at the source's rate: a lone
                # frame would be dropped by fps after an overlay (the overlay ends the stream at its own time).
                hold = ["trim=end_frame=1", f"loop=loop={max(1, math.ceil(src_len * src_fps))}:size=1:start=0",
                        f"setpts=N/({src_fps:.6g}*TB)"]
                steps = [*pre, *(hold if it.freeze else [])]
                early = (skip - 3) / fps * it.speed  # in the file's own time, a few frames before the part wanted
                if skip > 0 and not it.freeze and early > 0.5:
                    # Frames well before the part wanted are dropped before framing, the slowest step. The first
                    # frame stays, so the piece starts at the same time and every later frame keeps its own.
                    steps.insert(0, f"select='eq(n,0)+gte(t,{early:.6f})'")
                steps[:0] = first
                label = f"[{k}:v:0]"
                if steps:
                    chains.append(f"[{k}:v:0]{','.join(steps)}[pre{tag}]")
                    label = f"[pre{tag}]"
                chains += frame_piece(it, tag, label, mx.first_segment(plan) if it.freeze else plan, src_len, src_fps, framed_out)
            if resample:
                speed = f"setpts=(PTS-STARTPTS)/{it.speed:.6g}," if abs(it.speed - 1) > 1e-6 else "setpts=PTS-STARTPTS,"
                # Exactly the frames of the finished video that fall within the piece, so every piece after it
                # starts on its own frame and the picture never drifts from the sound, however many cuts there are.
                count = max(1, _tick(it.start + length, fps) - _tick(it.start, fps))
                chains.append(f"[f{tag}]{speed}fps={fps:.6g},format=yuv420p,tpad=stop_mode=clone:stop=-1,"
                              f"trim=end_frame={count},setpts=PTS-STARTPTS{piece_out}")
            if skip > 0:
                # Only part of the video is wanted (a quick preview, a cover): the frames before it are dropped here,
                # so the look, effects, motion and overlays never work on them. Timestamps are kept as they are, so
                # those still see the piece's own clock.
                chains.append(f"{piece_out}trim=start={(skip - 0.5) / fps:.6f}{done}")
                dropped += skip
            if styled:
                # Look, adjustments and effects work on planar RGB (straight from YUV: packed RGB would take another
                # path through swscale and come out a little different), then back to YUV.
                W, H = doc.canvas.width, doc.canvas.height
                grain_in = None
                if grade.has_grain(it.adjust):
                    pattern = grade.grain_files(it.adjust, W, H, tag, files)
                    inputs.extend(["-loop", "1", "-framerate", f"{fps:.6g}", "-t", _t(length), "-i", Path(pattern).as_posix()])
                    n_in += 1
                    grain_in = f"[{n_in - 1}:v:0]"
                chains.append(f"{done}format=gbrp[gi{tag}]")
                chains += grade.export_chain(it.look.id if it.look else None, it.look.strength if it.look else 0,
                                             it.adjust, W, H, tag, f"[gi{tag}]", f"[go{tag}]", files, grain_in)
                chains += effects.export_chain(effects_on, length, W, H, fps, tag, f"[go{tag}]", f"[ge{tag}]", files)
                chains.append(f"[ge{tag}]format=yuv420p[v{tag}]")
            fr = Frame(doc, ctx, files, add_picture, length)
            moved = mx.piece_motion(it, doc, tag, f"[v{tag}]", f"[vm{tag}]", files, fps,
                                    lambda inp, t: _background(t, inp, fr))
            chains += moved
            last = f"[vm{tag}]" if moved else f"[v{tag}]"
            if skip > 0 and len(items) > 1:
                # Joining needs every piece to start at 0; the frames dropped are put back after the join.
                chains.append(f"{last}setpts=PTS-STARTPTS[vs{tag}]")
                last = f"[vs{tag}]"
            video_labels.append(last)

        silent = main_muted or it.muted or not media.has_audio or it.freeze
        if silent:
            chains.append(f"anullsrc=r=48000:cl=stereo,atrim=end={length:.6f}[a{tag}]")
        else:
            parts = [*([f"atrim=start={lead:.6f}"] if lead > 0 else []), "asetpts=PTS-STARTPTS", "aresample=48000",
                     "aformat=sample_fmts=fltp:channel_layouts=stereo",
                     *(["areverse"] if it.reverse else []), *speed_chain(it.speed, it.keep_pitch)]
            if abs(it.volume_db) > 1e-6:
                parts.append(f"volume={it.volume_db:.2f}dB")
            fade_in = min(it.fade_in, length)
            fade_out = min(it.fade_out, length)
            if len(items) > 1:
                # Pad or cut the sound to the clip's exact length, so later clips stay in sync.
                parts.append(f"apad=whole_dur={length:.6f},atrim=end={length:.6f}")
                prev = items[n - 1] if n else None
                if prev is not None and not prev.transition_out:
                    fade_in = max(fade_in, CUT_FADE)
                if n < len(items) - 1 and not it.transition_out:
                    fade_out = max(fade_out, CUT_FADE)
            if fade_in > 0:
                parts.append(f"afade=t=in:d={fade_in:.6g}")
            if fade_out > 0:
                parts.append(f"afade=t=out:st={max(0.0, length - fade_out):.6f}:d={fade_out:.6g}")
            chains.append(f"[{k}:a:0]{','.join(parts)}[a{tag}]")
        audio_labels.append(f"[a{tag}]")

    # Join the clips: end to end, or overlapping by the transition's length.
    def join(labels: list[str], kind: str) -> str:
        cur = labels[0]
        for n in range(1, len(labels)):
            prev = items[n - 1]
            out = f"[{kind}j{n}]"
            if prev.transition_out:
                entry = registry.get(prev.transition_out.id, "transition")
                d = prev.transition_out.duration
                if kind == "v":
                    a, b = cur, labels[n]
                    if ctx.restore_rate:  # both sides are on the canvas's frames already; this only names the rate
                        a, b = f"[xa{n}]", f"[xb{n}]"
                        chains.extend([f"{cur}fps={fps:.6g}:eof_action=pass{a}", f"{labels[n]}fps={fps:.6g}:eof_action=pass{b}"])
                    chains.append(f"{a}{b}xfade=transition={entry.xfade}:duration={d:.6g}:offset={items[n].start:.6f}{out}")
                else:
                    chains.append(f"{cur}{labels[n]}acrossfade=d={d:.6g}:c1=tri:c2=tri{out}")
            else:
                chains.append(f"{cur}{labels[n]}concat=n=2:v={int(kind == 'v')}:a={int(kind == 'a')}{out}")
            cur = out
        return cur

    voice = join(audio_labels, "a")
    if swears:
        voice = clean_words.filters(clean_words.spans(swears, duration), ctx.clean.audio, duration, voice, chains)
    clean = audio.clean_steps(doc.voice.clean, ctx.noise_floor)
    if clean:
        chains.append(f"{voice}{','.join(clean)}[aclean]")
        voice = "[aclean]"

    # Music, sound effects and detached sound, placed at their start times and mixed at full level.
    speech = audio.speech_segments(doc, ctx.transcript, ctx.caption_asset) if ctx.transcript else []
    extra: list[str] = []
    for t in doc.tracks:
        if not isinstance(t, AudioTrack) or t.muted or t.hidden:
            continue
        for it in t.items:
            if it.muted:
                continue
            media = ctx.media.get(it.asset_id)
            if media is not None and not media.has_audio:
                continue
            extra.append(_audio_item(it, len(extra), add_input, chains, duration, speech,
                                     clean if t.role == "voice" else []))
    # Inset videos: one input each, for their picture (drawn with the overlays below) and their sound.
    inset_inputs: dict[str, int] = {}
    for t in doc.tracks:
        if not isinstance(t, VideoTrack) or t.main or t.hidden:
            continue
        for it in t.items:
            media = ctx.media.get(it.asset_id)
            if media is None:
                raise CompileError(f"the file for {it.asset_id!r} hasn't been read")
            if it.start >= duration - 0.01:
                continue
            k = add_input(it.asset_id, it.source_in, it.source_out - it.source_in)
            inset_inputs[it.id] = k
            if t.muted or it.muted or not media.has_audio:
                continue
            chain, label = mx.inset_audio(it, k, len(extra), speed_chain(it.speed, it.keep_pitch), duration)
            chains.append(chain)
            extra.append(label)
    if extra:
        # Every input lasts exactly the edit's length (see the padding above), so none ends first.
        chains.append(f"{voice}{''.join(extra)}amix=inputs={1 + len(extra)}:duration=longest:normalize=0[mix]")
        voice = "[mix]"

    if measure:
        chains.append(f"{voice}{config.LOUDNORM}:print_format=json[aout]")
        graph = ";\n".join(chains)
        files["graph.txt"] = graph + "\n"
        args = [*inputs, *_graph_arg(ctx), "-map", "[aout]", "-f", "null", "-"]
        return Command(args=args, graph=graph, files=files, duration=duration)
    chains.append(f"{voice}{loudnorm(measured)}[aout]")

    video = join(video_labels, "v")
    if len(items) > 1 and not any(i.transition_out for i in items):
        # Joined end to end, frame times come out in microseconds added up piece by piece, which can be a
        # microsecond off the frame's own time; text layers are drawn by the millisecond, so one would now and
        # then be drawn a millisecond early. Snap them to whole frames (putting back any frames dropped at the
        # start, in whole frames too), then back to microseconds.
        back = f",setpts=PTS+{dropped}" if dropped else ""
        chains.append(f"{video}settb=expr=1/{fps:.6g}{back},settb=expr=AVTB[vgrid]")
        video = "[vgrid]"
    font_files: set[Path] = set()
    fontsdir = filter_path(ctx.fonts_dir)
    try:
        layers = overlay_export.plan(doc, ctx.files, ctx.image_sizes, ctx.fonts)
    except overlay_export.OverlayError as exc:
        raise CompileError(str(exc)) from exc
    files.update(layers.files)
    font_files |= layers.fonts
    W, H = doc.canvas.width, doc.canvas.height
    # Only part of the video wanted (a quick preview, a cover): a picture over before then is left out, and one
    # still showing starts a couple of frames before it (its frames keep their times, so it looks the same).
    w0 = encoder.window[0] if encoder.window else 0.0
    from_t = w0 - 2.0 / fps if w0 > 0 else None

    def gone(mo) -> bool:
        return w0 > 0 and mo.end <= w0

    for k, ps in enumerate(layers.passes):
        out = f"ov{k}"
        if isinstance(ps, overlay_export.PicturePass) and gone(ps.pic.mo):
            continue
        if isinstance(ps, overlay_export.GradientPass) and gone(ps.mo):
            continue
        if isinstance(ps, overlay_export.AssPass):
            chains.append(f"{video}ass=filename={ps.name}:fontsdir={fontsdir}[{out}]")
        elif isinstance(ps, overlay_export.PicturePass):
            n = add_picture(ps.pic.file, ps.pic.mo.end - ps.pic.mo.start + 0.1)
            chains += overlay_export.picture_chain(ps.pic, f"[{n}:v:0]", out, video, fps, files, from_t)
        elif isinstance(ps, overlay_export.VideoPass):
            it = ps.item
            media = ctx.media[it.asset_id]
            n = inset_inputs[it.id]
            chains += mx.inset_chains(it, media.width, media.height, n, prepare_filters(media, ctx.tonemap), doc, fps,
                                      files, add_picture, video, out, str(k))
        else:
            # A gradient fill: a picture of the bands is moved, grown and turned like the text on a black canvas,
            # the letters (drawn in RGB, so black is 0 and white 255) become its see-through, and that goes over
            # the video. Only the frames where the text shows are made, with the same times as in a full export
            # (a part-export starts them a couple of frames before the part).
            f0 = max(0, math.floor(ps.mo.start * fps) - 1, int(w0 * fps) - 2 if w0 > 0 else 0)
            f1 = min(math.ceil(duration * fps), math.ceil(ps.mo.end * fps) + 1)
            src = f"color=c=black:s={W}x{H}:r={fps:.6g}:d={max(1, f1 - f0) / fps:.6f},format=gbrp" + (f",setpts=PTS+{f0}" if f0 else "")
            n = add_picture(ps.picture, ps.mo.end - ps.mo.start + 0.1)
            early = [f"trim=start={from_t:.6f}"] if from_t is not None and from_t > ps.mo.start else []
            pic = [f"setpts=PTS-STARTPTS+{ps.mo.start:.2f}/TB", *early, "format=rgba", *overlay_export.turn_and_scale(ps.mo)]
            chains.append(f"[{n}:v:0]{','.join(pic)}[gp{k}]")
            chains.append(f"{src}[gc{k}]")
            chains.append(overlay_export.place(ps.mo, ps.centre, f"[gc{k}]", f"[gp{k}]", f"gb{k}", always=True))
            chains.append(f"{src},ass=filename={ps.mask}:fontsdir={fontsdir},extractplanes=r[gm{k}]")
            chains.append(f"[gb{k}][gm{k}]alphamerge[ga{k}]")
            chains.append(f"{video}[ga{k}]overlay=eof_action=pass:enable='between(t,{ps.mo.start:.3f},{ps.mo.end - 0.001:.3f})'[{out}]")
        video = f"[{out}]"
    ass, lay = caption_files(doc, ctx)
    if ass is not None:
        files["captions.ass"] = ass
        if lay is not None:
            font_files.add(caption_font(doc, ctx, lay).path)
        chains.append(f"{video}ass=filename=captions.ass:fontsdir={fontsdir}[capt]")
        video = "[capt]"
        for k, pic in enumerate(caption_pictures(doc, lay)):
            if gone(pic.mo):
                continue
            n = add_picture(pic.file, pic.mo.end - pic.mo.start + 0.1)
            chains += overlay_export.picture_chain(pic, f"[{n}:v:0]", f"ce{k}", video, fps, files, from_t)
            video = f"[ce{k}]"
    scale = f"scale={encoder.scale[0]}:{encoder.scale[1]}:flags=bicubic," if encoder.scale else ""
    if encoder.still:
        chains.append(f"{video}{scale}format=yuvj420p[vout]")
        chains.append("[aout]anullsink")  # the sound is worked out but goes nowhere (ffmpeg wants every output used)
    else:
        rate = f",fps={fps:.6g}:eof_action=pass" if ctx.restore_rate else ""
        chains.append(f"{video}{scale}format=yuv420p{rate}[vout]")

    graph = ";\n".join(chains)
    files["graph.txt"] = graph + "\n"
    start, length = encoder.window if encoder.window else (0.0, duration)
    start = max(0.0, min(start, duration))
    length = max(0.0, min(length, duration - start))
    seek = ["-ss", _t(start)] if start > 0 else []
    if encoder.still:
        args = [*inputs, *_graph_arg(ctx), "-map", "[vout]", *seek, "-frames:v", "1", "-q:v", "2",
                "-map_metadata", "-1", "-update", "1", output]
        return Command(args=args, graph=graph, files=files, duration=length or 1 / fps, fonts=font_files)
    hdr = any(ctx.media[i.asset_id].is_hdr for i in items)
    color = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"] if hdr else []
    until = length
    if ctx.restore_rate:
        # ffmpeg 7.0 keeps round(length x rate) frames, not every frame that starts before the end: so it would drop
        # the last frame of 110.4. Give it the length of the frames kept (the sound already ends at `length`).
        until = max(length, math.ceil(length * fps - 1e-6) / fps)
    args = [*inputs, *_graph_arg(ctx), "-map", "[vout]", "-map", "[aout]", *encoder.video,
            "-c:a", "aac", "-b:a", encoder.audio_bitrate, "-ar", "48000", "-ac", "2",
            "-pix_fmt", "yuv420p", *color, *seek, "-t", _t(until), "-map_metadata", "-1", "-movflags", "+faststart", output]
    return Command(args=args, graph=graph, files=files, duration=length, fonts=font_files)


def _skip(it: VideoItem, window: Optional[tuple[float, float]], fps: float, items: list[VideoItem]) -> int:
    """How many whole frames at the start of a piece an export of only `window` doesn't need. A piece keeps
    its last two frames, so the join after it still knows where it ends. Not with transitions: those count
    time from the first frame of the piece before them."""
    if window is None or window[0] <= 0 or any(i.transition_out for i in items):
        return 0
    frames = math.floor(window[0] * fps + 1e-6) - _tick(it.start, fps) - 1
    return max(0, min(frames, _tick(it.end, fps) - _tick(it.start, fps) - 2))


def _graph_arg(ctx: Context) -> list[str]:
    """Load the graph from its file. ffmpeg 7 renamed the option; the old one still works there, with a warning."""
    return ["-/filter_complex", "graph.txt"] if ctx.ffmpeg_major >= 7 else ["-filter_complex_script", "graph.txt"]


def _audio_item(it: AudioItem, n: int, add_input, chains: list[str], total: float,
                speech: list[tuple[float, float]], clean: list[str]) -> str:
    length = min(it.duration, max(0.0, total - it.start))
    if length <= 0.01:
        raise CompileError(f"the sound {it.id!r} starts after the video ends")
    unit = it.source_out - it.source_in  # seconds of the file
    k = add_input(it.asset_id, it.source_in, unit if it.loop else min(unit, length * it.speed))
    parts = ["asetpts=PTS-STARTPTS", "aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if it.loop:
        # Play the trimmed part again and again (aloop keeps it in memory: at most 4 hours of length, and the
        # part itself is what was imported, at most 20 minutes).
        parts.append(f"aloop=loop=-1:size={int(round(unit * 48000))}")
    parts += tempo_chain(it.speed)
    if it.loop or abs(it.speed - 1) > 1e-6:
        parts.append(f"atrim=end={length:.6f}")
    parts += clean
    if abs(it.volume_db) > 1e-6:
        parts.append(f"volume={it.volume_db:.2f}dB")
    if it.fade_in > 0:
        parts.append(f"afade=t=in:d={min(it.fade_in, length):.3f}")
    if it.fade_out > 0:
        d = min(it.fade_out, length)
        parts.append(f"afade=t=out:st={length - d:.3f}:d={d:.3f}")
    if it.start > 0:
        ms = int(round(it.start * 1000))
        parts.append(f"adelay={ms}:all=1")
    if it.duck.enabled:
        # After the delay, so the filter's clock is the timeline's.
        duck = audio.duck_filter(speech, it.duck.amount_db, it.start, it.start + length)
        if duck:
            parts.append(duck)
    # Silence to the end of the edit: amix drops the end of the mix when its inputs end at different times.
    parts.append(f"apad=whole_dur={total:.6f}")
    chains.append(f"[{k}:a:0]{','.join(parts)}[x{n}]")
    return f"[x{n}]"
