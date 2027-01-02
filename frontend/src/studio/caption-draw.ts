// Captions drawn on a canvas the way libass draws the export's captions.ass (backend/pipeline/captions.py,
// build_ass), so the preview shows what the export will make:
//
// - each line is as tall as the font's ascent plus descent at its biggest word (a word that pops makes its
//   line taller), the lines stack up from the bottom margin (or down from the top, or around the middle), and
//   each line is centred between the side margins;
// - the spoken word takes the highlight colour and the pop size; the space before it doesn't; the key words
//   take the keyword colour when they aren't being said (in karaoke: until they fill);
// - typewriter: the words not yet spoken (and the space before the first of them) keep their room but aren't
//   drawn; karaoke: each word fills from the left edge of its ink to the right edge, on libass's own clock
//   (centiseconds counted from the caption's start);
// - all outlines are drawn before all letters; the shadow (the letters and their outline, moved down and
//   right, half see-through) and the box (one rectangle per line, the outline's width around the line's full
//   height) are each drawn as one shape, so where pieces overlap they don't get darker.
import type { CaptionLayout, CaptionStyle } from "../api/client";
import { CAPTION_HIGHLIGHT_DEFAULT, CAPTION_KEYWORD_DEFAULT, CAPTION_TEXT_DEFAULT, VIDEO_BLACK } from "../content/colors";
import { blit, scratchFor } from "./overlay-draw";

const SHADOW_OPACITY = 1 - 0x80 / 255; // the export's shadow colour is &H80000000
const FAR = 1e5; // a clip edge far past any word

