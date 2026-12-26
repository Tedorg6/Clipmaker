// Where text, stickers, pictures, shapes and progress bars sit and how they move: the same formulas as
// backend/timeline/overlays.py, line for line, checked against the same cases (tests/golden/overlay_cases.json).
// The preview draws from these exactly what libass and ffmpeg draw in the export. Canvas pixels, degrees
// clockwise, seconds on the clip's timeline rounded to hundredths (the grid ASS events live on).
import { CHANNELS, keyed, points, valueAt, type Keyframes } from "./keyframes";

export const GRID = 100;
export const LOOP_STEPS = 8;
export const DRAW_STEP = 0.04;
export const SLIDE_X = 0.12;
export const SLIDE_Y = 0.06;
export const BOUNCE = 0.12;
export const WIGGLE = 6.0;
export const POP_FROM = 0.5;
export const GRADIENT_BANDS = 32;
export const BEZIER_K = 0.5522847498;
export const HIGHLIGHT_OPACITY = 0.45;

export function grid(t: number): number {
  return Math.floor(t * GRID + 0.5) / GRID;
}

// --- text ----------------------------------------------------------------------------------------------

const NO_SPACES = /[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]/;

export function chars(s: string): string[] {
  return [...s];
}

export function tokens(line: string): [string, string][] {
  const out: [string, string][] = [];
  for (const word of line.split(" ")) {
    if (word === "") continue;
    if (NO_SPACES.test(word)) {
      chars(word).forEach((c, n) => out.push([n === 0 && out.length ? " " : "", c]));
    } else out.push([out.length ? " " : "", word]);
  }
  return out;
}

/** What wrapping needs from a font (GET /api/fonts/{id}/metrics): advances per code point, in font units. */
export interface FontMetrics {
  unitsPerEm: number;
  advances: Record<string, number>; // code point (decimal) -> advance
  defaultAdvance: number;
  emScale: number;
  ascent: number;
}

export function textWidth(m: FontMetrics, text: string, size: number, spacing = 0): number {
  let units = 0;
  const cs = chars(text);
  for (const c of cs) units += m.advances[String(c.codePointAt(0))] ?? m.defaultAdvance;
  return (((units * size) * m.emScale) / m.unitsPerEm) + spacing * cs.length;
}

export function wrap(text: string, m: FontMetrics, size: number, spacing: number, maxWidth: number): string[] {
  const lines: string[] = [];
  for (const hard of text.split("\n")) {
    const toks = tokens(hard);
    if (!toks.length) {
      lines.push("");
      continue;
    }
    let cur = toks[0][1];
    for (const [sep, tok] of toks.slice(1)) {
      const candidate = cur + sep + tok;
      if (textWidth(m, candidate, size, spacing) <= maxWidth + 1e-6) cur = candidate;
      else {
        lines.push(cur);
        cur = tok;
      }
    }
    lines.push(cur);
  }
  return lines;
}

export interface TextLayout {
  lines: string[];
  widths: number[];
  size: number;
  gap: number;
  blockW: number;
  blockH: number;
  align: "left" | "center" | "right";
  ascent: number;
  emScale: number;
}

export interface TextStyleLike {
  size: number;
  letterSpacing: number;
  lineHeight: number;
  width: number;
  align: "left" | "center" | "right";
  uppercase: boolean;
}

export function displayText(text: string, uppercase: boolean): string {
  return uppercase ? text.toUpperCase() : text;
}

export function layoutText(text: string, style: TextStyleLike, canvasW: number, m: FontMetrics): TextLayout {
  const shown = displayText(text, style.uppercase);
  const lines = wrap(shown, m, style.size, style.letterSpacing, style.width * canvasW);
  const widths = lines.map((l) => textWidth(m, l, style.size, style.letterSpacing));
  const gap = style.size * style.lineHeight;
  const blockW = widths.length ? Math.max(...widths) : 0;
  const blockH = (lines.length - 1) * gap + style.size;
  return { lines, widths, size: style.size, gap, blockW, blockH, align: style.align, ascent: m.ascent, emScale: m.emScale };
}

export function lineAnchor(lay: TextLayout, i: number): [number, number] {
  const y = (i - (lay.lines.length - 1) / 2) * lay.gap;
  const x = lay.align === "left" ? -lay.blockW / 2 : lay.align === "right" ? lay.blockW / 2 : 0;
  return [x, y];
}

export function textChars(lay: TextLayout): number {
  return lay.lines.reduce((n, l) => n + chars(l).length, 0);
}

