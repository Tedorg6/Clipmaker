// Drawing text, stickers, pictures, shapes and progress bars on the preview, exactly as the export makes them.
//
// Text follows libass, from the same slices the export writes as ASS events (overlays.ts): each line sits at its
// anchor, turns around the slice's origin, grows by the slice's scale. Outline and shadow sizes don't grow with
// the animation's scale (libass doesn't scale \bord or \shad), letter spacing does, and the shadow's offset is
// on screen, not turned. The outline is cut away under the letters (libass's "fix outline"), so a fading or
// see-through fill never shows the outline through it. Pictures follow ffmpeg: sized, turned around their middle,
// scaled, then faded. Everything is in the clip's own pixels; the caller scales the canvas to the preview.
import type { CaptionLayout, RegistryEntry } from "../api/client";
import { LAYER, VIDEO_WHITE } from "../content/colors";
import { bank, emojiUrl, fontRefFor } from "./assets";
import { itemDuration, type Doc, type ImageItem, type OverlayItem, type ProgressItem, type ShapeItem, type StickerItem, type TextItem, type VideoItem } from "./doc";
import { insetPictures } from "./inset";
import { pipPad, pipSize } from "./layouts";
import { overlayTracks } from "./overlay-ops";
import * as ov from "./overlays";

export type Env = {
  fonts: RegistryEntry[];
  stickers: Map<string, string>;
  /** The <video> showing an inset (from the preview engine), null until it has a picture. */
  video?: (id: string) => HTMLVideoElement | null;
  /** The size of the video an inset plays (the original's, not the light copy's). */
  mediaSize?: (it: VideoItem) => [number, number];
};

/** Where an item is on screen at a moment: its middle, its size before turning, and its turn (degrees). */
export type Box = { id: string; cx: number; cy: number; w: number; h: number; rot: number; movable: boolean };

const rad = (deg: number) => (deg * Math.PI) / 180;

function turnAround(p: ov.Pt, org: ov.Pt, deg: number): ov.Pt {
  const c = Math.cos(rad(deg));
  const s = Math.sin(rad(deg));
  const vx = p[0] - org[0];
  const vy = p[1] - org[1];
  return [org[0] + vx * c - vy * s, org[1] + vx * s + vy * c];
}

/** Items bottom to top, as the export draws them (hidden tracks left out). */
export function itemsInOrder(doc: Doc): OverlayItem[] {
  return overlayTracks(doc).filter((t) => !t.hidden).flatMap((t) => t.items).filter((it) => ov.grid(it.start) < ov.grid(Math.min(it.start + it.duration, doc.duration)));
}

type Layer = { kind: "overlay"; item: OverlayItem } | { kind: "inset"; item: VideoItem };

/** Layers and inset videos bottom to top, in the tracks' order, as the export lays them (overlay_export.plan). */
export function layersInOrder(doc: Doc): Layer[] {
  const out: Layer[] = [];
  const shown = new Set(itemsInOrder(doc));
  for (const t of doc.tracks) {
    if (t.hidden) continue;
    if (t.kind === "overlay") for (const it of t.items) if (shown.has(it)) out.push({ kind: "overlay", item: it });
    if (t.kind === "video" && !t.main) for (const it of t.items) out.push({ kind: "inset", item: it });
  }
  return out;
}

// --- text ----------------------------------------------------------------------------------------------

type TextPrep = { lay: ov.TextLayout; mo: ov.Motion; centre: ov.Pt; face: string; S: number };

const prepCache = new WeakMap<TextItem, { doc: Doc; prep: TextPrep | null }>();