/** Python's round (halves to even), for timings worked out the same way as the export's. */
function pyRound(x: number): number {
  const r = Math.round(x);
  return Math.abs(x - Math.trunc(x)) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

export function joinerFor(family: string): string {
  return /^Noto Sans (JP|SC|Thai)/.test(family) ? "" : " ";
}

/** When each word fills, in karaoke: the export's \k (pause) and \kf (fill) lengths, added up from the start. */
export function karaokeTimes(lay: CaptionLayout, group: number): Map<number, [number, number]> {
  const g = lay.groups[group];
  const at = new Map(g.word_times.map(([i, s, e]) => [i, [s, e] as const]));
  const out = new Map<number, [number, number]>();
  let cursor = g.start;
  let clock = pyRound(g.start * 100); // libass counts in centiseconds from the event's (rounded) start
  for (const line of g.lines) {
    for (const i of line.words) {
      const [s, e] = at.get(i) ?? [cursor, cursor];
      const gap = Math.max(0, pyRound((s - cursor) * 100));
      const dur = Math.max(1, pyRound((Math.max(e, s) - Math.max(s, cursor)) * 100));
      clock += gap;
      out.set(i, [clock / 100, (clock + dur) / 100]);
      clock += dur;
      cursor = Math.max(cursor, s) + dur / 100;
    }
  }
  return out;
}

type Run = { text: string; scale: number; color: string; hidden: boolean; word: number | null; width: number; x: number };
type Line = { runs: Run[]; width: number; asc: number; desc: number; baseline: number; x: number };

function layoutLines(c: CanvasRenderingContext2D, lay: CaptionLayout, group: number, runsOf: (line: number) => Omit<Run, "width" | "x">[], fontFor: (scale: number) => string): Line[] {
  const g = lay.groups[group];
  const fs = g.font_size;
  const lines: Line[] = g.lines.map((_, li) => {
    const runs = runsOf(li).map((r) => {
      c.font = fontFor(r.scale);
      return { ...r, width: c.measureText(r.text).width, x: 0 };
    });
    const scales = runs.length ? runs.map((r) => r.scale) : [1];
    return {
      runs,
      width: runs.reduce((a, r) => a + r.width, 0),
      asc: Math.max(...scales) * lay.ascent * fs,
      desc: Math.max(...scales) * (1 - lay.ascent) * fs,
      baseline: 0,
      x: 0,
    };
  });
  const height = lines.reduce((a, l) => a + l.asc + l.desc, 0);
  let y = lay.alignment === 8 ? lay.margin_v : lay.alignment === 5 ? lay.height / 2 - height / 2 : lay.height - lay.margin_v - height;
  for (const l of lines) {
    l.baseline = y + l.asc;
    y += l.asc + l.desc;
    l.x = lay.margin_l + (lay.width - lay.margin_l - lay.margin_r - l.width) / 2;
    let x = lay.rtl ? l.x + l.width : l.x;
    for (const r of l.runs) {
      if (lay.rtl) x -= r.width;
      r.x = x;
      if (!lay.rtl) x += r.width;
    }
  }
  return lines;
}

/** The speaker's name above a caption (captions.build_ass writes it with the "Name" style: bold, anchored at the
 * middle of its bottom edge, outlined like the captions). */
function drawName(ctx: CanvasRenderingContext2D, lay: CaptionLayout, label: NonNullable<CaptionLayout["groups"][number]["label"]>, face: string): void {
  const lk = lay.look;
  ctx.font = `bold ${label.size * lay.em_scale}px "${face}"`;
  ctx.textAlign = "center";
  ctx.direction = lay.rtl ? "rtl" : "ltr";
  // ASS anchors the bottom of the line box: the baseline sits the font's descent above it.
  const y = label.y - label.size * (1 - (lay.ascent ?? 0.8));
  const outline = lk.box ? 3 : Math.max(2, lk.outline * 0.6);
  ctx.lineJoin = "round";
  ctx.strokeStyle = lk.box ? VIDEO_BLACK : lk.outline_color || VIDEO_BLACK;
  ctx.lineWidth = outline * 2;
  ctx.strokeText(label.text, label.x, y);
  ctx.fillStyle = label.color;
  ctx.fillText(label.text, label.x, y);
}

/** Draw caption `group` with word `active` spoken, at `t` seconds on the layout's clock. `k`: canvas pixels per
 * layout pixel. `face`: the loaded font's name. */
export function drawCaptions(ctx: CanvasRenderingContext2D, lay: CaptionLayout, style: CaptionStyle, group: number, active: number,
  t: number, k: number, face: string): void {
  const g = lay.groups[group];
  if (!g) return;
  const lk = lay.look;
  const fs = g.font_size;
  const joiner = joinerFor(lay.font_family);
  const primary = style.text_color ?? CAPTION_TEXT_DEFAULT;
  const highlight = style.highlight_color ?? CAPTION_HIGHLIGHT_DEFAULT;
  const keyColor = style.keyword_color ?? CAPTION_KEYWORD_DEFAULT;
  const keys = new Set(lay.keywords ?? []);
  const fontFor = (scale: number) => `${lay.font_bold ? "bold " : ""}${fs * lay.em_scale * scale}px "${face}"`;
  const setup = (c: CanvasRenderingContext2D) => {
    c.setTransform(k, 0, 0, k, 0, 0);
    c.textBaseline = "alphabetic";
    c.direction = lay.rtl ? "rtl" : "ltr";
    c.textAlign = lay.rtl ? "right" : "left";
    c.fontKerning = "normal";
    c.lineJoin = "round";
  };
  const at = (r: Run) => (lay.rtl ? r.x + r.width : r.x);
  setup(ctx);
  if (g.label) drawName(ctx, lay, g.label, face);
  setup(ctx);

  // The box: its own layer under the words, from the plain words (all of them, at their own size).
  if (lk.box) {
    const plain = layoutLines(ctx, lay, group, (li) => g.lines[li].words.flatMap((i, n) => [
      ...(n ? [{ text: joiner, scale: 1, color: primary, hidden: false, word: null }] : []),
      { text: lay.texts[String(i)] ?? "", scale: 1, color: primary, hidden: false, word: i },
    ]), fontFor);
    const s = scratchFor(ctx.canvas);
    setup(s);
    s.fillStyle = lk.box_color;
    const pad = Math.max(1, lk.outline);
    for (const l of plain) {
      if (!l.runs.length) continue;
      s.fillRect(l.x - pad, l.baseline - l.asc - pad, l.width + 2 * pad, l.asc + l.desc + 2 * pad);
    }
    blit(ctx, 1 - Math.round(255 * (1 - lk.box_opacity)) / 255);
    setup(ctx);
  }

  const order = g.word_times.map(([i]) => i);
  const activePos = order.indexOf(active);
  const later = new Set(lk.mode === "typewriter" && activePos >= 0 ? order.slice(activePos + 1) : []);
  const pop = lk.mode === "highlight" ? lk.pop / 100 : 1;
  let hiding = false;
  const lines = layoutLines(ctx, lay, group, (li) => g.lines[li].words.flatMap((i, n) => {
    if (later.has(i)) hiding = true;
    const on = lk.mode !== "karaoke" && i === active;
    return [
      ...(n ? [{ text: joiner, scale: 1, color: primary, hidden: hiding, word: null }] : []),
      { text: lay.texts[String(i)] ?? "", scale: on ? pop : 1, color: on ? highlight : keys.has(i) ? keyColor : primary, hidden: hiding, word: i },
    ];
  }), fontFor);
  const runs = lines.flatMap((l) => l.runs.map((r) => ({ r, y: l.baseline }))).filter(({ r }) => !r.hidden && r.text.trim());
  const outline = lk.box ? 0 : lk.outline;

  if (!lk.box && lk.shadow > 0) {
    const s = scratchFor(ctx.canvas);
    setup(s);
    s.translate(lk.shadow, lk.shadow);
    s.fillStyle = VIDEO_BLACK;
    s.strokeStyle = VIDEO_BLACK;
    for (const { r, y } of runs) {
      s.font = fontFor(r.scale);
      if (outline > 0) {
        s.lineWidth = outline * 2;
        s.strokeText(r.text, at(r), y);
      }
      s.fillText(r.text, at(r), y);
    }
    blit(ctx, SHADOW_OPACITY);
    setup(ctx);
  }
  if (outline > 0) {
    ctx.strokeStyle = lk.outline_color || VIDEO_BLACK;
    ctx.lineWidth = outline * 2;
    for (const { r, y } of runs) {
      ctx.font = fontFor(r.scale);
      ctx.strokeText(r.text, at(r), y);
    }
  }
  const sweep = lk.mode === "karaoke" ? karaokeTimes(lay, group) : null;
  for (const { r, y } of runs) {
    ctx.font = fontFor(r.scale);
    const times = sweep && r.word !== null ? sweep.get(r.word) : undefined;
    if (!times) {
      ctx.fillStyle = r.color;
      ctx.fillText(r.text, at(r), y);
      continue;
    }
    // Karaoke: the said part in the highlight colour, the rest in the text colour. The ink runs from
    // x - actualBoundingBoxLeft to x + actualBoundingBoxRight, whichever way the text reads.
    const [a, b] = times;
    const f = t <= a ? 0 : t >= b ? 1 : (t - a) / (b - a);
    const m = ctx.measureText(r.text);
    const x = at(r);
    const inkL = x - m.actualBoundingBoxLeft;
    const inkR = x + m.actualBoundingBoxRight;
    const edge = lay.rtl ? inkR - f * (inkR - inkL) : inkL + f * (inkR - inkL);
    const waiting = keys.has(r.word!) ? keyColor : primary; // a key word waits in its own colour
    const parts: [string, number, number][] = lay.rtl ? [[waiting, -FAR, edge], [highlight, edge, FAR]] : [[highlight, -FAR, edge], [waiting, edge, FAR]];
    for (const [color, x0, x1] of parts) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(x0, y - fs * 2, x1 - x0, fs * 4);
      ctx.clip();
      ctx.fillStyle = color;
      ctx.fillText(r.text, x, y);
      ctx.restore();
    }
  }
}