// --- fonts for other scripts (the same rule as backend/services/fonts.py choose) ------------------------

const SCRIPT_FONTS: [number, number, string, string][] = [
  [0x0590, 0x05ff, "Noto Sans Hebrew", "NotoSansHebrew-Bold.ttf"],
  [0x0600, 0x06ff, "Noto Sans Arabic", "NotoSansArabic-Bold.ttf"],
  [0x0750, 0x077f, "Noto Sans Arabic", "NotoSansArabic-Bold.ttf"],
  [0x0900, 0x097f, "Noto Sans Devanagari", "NotoSansDevanagari-Bold.ttf"],
  [0x0e00, 0x0e7f, "Noto Sans Thai", "NotoSansThai-Bold.ttf"],
  [0x3040, 0x30ff, "Noto Sans JP", "NotoSansJP-Bold.ttf"],
  [0x1100, 0x11ff, "Noto Sans KR", "NotoSansKR-Bold.ttf"],
  [0xac00, 0xd7af, "Noto Sans KR", "NotoSansKR-Bold.ttf"],
  [0x4e00, 0x9fff, "Noto Sans SC", "NotoSansSC-Bold.ttf"],
  [0x3400, 0x4dbf, "Noto Sans SC", "NotoSansSC-Bold.ttf"],
];

/** The Noto font file for text mostly in another script, or null (then the chosen font is used). */
export function scriptFont(text: string): { family: string; file: string } | null {
  const counts = new Map<string, number>();
  const families = new Map<string, string>();
  for (const ch of chars(text)) {
    const cp = ch.codePointAt(0)!;
    for (const [lo, hi, family, file] of SCRIPT_FONTS) {
      if (cp >= lo && cp <= hi) {
        counts.set(file, (counts.get(file) ?? 0) + 1);
        families.set(file, family);
        break;
      }
    }
  }
  if (!counts.size) return null;
  let best = "";
  let n = -1;
  for (const [file, c] of counts) if (c > n) [best, n] = [file, c];
  let file = best;
  if (file === "NotoSansSC-Bold.ttf" && chars(text).some((c) => c.codePointAt(0)! >= 0x3040 && c.codePointAt(0)! <= 0x30ff)) file = "NotoSansJP-Bold.ttf";
  const letters = chars(text).filter((c) => /\p{L}/u.test(c)).length;
  if (n >= Math.max(1, letters * 0.3)) return { family: file === "NotoSansJP-Bold.ttf" ? "Noto Sans JP" : families.get(best)!, file };
  return null;
}

// --- paths ---------------------------------------------------------------------------------------------

export type Cmd = ["m", number, number] | ["l", number, number] | ["b", number, number, number, number, number, number];

export function roundedRect(x0: number, y0: number, x1: number, y1: number, r: number, tail = false): Cmd[] {
  r = Math.max(0, Math.min(r, (x1 - x0) / 2, (y1 - y0) / 2));
  const k = r * BEZIER_K;
  const path: Cmd[] = [["m", x0 + r, y0], ["l", x1 - r, y0]];
  if (r) path.push(["b", x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r]);
  path.push(["l", x1, y1 - r]);
  if (r) path.push(["b", x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1]);
  if (tail) {
    const w = x1 - x0;
    const tw = Math.min(w * 0.3, 90.0);
    const th = tw * 0.7;
    const cx = x0 + w * 0.38;
    path.push(["l", cx + tw / 2, y1], ["l", cx - tw * 0.15, y1 + th], ["l", cx - tw / 2, y1]);
  }
  path.push(["l", x0 + r, y1]);
  if (r) path.push(["b", x0 + r - k, y1, x0, y1 - r + k, x0, y1 - r]);
  path.push(["l", x0, y0 + r]);
  if (r) path.push(["b", x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0]);
  return path;
}

export function boxPath(lay: TextLayout, box: { padding: number; radius: number; tail: boolean }): Cmd[] {
  const p = box.padding;
  return roundedRect(-lay.blockW / 2 - p, -lay.blockH / 2 - p, lay.blockW / 2 + p, lay.blockH / 2 + p, box.radius, box.tail);
}

export function scalePath(path: Cmd[], k: number): Cmd[] {
  return path.map((c) => [c[0], ...c.slice(1).map((v) => (v as number) * k)] as Cmd);
}

export type Pt = [number, number];

