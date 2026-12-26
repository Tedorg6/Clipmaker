// The pictures around a picture-in-picture inset (rounded corners, border, shadow): the same pixel maths as
// backend/timeline/inset.py, checked against tests/golden/inset_cases.json.
import { SHADOW_BLUR, SHADOW_OPACITY, SHADOW_Y } from "./layouts";

/** The error function to about 1e-7 (Abramowitz and Stegun 7.1.26), the same steps as the export's. */
export function erf(x: number): number {
  const s = Math.sign(x);
  const a = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * a);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-a * a);
  return s * y;
}

export function roundRectDistance(px: number, py: number, cx: number, cy: number, hw: number, hh: number, r0: number): number {
  const r = Math.max(0, Math.min(r0, hw, hh));
  const qx = Math.abs(px - cx) - (hw - r);
  const qy = Math.abs(py - cy) - (hh - r);
  return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r;
}

const coverage = (d: number) => Math.min(1, Math.max(0, 0.5 - d));
const to8 = (a: number) => Math.floor(Math.min(1, Math.max(0, a)) * 255 + 0.5);

export function hexRgb(color: string): [number, number, number] {
  const c = color.replace("#", "");
  return [parseInt(c.slice(0, 2), 16), parseInt(c.slice(2, 4), 16), parseInt(c.slice(4, 6), 16)];
}

export interface InsetPictures {
  w: number;
  h: number;
  mask: Uint8ClampedArray; // box size, RGBA white with the coverage as alpha (ready for destination-in)
  over: Uint8ClampedArray | null; // box size, RGBA: the border
  under: Uint8ClampedArray | null; // box plus pad on every side, RGBA: the shadow
  pad: number;
}

export function insetPictures(bw: number, bh: number, radius: number, borderWidth: number, borderColor: string, shadow: boolean,
  canvasW: number, pad: number): InsetPictures {
  const mask = new Uint8ClampedArray(bw * bh * 4);
  const b = Math.min(borderWidth, bw / 2, bh / 2);
  const over = borderWidth > 0 ? new Uint8ClampedArray(bw * bh * 4) : null;
  const [br, bg, bb] = hexRgb(borderColor);
  for (let y = 0; y < bh; y++) {
    for (let x = 0; x < bw; x++) {
      const i = (y * bw + x) * 4;
      const d = roundRectDistance(x + 0.5, y + 0.5, bw / 2, bh / 2, bw / 2, bh / 2, radius);
      mask[i] = mask[i + 1] = mask[i + 2] = 255;
      mask[i + 3] = to8(coverage(d));
      if (over) {
        const inner = roundRectDistance(x + 0.5, y + 0.5, bw / 2, bh / 2, bw / 2 - b, bh / 2 - b, Math.max(0, radius - b));
        over[i] = br;
        over[i + 1] = bg;
        over[i + 2] = bb;
        over[i + 3] = to8(Math.min(1, Math.max(0, coverage(d) - coverage(inner))));
      }
    }
  }
  let under: Uint8ClampedArray | null = null;
  if (shadow) {
    const k = canvasW / 1080;
    const sigma = SHADOW_BLUR * k;
    const W = bw + 2 * pad;
    const H = bh + 2 * pad;
    under = new Uint8ClampedArray(W * H * 4);
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const d = roundRectDistance(x + 0.5, y + 0.5, W / 2, H / 2 + SHADOW_Y * k, bw / 2, bh / 2, radius);
        under[(y * W + x) * 4 + 3] = to8(SHADOW_OPACITY * 0.5 * (1 - erf(d / (sigma * Math.SQRT2))));
      }
    }
  }
  return { w: bw, h: bh, mask, over, under, pad: shadow ? pad : 0 };
}