export function prepText(item: TextItem, doc: Doc, env: Env): TextPrep | null {
  const cached = prepCache.get(item);
  if (cached && cached.doc.canvas === doc.canvas && cached.prep) return cached.prep;
  const shown = ov.displayText(item.text, item.style.uppercase);
  const ref = fontRefFor(item.style.font, shown, doc, env.fonts);
  if (!ref) return null;
  const m = bank.metrics(ref, shown);
  const face = bank.face(ref);
  if (!m || !face) return null;
  const W = doc.canvas.width;
  const H = doc.canvas.height;
  const lay = ov.layoutText(item.text, item.style, W, m);
  const S = item.transform.scale;
  const mo = ov.motion(item, W, H, lay.blockH * S, ov.textChars(lay));
  const prep = { lay, mo, centre: [item.transform.x * W, item.transform.y * H] as ov.Pt, face, S };
  prepCache.set(item, { doc, prep });
  return prep;
}

let scratch: HTMLCanvasElement | null = null;

export function scratchFor(main: HTMLCanvasElement): CanvasRenderingContext2D {
  if (!scratch) scratch = document.createElement("canvas");
  if (scratch.width !== main.width || scratch.height !== main.height) {
    scratch.width = main.width;
    scratch.height = main.height;
  }
  const c = scratch.getContext("2d")!;
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.globalCompositeOperation = "source-over";
  c.globalAlpha = 1;
  c.clearRect(0, 0, scratch.width, scratch.height);
  return c;
}

export function blit(ctx: CanvasRenderingContext2D, alpha: number): void {
  if (alpha <= 0 || !scratch) return;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = Math.min(1, alpha);
  ctx.drawImage(scratch, 0, 0);
  ctx.restore();
}

/** Turn the context around `org` by `deg` and shift by `shift` (on screen, not turned), in canvas units. */
function place(c: CanvasRenderingContext2D, k: number, org: ov.Pt, deg: number, shift: ov.Pt = [0, 0]): void {
  c.setTransform(k, 0, 0, k, 0, 0);
  c.translate(shift[0], shift[1]);
  c.translate(org[0], org[1]);
  c.rotate(rad(deg));
  c.translate(-org[0], -org[1]);
}

function pathOf(c: CanvasRenderingContext2D, cmds: ov.Cmd[]): void {
  c.beginPath();
  for (const cmd of cmds) {
    if (cmd[0] === "m") {
      c.closePath();
      c.moveTo(cmd[1], cmd[2]);
    } else if (cmd[0] === "l") c.lineTo(cmd[1], cmd[2]);
    else c.bezierCurveTo(cmd[1], cmd[2], cmd[3], cmd[4], cmd[5], cmd[6]);
  }
  c.closePath();
}