export function shapeLines(shape: string, w: number, h: number): Pt[][] {
  const hw = w / 2;
  const hh = h / 2;
  if (shape === "rect") return [[[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh], [-hw, -hh]]];
  if (shape === "circle") {
    const n = 64;
    const pts: Pt[] = [];
    for (let i = 0; i <= n; i++) pts.push([hw * Math.cos((2 * Math.PI * i) / n - Math.PI / 2), hh * Math.sin((2 * Math.PI * i) / n - Math.PI / 2)]);
    return [pts];
  }
  if (shape === "underline" || shape === "highlight") return [[[-hw, 0], [hw, 0]]];
  if (shape === "arrow") {
    const head = Math.min(w * 0.3, h);
    return [[[-hw, 0], [hw, 0]], [[hw - head, -hh], [hw, 0], [hw - head, hh]]];
  }
  if (shape === "check") return [[[-hw, 0], [-w / 6, hh], [hw, -hh]]];
  if (shape === "cross") return [[[-hw, -hh], [hw, hh]], [[hw, -hh], [-hw, hh]]];
  throw new Error(`unknown shape ${shape}`);
}

/** A shape mirrored about its centre, before it is turned (overlays.py flip_lines). */
export function flipLines(lines: Pt[][], flipX: boolean, flipY: boolean): Pt[][] {
  if (!flipX && !flipY) return lines;
  const sx = flipX ? -1 : 1;
  const sy = flipY ? -1 : 1;
  return lines.map((line) => line.map(([x, y]) => [x * sx, y * sy] as Pt));
}

export function shapeWidth(shape: string, thickness: number, h: number): number {
  return shape === "highlight" ? h : thickness;
}

const dist = (a: Pt, b: Pt) => Math.hypot(b[0] - a[0], b[1] - a[1]);

export function partial(lines: Pt[][], frac: number): Pt[][] {
  if (frac >= 1) return lines;
  let total = 0;
  for (const pl of lines) for (let i = 1; i < pl.length; i++) total += dist(pl[i - 1], pl[i]);
  let left = total * Math.max(0, frac);
  const out: Pt[][] = [];
  for (const pl of lines) {
    if (left <= 0) break;
    const part: Pt[] = [pl[0]];
    for (let i = 1; i < pl.length; i++) {
      const a = pl[i - 1];
      const b = pl[i];
      const d = dist(a, b);
      if (d <= left) {
        part.push(b);
        left -= d;
      } else {
        const f = d ? left / d : 0;
        part.push([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]);
        left = 0;
        break;
      }
    }
    if (part.length > 1) out.push(part);
  }
  return out;
}

export function segments(lines: Pt[][]): [Pt, Pt][] {
  const out: [Pt, Pt][] = [];
  for (const pl of lines) for (let i = 1; i < pl.length; i++) out.push([pl[i - 1], pl[i]]);
  return out;
}

export function mixHex(a: string, b: string, f: number): string {
  const ca = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const cb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return "#" + ca.map((x, i) => Math.floor(x + (cb[i] - x) * f + 0.5).toString(16).toUpperCase().padStart(2, "0")).join("");
}

export function gradientBands(lay: TextLayout, top: string, bottom: string): [number, number, string][] {
  const out: [number, number, string][] = [];
  const y0 = -lay.blockH / 2;
  const step = lay.blockH / GRADIENT_BANDS;
  for (let k = 0; k < GRADIENT_BANDS; k++) out.push([y0 + k * step, y0 + (k + 1) * step, mixHex(top, bottom, (k + 0.5) / GRADIENT_BANDS)]);
  return out;
}

// --- motion --------------------------------------------------------------------------------------------

export interface Key {
  t: number;
  dx: number;
  dy: number;
  s: number;
  rot: number;
  alpha: number;
  chars: number;
  draw: number;
}

export interface Motion {
  start: number;
  end: number;
  keys: Key[];
  fadeIn: [number, number] | null;
  fadeOut: [number, number] | null;
}

const LERPED = ["dx", "dy", "s", "rot", "alpha"] as const;

export function at(mo: Motion, t: number): Key {
  const ks = mo.keys;
  if (t <= ks[0].t) return ks[0];
  for (let i = 1; i < ks.length; i++) {
    const a = ks[i - 1];
    const b = ks[i];
    if (t < b.t) {
      const f = (t - a.t) / (b.t - a.t);
      const k: Key = { ...a, t };
      for (const n of LERPED) k[n] = a[n] + (b[n] - a[n]) * f;
      return k;
    }
  }
  return ks[ks.length - 1];
}

function interp(pts: [number, number][], u: number): number {
  if (u <= pts[0][0]) return pts[0][1];
  for (let i = 1; i < pts.length; i++) {
    const [u0, v0] = pts[i - 1];
    const [u1, v1] = pts[i];
    if (u <= u1) return u1 === u0 ? v0 : v0 + ((v1 - v0) * (u - u0)) / (u1 - u0);
  }
  return pts[pts.length - 1][1];
}

