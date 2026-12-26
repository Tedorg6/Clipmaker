// Where each part of the source goes in a split, side-by-side or picture-in-picture layout: the same whole
// pixels as backend/timeline/layouts.py (checked against tests/golden/layout_cases.json), so the preview cuts
// exactly the rectangles the export does.
import { pyRound } from "./effects";

export type Rect = [number, number, number, number]; // x, y, width, height
export interface Region {
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface PipLike {
  region?: Region | null;
  width: number;
  shadow: boolean;
}

export const SHADOW_BLUR = 14;
export const SHADOW_Y = 10;
export const SHADOW_OPACITY = 0.55;

export const even = (v: number) => Math.max(2, pyRound(v / 2) * 2);

/** The two places in the frame: top and bottom (split) or left and right (side). */
export function slots(mode: string, split: number, outW: number, outH: number): [Rect, Rect] {
  if (mode === "side") {
    const a = even(outW * split);
    return [[0, 0, a, outH], [a, 0, outW - a, outH]];
  }
  const a = even(outH * split);
  return [[0, 0, outW, a], [0, a, outW, outH - a]];
}

export function regionPx(r: Region, srcW: number, srcH: number): Rect {
  const w = Math.max(2, Math.min(srcW, pyRound(r.w * srcW)));
  const h = Math.max(2, Math.min(srcH, pyRound(r.h * srcH)));
  const x = Math.min(Math.max(0, pyRound(r.x * srcW)), srcW - w);
  const y = Math.min(Math.max(0, pyRound(r.y * srcH)), srcH - h);
  return [x, y, w, h];
}

/** The part of a region that fills a slot of another shape, keeping its middle. */
export function cover(r: Region, srcW: number, srcH: number, slotW: number, slotH: number): Rect {
  const [x, y, w, h] = regionPx(r, srcW, srcH);
  const want = slotW / slotH;
  let cw = w;
  let ch = h;
  if (w / h > want) cw = Math.max(2, Math.min(w, pyRound(h * want)));
  else ch = Math.max(2, Math.min(h, pyRound(w / want)));
  return [x + Math.floor((w - cw) / 2), y + Math.floor((h - ch) / 2), cw, ch];
}

/** A top-to-bottom gradient, one pixel wide and `h` tall (RGBA): each row the mix at its middle, as the
 * export's picture (motion_export.gradient_png). */
export function gradientRows(color: string, color2: string, h: number): Uint8ClampedArray<ArrayBuffer> {
  const a = hex(color);
  const b = hex(color2);
  const out = new Uint8ClampedArray(h * 4);
  for (let y = 0; y < h; y++) {
    const f = (y + 0.5) / h;
    for (let c = 0; c < 3; c++) out[y * 4 + c] = Math.floor(a[c] + (b[c] - a[c]) * f + 0.5);
    out[y * 4 + 3] = 255;
  }
  return out;
}

function hex(color: string): [number, number, number] {
  const n = parseInt(color.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** The inset's box on the canvas at scale 1 and the part of the video in it. */
export function pipSize(pip: PipLike, srcW: number, srcH: number, canvasW: number): { w: number; h: number; part: Rect } {
  const part: Rect = pip.region ? regionPx(pip.region, srcW, srcH) : [0, 0, srcW, srcH];
  const w = even(pip.width * canvasW);
  return { w, h: even((w * part[3]) / part[2]), part };
}

export function pipPad(pip: PipLike, canvasW: number): number {
  return pip.shadow ? pyRound((SHADOW_BLUR * 3 * canvasW) / 1080 + (SHADOW_Y * canvasW) / 1080) : 0;
}

const r4 = (v: number) => Math.round(v * 1e4) / 1e4;

/** Starting boxes for a split or side-by-side layout, each in its slot's shape (so nothing is cut). Facecam +
 * gameplay starts with a small box in the top left corner, where webcams usually are, and the game in the
 * middle. */
export function defaultRegions(mode: "split" | "side", srcW: number, srcH: number, outW: number, outH: number, split: number, facecam: boolean): [Region, Region] {
  const out: Region[] = slots(mode, split, outW, outH).map(([, , sw, sh], i) => {
    const want = sw / sh;
    let w: number;
    let h: number;
    let x: number;
    let y: number;
    if (facecam && i === 0) {
      w = 0.28 * srcW;
      h = w / want;
      if (h > 0.6 * srcH) {
        // A tall slot (side by side in a tall frame): as tall as fits, still in the slot's shape.
        h = 0.6 * srcH;
        w = h * want;
      }
      x = 0.02 * srcW;
      y = 0.03 * srcH;
    } else {
      // As big as fits; side by side without a facecam starts with the left and right halves.
      const room = mode === "side" && !facecam ? srcW / 2 : srcW;
      w = Math.min(room, srcH * want);
      h = w / want;
      x = mode === "side" && !facecam ? (srcW / 2 - w) / 2 + (i * srcW) / 2 : (srcW - w) / 2;
      y = (srcH - h) / 2;
    }
    return fitRegion({ x: x / srcW, y: y / srcH, w: w / srcW, h: h / srcH });
  });
  return [out[0], out[1]];
}

/** A region kept inside the picture (moved in first, then made smaller if it is still too big). */
export function fitRegion(r: Region): Region {
  const w = Math.min(1, Math.max(0.03, r.w));
  const h = Math.min(1, Math.max(0.03, r.h));
  return { x: r4(Math.min(Math.max(0, r.x), 1 - w)), y: r4(Math.min(Math.max(0, r.y), 1 - h)), w: Math.floor(w * 1e4) / 1e4, h: Math.floor(h * 1e4) / 1e4 };
}