function drawText(ctx: CanvasRenderingContext2D, item: TextItem, doc: Doc, env: Env, t: number, k: number): boolean {
  const p = prepText(item, doc, env);
  if (!p) return false;
  const { lay, mo, centre, face, S } = p;
  if (t < mo.start || t >= mo.end) return true;
  const st = item.style;
  const block = ov.sliceAt(ov.slices(mo, centre, [0, 0], S), t);
  if (!block) return true;
  const bv = ov.sliceValues(block, t);
  if (st.box) {
    const c = scratchFor(ctx.canvas);
    place(c, k, block.org, bv.r);
    c.translate(bv.p[0], bv.p[1]);
    c.scale(bv.s, bv.s);
    pathOf(c, ov.scalePath(ov.boxPath(lay, st.box), S));
    c.fillStyle = st.box.color;
    c.fill();
    blit(ctx, st.box.opacity * bv.a);
  }
  const bord = st.stroke.width * S;
  const sh = st.shadow;
  let before = 0;
  lay.lines.forEach((line, i) => {
    const count = ov.chars(line).length;
    const startAt = before;
    before += count;
    if (!line.trim()) return;
    const sl = ov.sliceAt(ov.slices(mo, centre, ov.lineAnchor(lay, i), S), t);
    if (!sl) return;
    const shown = sl.chars < 0 ? count : Math.max(0, Math.min(count, sl.chars - startAt));
    if (shown === 0) return;
    const v = ov.sliceValues(sl, t);
    const fs = lay.size * S * v.s; // the line's height, as libass sizes it
    const font = `${fs * lay.emScale}px "${face}"`;
    const spacing = st.letterSpacing * S * v.s;
    const visible = ov.chars(line).slice(0, shown).join("");
    const setup = (c: CanvasRenderingContext2D) => {
      c.font = font;
      c.letterSpacing = `${spacing}px`;
      c.fontKerning = "normal";
      c.textBaseline = "alphabetic";
      c.textAlign = "left";
      c.lineJoin = "round";
      c.miterLimit = 2;
    };
    const measure = scratchFor(ctx.canvas);
    setup(measure);
    measure.setTransform(1, 0, 0, 1, 0, 0);
    const full = measure.measureText(line).width;
    const x0 = lay.align === "left" ? v.p[0] : lay.align === "right" ? v.p[0] - full : v.p[0] - full / 2;
    const y0 = v.p[1] - fs / 2 + lay.ascent * fs;
    if (sh && sh.opacity > 0) {
      const c = scratchFor(ctx.canvas);
      place(c, k, sl.org, v.r, [sh.x * S, sh.y * S]);
      setup(c);
      c.fillStyle = sh.color;
      c.strokeStyle = sh.color;
      if (bord > 0) {
        c.lineWidth = bord * 2;
        c.strokeText(visible, x0, y0);
      }
      c.fillText(visible, x0, y0);
      blit(ctx, sh.opacity * v.a);
    }
    const c = scratchFor(ctx.canvas);
    place(c, k, sl.org, v.r);
    setup(c);
    if (bord > 0) {
      c.lineWidth = bord * 2;
      c.strokeStyle = st.stroke.color;
      c.strokeText(visible, x0, y0);
      c.globalCompositeOperation = "destination-out";
      c.fillStyle = LAYER.black; // only cuts away: any solid color
      c.fillText(visible, x0, y0);
      c.globalCompositeOperation = "source-over";
    }
    if (!st.fill2) {
      c.fillStyle = st.fill;
      c.fillText(visible, x0, y0);
    }
    blit(ctx, v.a);
    if (st.fill2) {
      // The gradient, painted through the letters: the same bands the export draws.
      const g = scratchFor(ctx.canvas);
      place(g, k, sl.org, v.r);
      setup(g);
      g.fillStyle = LAYER.white; // a stencil for the bands
      g.fillText(visible, x0, y0);
      g.globalCompositeOperation = "source-atop"; // each band paints the letters under it and keeps the rest
      place(g, k, block.org, bv.r);
      g.translate(bv.p[0], bv.p[1]);
      g.scale(bv.s, bv.s);
      const margin = lay.size * 0.5;
      // The first and last bands reach into the margin, so a letter poking out of the block keeps the end colors
      // (the export's band picture does the same).
      const bands = ov.gradientBands(lay, st.fill, st.fill2);
      bands.forEach(([b0, b1, color], i) => {
        const top = i === 0 ? b0 - margin : b0;
        const bottom = i === bands.length - 1 ? b1 + margin : b1;
        g.fillStyle = color;
        g.fillRect((-lay.blockW / 2 - margin) * S, top * S, (lay.blockW + 2 * margin) * S, (bottom - top) * S);
      });
      blit(ctx, v.a);
    }
  });
  return true;
}

// --- shapes and bars -------------------------------------------------------------------------------------

function shapeMotion(item: ShapeItem, doc: Doc) {
  const S = item.transform.scale;
  const w = item.width * S;
  const h = item.height * S;
  return { S, w, h, mo: ov.motion(item, doc.canvas.width, doc.canvas.height, h), centre: [item.transform.x * doc.canvas.width, item.transform.y * doc.canvas.height] as ov.Pt };
}