export interface MotionItem {
  start: number;
  duration: number;
  transform: { x?: number; y?: number; scale?: number; rotation: number; opacity: number };
  keyframes?: Keyframes;
  animation?: { in: { id: string; duration: number } | null; out: { id: string; duration: number } | null; loop: { id: string; duration: number } | null };
  drawOn?: number;
}

export function motion(item: MotionItem, canvasW: number, canvasH: number, height: number, nChars = 0): Motion {
  const t0 = grid(item.start);
  const t1 = grid(item.start + item.duration);
  const total = Math.max(t1 - t0, 1 / GRID);
  const anim = item.animation ?? { in: null, out: null, loop: null }; // video items move by keyframes only
  let dIn = anim.in ? anim.in.duration : 0;
  let dOut = anim.out ? anim.out.duration : 0;
  if (dIn + dOut > total) {
    const f = total / (dIn + dOut);
    dIn *= f;
    dOut *= f;
  }
  const parts: Record<"dx" | "dy" | "s" | "rot" | "alpha", [number, number][][]> = { dx: [], dy: [], s: [], rot: [], alpha: [] };
  const breaks = new Set<number>([0, total]);
  let fadeIn: [number, number] | null = null;
  let fadeOut: [number, number] | null = null;
  const add = (ch: keyof typeof parts, pts: [number, number][]) => {
    parts[ch].push(pts);
    for (const [u] of pts) breaks.add(u);
  };
  const sx = SLIDE_X * canvasW;
  const sy = SLIDE_Y * canvasH;
  const slide: Record<string, [number, number]> = { "slide-left": [sx, 0], "slide-right": [-sx, 0], "slide-up": [0, sy], "slide-down": [0, -sy] };
  let typing = 0;
  if (anim.in) {
    const a = anim.in.id;
    if (a === "pop") {
      add("s", [[0, POP_FROM], [dIn, 1]]);
      fadeIn = [0, dIn / 2];
    } else if (a in slide) {
      const [dx, dy] = slide[a];
      add("dx", [[0, dx], [dIn, 0]]);
      add("dy", [[0, dy], [dIn, 0]]);
      fadeIn = [0, dIn];
    } else if (a === "typewriter") typing = dIn;
    else fadeIn = [0, dIn];
  }
  if (anim.out) {
    const a = anim.out.id.replace(/-out$/, "");
    const b = total - dOut;
    if (a === "pop") {
      add("s", [[b, 1], [total, POP_FROM]]);
      fadeOut = [b + dOut / 2, total];
    } else if (a in slide) {
      const [dx, dy] = slide[a];
      add("dx", [[b, 0], [total, -dx]]);
      add("dy", [[b, 0], [total, -dy]]);
      fadeOut = [b, total];
    } else fadeOut = [b, total];
  }
  if (fadeIn) add("alpha", [[fadeIn[0], 0], [fadeIn[1], 1]]);
  if (fadeOut) add("alpha", [[fadeOut[0], 1], [fadeOut[1], 0]]);
  if (anim.loop) {
    const period = anim.loop.duration;
    const n = Math.floor((total / period) * LOOP_STEPS + 1e-9);
    const us: number[] = [];
    for (let k = 0; k <= n; k++) us.push((k * period) / LOOP_STEPS);
    us.push(total);
    if (anim.loop.id === "bounce") {
      const hop = BOUNCE * height;
      add("dy", us.map((u) => [u, -hop * Math.abs(Math.sin((Math.PI * u) / period))]));
    } else add("rot", us.map((u) => [u, WIGGLE * Math.sin((2 * Math.PI * u) / period)]));
  }
  const drawOn = item.drawOn ?? 0;
  if (drawOn > 0) for (let k = 1; k * DRAW_STEP < Math.min(drawOn, total); k++) breaks.add(k * DRAW_STEP);
  if (typing > 0 && nChars > 1) for (let i = 1; i < nChars; i++) breaks.add((typing * i) / nChars);

  // Keyframes (Advanced mode) set the item's own position, size, turn and opacity over time; the animations
  // above still play on top of them.
  const [kx, ky, kscale, krot, kop] = CHANNELS.map((c) => keyed(item.keyframes, c));
  for (const ch of [kx, ky, kscale, krot, kop]) if (ch) for (const u of points(ch, total)) breaks.add(u);

  const set = new Set<number>([t0, t1]);
  for (const u of breaks) if (u >= 0 && u <= total + 1e-9) set.add(grid(t0 + u));
  const times = [...set].filter((t) => t >= t0 && t <= t1).sort((a, b) => a - b);
  const tr = item.transform;
  const bx = tr.x ?? 0.5;
  const by = tr.y ?? 0.5;
  const bs = tr.scale ?? 1;
  const sum = (ps: [number, number][][], u: number) => ps.reduce((acc, p) => acc + interp(p, u), 0);
  const prod = (ps: [number, number][][], u: number) => ps.reduce((acc, p) => acc * interp(p, u), 1);
  const keys: Key[] = times.map((t) => {
    const u = t - t0;
    const rotation = krot ? valueAt(krot, u, tr.rotation) : tr.rotation;
    const opacity = kop ? valueAt(kop, u, tr.opacity) : tr.opacity;
    const key: Key = {
      t,
      dx: sum(parts.dx, u) + (kx ? (valueAt(kx, u, bx) - bx) * canvasW : 0),
      dy: sum(parts.dy, u) + (ky ? (valueAt(ky, u, by) - by) * canvasH : 0),
      s: (parts.s.length ? prod(parts.s, u) : 1) * (kscale ? valueAt(kscale, u, bs) / bs : 1),
      rot: rotation + sum(parts.rot, u),
      alpha: opacity * (parts.alpha.length ? prod(parts.alpha, u) : 1),
      chars: -1,
      draw: 1,
    };
    if (typing > 0 && nChars > 0) key.chars = u >= typing - 1e-9 ? nChars : Math.min(nChars, Math.floor((nChars * u) / typing + 1e-9) + 1);
    if (drawOn > 0) key.draw = Math.min(1, ((Math.floor(u / DRAW_STEP + 1e-9) + 1) * DRAW_STEP) / drawOn);
    return key;
  });
  const absolute = (span: [number, number] | null): [number, number] | null => (span ? [grid(t0 + span[0]), grid(t0 + span[1])] : null);
  return { start: t0, end: t1, keys, fadeIn: absolute(fadeIn), fadeOut: absolute(fadeOut) };
}