function drawShape(ctx: CanvasRenderingContext2D, item: ShapeItem, doc: Doc, t: number, k: number): void {
  const { S, w, h, mo, centre } = shapeMotion(item, doc);
  if (t < mo.start || t >= mo.end) return;
  const sl = ov.sliceAt(ov.slices(mo, centre, [0, 0], 1), t);
  if (!sl) return;
  const v = ov.sliceValues(sl, t);
  const segs = ov.segments(ov.partial(ov.flipLines(ov.shapeLines(item.shape, w, h), item.transform.flipX, item.transform.flipY), sl.draw));
  if (!segs.length) return;
  const c = scratchFor(ctx.canvas);
  place(c, k, sl.org, v.r);
  c.translate(v.p[0], v.p[1]);
  c.beginPath();
  for (const [a, b] of segs) {
    c.moveTo(a[0] * v.s, a[1] * v.s);
    c.lineTo(b[0] * v.s, b[1] * v.s);
  }
  c.lineWidth = ov.shapeWidth(item.shape, item.thickness * S, h);
  c.lineCap = "round";
  c.lineJoin = "round";
  c.strokeStyle = item.color;
  c.stroke();
  blit(ctx, (item.shape === "highlight" ? ov.HIGHLIGHT_OPACITY : 1) * v.a);
}

function drawProgress(ctx: CanvasRenderingContext2D, item: ProgressItem, doc: Doc, t: number, k: number): void {
  const t0 = ov.grid(item.start);
  const t1 = ov.grid(item.start + item.duration);
  if (t < t0 || t >= t1) return;
  const W = doc.canvas.width;
  const th = item.thickness;
  const y = item.position === "top" ? 0 : doc.canvas.height - th;
  const ms = Math.floor((t1 - t0) * 1000 + 0.5);
  const f = ms > 0 ? Math.min(1, Math.floor((t - t0) * 1000) / ms) : 1;
  const op = item.transform.opacity;
  ctx.save();
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.globalAlpha = item.trackOpacity * op;
  ctx.fillStyle = item.trackColor;
  ctx.fillRect(0, y, W, th);
  ctx.globalAlpha = op;
  ctx.fillStyle = item.color;
  ctx.fillRect(0, y, W * f, th);
  ctx.restore();
}

// --- pictures --------------------------------------------------------------------------------------------

type Pic = { img: HTMLImageElement; w: number; h: number; mo: ov.Motion; centre: ov.Pt };

function picture(item: StickerItem | ImageItem, doc: Doc, env: Env): Pic | null {
  const S = item.transform.scale;
  let url: string | null;
  if (item.type === "sticker") url = emojiUrl(item.emoji, env.stickers);
  else {
    const a = doc.assets[item.assetId];
    url = a && a.libraryId != null ? `/api/assets/${a.libraryId}/file` : null;
  }
  if (!url) return null;
  const img = bank.image(url);
  if (!img) return null;
  const w = item.type === "sticker" ? item.size * S : item.width * S;
  const h = item.type === "sticker" ? w : (w * img.naturalHeight) / Math.max(1, img.naturalWidth);
  const mo = ov.motion(item, doc.canvas.width, doc.canvas.height, h);
  return { img, w, h, mo, centre: [item.transform.x * doc.canvas.width, item.transform.y * doc.canvas.height] };
}

function drawPicture(ctx: CanvasRenderingContext2D, item: StickerItem | ImageItem, doc: Doc, env: Env, t: number, k: number): boolean {
  const p = picture(item, doc, env);
  if (!p) return false;
  const { img, w, h, mo, centre } = p;
  if (t < mo.start || t >= mo.end - 0.001) return true;
  const key = ov.at(mo, t);
  if (key.alpha <= 0) return true;
  ctx.save();
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.translate(centre[0] + key.dx, centre[1] + key.dy);
  ctx.rotate(rad(key.rot));
  ctx.scale(item.transform.flipX ? -1 : 1, item.transform.flipY ? -1 : 1); // ffmpeg flips before it turns
  ctx.globalAlpha = Math.min(1, key.alpha);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, (-w * key.s) / 2, (-h * key.s) / 2, w * key.s, h * key.s);
  ctx.restore();
  return true;
}

// --- inset videos ----------------------------------------------------------------------------------------

type PipDoc = NonNullable<VideoItem["pip"]>;
const DEFAULT_PIP: PipDoc = { region: null, width: 0.38, radius: 28, borderWidth: 0, borderColor: VIDEO_WHITE, shadow: true };
type InsetPics = { mask: HTMLCanvasElement; over: HTMLCanvasElement | null; under: HTMLCanvasElement | null; pad: number };
const insetPics = new Map<string, InsetPics>();
let boxCanvas: HTMLCanvasElement | null = null;
let insetCanvas: HTMLCanvasElement | null = null;

function canvasOf(data: Uint8ClampedArray, w: number, h: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  c.getContext("2d")!.putImageData(new ImageData(new Uint8ClampedArray(data), w, h), 0, 0);
  return c;
}

function cleared(c: HTMLCanvasElement, w: number, h: number): CanvasRenderingContext2D {
  if (c.width !== w || c.height !== h) {
    c.width = w;
    c.height = h;
  }
  const x = c.getContext("2d")!;
  x.setTransform(1, 0, 0, 1, 0, 0);
  x.globalCompositeOperation = "source-over";
  x.globalAlpha = 1;
  x.clearRect(0, 0, w, h);
  return x;
}

/** The rounded mask, border ring and shadow of an inset box (inset.ts, the export's pictures), kept by size. */
function picsFor(bw: number, bh: number, pip: PipDoc, W: number): InsetPics {
  const pad = pipPad(pip, W);
  const key = [bw, bh, pip.radius, pip.borderWidth, pip.borderColor, pip.shadow, W, pad].join("|");
  let p = insetPics.get(key);
  if (!p) {
    const pics = insetPictures(bw, bh, pip.radius, pip.borderWidth, pip.borderColor, pip.shadow, W, pad);
    p = {
      mask: canvasOf(pics.mask, bw, bh),
      over: pics.over ? canvasOf(pics.over, bw, bh) : null,
      under: pics.under ? canvasOf(pics.under, bw + 2 * pics.pad, bh + 2 * pics.pad) : null,
      pad: pics.pad,
    };
    if (insetPics.size >= 8) insetPics.delete(insetPics.keys().next().value!);
    insetPics.set(key, p);
  }
  return p;
}

/** An inset video as motion_export.inset_chains makes it: its part of the picture in the box, flipped, cut to the
 * rounded shape, its border over it and its shadow under it; then grown, turned and faded by its keys. */
function drawInset(ctx: CanvasRenderingContext2D, item: VideoItem, doc: Doc, env: Env, t: number, k: number): boolean {
  const W = doc.canvas.width;
  const H = doc.canvas.height;
  const tr = item.transform;
  const pip = { ...DEFAULT_PIP, ...(item.pip ?? {}) };
  const v = env.video?.(item.id);
  const [mw, mh] = env.mediaSize?.(item) ?? (v ? [v.videoWidth, v.videoHeight] : [16, 9]);
  const { w: bw, h: bh, part } = pipSize(pip, mw, mh, W);
  const mo = ov.motion({ ...item, duration: itemDuration(item) }, W, H, bh * tr.scale);
  if (t < mo.start || t >= mo.end - 0.001 || t >= doc.duration) return true;
  if (!v) return false;
  const pics = picsFor(bw, bh, pip, W);
  const b = cleared((boxCanvas ??= document.createElement("canvas")), bw, bh);
  const sx = v.videoWidth / mw;
  const sy = v.videoHeight / mh;
  b.setTransform(tr.flipX ? -1 : 1, 0, 0, tr.flipY ? -1 : 1, tr.flipX ? bw : 0, tr.flipY ? bh : 0);
  b.imageSmoothingQuality = "high";
  b.drawImage(v, part[0] * sx, part[1] * sy, part[2] * sx, part[3] * sy, 0, 0, bw, bh);
  b.setTransform(1, 0, 0, 1, 0, 0);
  b.globalCompositeOperation = "destination-in";
  b.drawImage(pics.mask, 0, 0);
  b.globalCompositeOperation = "source-over";
  if (pics.over) b.drawImage(pics.over, 0, 0);
  const cw = bw + 2 * pics.pad;
  const ch = bh + 2 * pics.pad;
  const a = cleared((insetCanvas ??= document.createElement("canvas")), cw, ch);
  if (pics.under) a.drawImage(pics.under, 0, 0);
  a.drawImage(boxCanvas!, pics.pad, pics.pad);
  const key = ov.at(mo, t);
  if (key.alpha <= 0) return true;
  const S = tr.scale * key.s;
  ctx.save();
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.translate(tr.x * W + key.dx, tr.y * H + key.dy);
  ctx.rotate(rad(key.rot));
  ctx.globalAlpha = Math.min(1, key.alpha);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(insetCanvas!, (-cw * S) / 2, (-ch * S) / 2, cw * S, ch * S);
  ctx.restore();
  return true;
}