// --- slices: what libass draws between two keys ---------------------------------------------------------

export interface Slice {
  t0: number;
  t1: number;
  p0: Pt;
  p1: Pt;
  org: Pt;
  s0: number;
  s1: number;
  r0: number;
  r1: number;
  a0: number;
  a1: number;
  chars: number;
  draw: number;
}

export function slices(mo: Motion, centre: Pt, offset: Pt, scale: number): Slice[] {
  const out: Slice[] = [];
  const [cx, cy] = centre;
  for (let i = 1; i < mo.keys.length; i++) {
    const a = mo.keys[i - 1];
    const b = mo.keys[i];
    const org: Pt = [cx + a.dx, cy + a.dy];
    const rad = (a.rot * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const anchor = (k: Key): Pt => {
      const vx = cx + k.dx - org[0];
      const vy = cy + k.dy - org[1];
      const bx = org[0] + vx * cos + vy * sin;
      const by = org[1] - vx * sin + vy * cos;
      return [bx + offset[0] * scale * k.s, by + offset[1] * scale * k.s];
    };
    out.push({ t0: a.t, t1: b.t, p0: anchor(a), p1: anchor(b), org, s0: a.s, s1: b.s, r0: a.rot, r1: b.rot, a0: a.alpha, a1: b.alpha, chars: a.chars, draw: a.draw });
  }
  return out;
}

/** The slice showing at time t (start included, end not), as libass picks events. */
export function sliceAt(list: Slice[], t: number): Slice | null {
  for (const s of list) if (t >= s.t0 && t < s.t1) return s;
  return null;
}

/** A slice's values at time t: straight-line position, scale, turn and fade, as libass's \move and \t. */
export function sliceValues(s: Slice, t: number): { p: Pt; s: number; r: number; a: number } {
  const ms = Math.floor((s.t1 - s.t0) * 1000 + 0.5);
  // libass works in whole milliseconds from the event's start
  const f = ms > 0 ? Math.min(1, Math.max(0, Math.floor((t - s.t0) * 1000) / ms)) : 0;
  return { p: [s.p0[0] + (s.p1[0] - s.p0[0]) * f, s.p0[1] + (s.p1[1] - s.p0[1]) * f], s: s.s0 + (s.s1 - s.s0) * f, r: s.r0 + (s.r1 - s.r0) * f, a: s.a0 + (s.a1 - s.a0) * f };
}