// --- the whole layer ---------------------------------------------------------------------------------------

/** Draw every visible item at time `t`. `k` is canvas pixels per clip pixel. Returns false while something
 * is still loading (the caller draws again when it arrives). */
export function drawOverlays(ctx: CanvasRenderingContext2D, doc: Doc, t: number, env: Env, k: number): boolean {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  let complete = true;
  for (const layer of layersInOrder(doc)) {
    if (layer.kind === "inset") {
      complete = drawInset(ctx, layer.item, doc, env, t, k) && complete;
      continue;
    }
    const it = layer.item;
    if (it.type === "text") complete = drawText(ctx, it, doc, env, t, k) && complete;
    else if (it.type === "shape") drawShape(ctx, it, doc, t, k);
    else if (it.type === "progress") drawProgress(ctx, it, doc, t, k);
    else complete = drawPicture(ctx, it, doc, env, t, k) && complete;
  }
  return complete;
}

/** The emoji above captions, as the export makes them: stickers that pop in (compiler.caption_pictures). */
export function captionEmojiItems(lay: CaptionLayout | null): StickerItem[] {
  if (!lay) return [];
  return lay.emoji.map((e, i) => ({
    id: `caption-emoji-${i}`, type: "sticker", start: e.start, duration: e.end - e.start, emoji: e.char, size: e.size,
    transform: { x: e.x / lay.width, y: e.y / lay.height, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false },
    keyframes: {}, animation: { in: { id: "pop", duration: 0.15 }, out: null, loop: null },
  }) as unknown as StickerItem);
}

export function drawCaptionEmoji(ctx: CanvasRenderingContext2D, doc: Doc, lay: CaptionLayout | null, t: number, env: Env, k: number): boolean {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  let complete = true;
  for (const it of captionEmojiItems(lay)) complete = drawPicture(ctx, it, doc, env, t, k) && complete;
  return complete;
}

/** For the selection frame: a moment when the item is at rest, outside its coming-in and going-out
 * animations, as near `t` as possible. */
function restTime(item: OverlayItem, t: number): number {
  const a = item.animation;
  const end = item.start + item.duration;
  const lo = item.start + Math.min(item.duration / 2, a.in && a.in.id !== "typewriter" ? a.in.duration : 0);
  const hi = Math.max(lo, end - Math.min(item.duration / 2, a.out ? a.out.duration : 0) - 0.01);
  return Math.min(hi, Math.max(lo, t));
}

/** Where an item is at time `t`, for selecting and handles. Null when it isn't showing then. With `anyTime`,
 * where it sits at rest nearest `t` (for the selected item's frame). */
export function boxOf(item: OverlayItem, doc: Doc, env: Env, t0: number, anyTime = false): Box | null {
  const t = anyTime ? restTime(item, t0) : t0;
  const W = doc.canvas.width;
  const H = doc.canvas.height;
  const tr = item.transform;
  if (item.type === "progress") {
    if (!anyTime && (t < item.start || t >= item.start + item.duration)) return null;
    return { id: item.id, cx: W / 2, cy: item.position === "top" ? item.thickness / 2 : H - item.thickness / 2, w: W, h: Math.max(item.thickness, 24), rot: 0, movable: false };
  }
  if (item.type === "text") {
    const p = prepText(item, doc, env);
    if (!p) return null;
    const when = anyTime ? Math.min(Math.max(t, p.mo.start), p.mo.end - 0.001) : t;
    if (when < p.mo.start || when >= p.mo.end) return null;
    const sl = ov.sliceAt(ov.slices(p.mo, p.centre, [0, 0], p.S), when);
    if (!sl) return null;
    const v = ov.sliceValues(sl, when);
    const pad = (item.style.box ? item.style.box.padding : 0) + item.style.stroke.width;
    const c = turnAround(v.p, sl.org, v.r);
    return { id: item.id, cx: c[0], cy: c[1], w: (p.lay.blockW + 2 * pad) * p.S * v.s, h: (p.lay.blockH + 2 * pad) * p.S * v.s, rot: v.r, movable: true };
  }
  if (item.type === "shape") {
    const { w, h, mo, centre } = shapeMotion(item, doc);
    const when = anyTime ? Math.min(Math.max(t, mo.start), mo.end - 0.001) : t;
    if (when < mo.start || when >= mo.end) return null;
    const key = ov.at(mo, when);
    const extra = ov.shapeWidth(item.shape, item.thickness * tr.scale, h);
    return { id: item.id, cx: centre[0] + key.dx, cy: centre[1] + key.dy, w: w * key.s + extra, h: (item.shape === "highlight" || item.shape === "underline" ? 0 : h * key.s) + extra, rot: key.rot, movable: true };
  }
  const p = picture(item, doc, env);
  if (!p) return null;
  const when = anyTime ? Math.min(Math.max(t, p.mo.start), p.mo.end - 0.002) : t;
  if (when < p.mo.start || when >= p.mo.end - 0.001) return null;
  const key = ov.at(p.mo, when);
  return { id: item.id, cx: p.centre[0] + key.dx, cy: p.centre[1] + key.dy, w: p.w * key.s, h: p.h * key.s, rot: key.rot, movable: true };
}

/** Where an inset video is on the frame at `t0` (any time it shows, with `anyTime`), as drawInset places it. */
export function insetBoxOf(item: VideoItem, doc: Doc, env: Env, t0: number, anyTime = false): Box | null {
  const W = doc.canvas.width;
  const H = doc.canvas.height;
  const tr = item.transform;
  const pip = { ...DEFAULT_PIP, ...(item.pip ?? {}) };
  const [mw, mh] = env.mediaSize?.(item) ?? [16, 9];
  const { w: bw, h: bh } = pipSize(pip, mw, mh, W);
  const mo = ov.motion({ ...item, duration: itemDuration(item) }, W, H, bh * tr.scale);
  const t = anyTime ? Math.min(Math.max(t0, mo.start), mo.end - 0.002) : t0;
  if (t < mo.start || t >= mo.end - 0.001) return null;
  const key = ov.at(mo, t);
  const S = tr.scale * key.s;
  return { id: item.id, cx: tr.x * W + key.dx, cy: tr.y * H + key.dy, w: bw * S, h: bh * S, rot: key.rot, movable: true };
}

/** Is the point (clip pixels) inside the turned box? */
export function inside(b: Box, x: number, y: number, slack = 0): boolean {
  const c = Math.cos(rad(-b.rot));
  const s = Math.sin(rad(-b.rot));
  const dx = x - b.cx;
  const dy = y - b.cy;
  const lx = dx * c - dy * s;
  const ly = dx * s + dy * c;
  return Math.abs(lx) <= b.w / 2 + slack && Math.abs(ly) <= b.h / 2 + slack;
}
