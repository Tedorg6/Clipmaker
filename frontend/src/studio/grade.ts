// Looks and adjustments for the preview: the same formulas as backend/timeline/grade.py, step for step
// (grade.test.ts checks both give the same answers on tests/golden/grade_cases.json). Colours are 0 to 1 and
// every step clamps. The colour steps are baked into one 3D table, read with trilinear interpolation as the
// export's lut3d reads its .cube file.

export type RGB = [number, number, number];
export const LUT_SIZE = 33;
const LUMA: RGB = [0.2126, 0.7152, 0.0722];

export const COLOUR_ADJUST = ["temperature", "tint", "brightness", "contrast", "highlights", "shadows", "saturation", "vibrance"] as const;
export const DETAIL_ADJUST = ["sharpness", "blur", "vignette", "grain"] as const;
export type AdjustKey = (typeof COLOUR_ADJUST)[number] | (typeof DETAIL_ADJUST)[number];

const c01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);
const clamp = (x: RGB): RGB => [c01(x[0]), c01(x[1]), c01(x[2])];
const luma = (x: RGB) => x[0] * LUMA[0] + x[1] * LUMA[1] + x[2] * LUMA[2];

const saturation = (x: RGB, k: number): RGB => {
  const l = luma(x);
  return clamp([l + (x[0] - l) * k, l + (x[1] - l) * k, l + (x[2] - l) * k]);
};
const vibrance = (x: RGB, v: number): RGB => {
  const l = luma(x);
  const sat = Math.max(x[0], x[1], x[2]) - Math.min(x[0], x[1], x[2]);
  const k = 1 + v * (1 - sat);
  return clamp([l + (x[0] - l) * k, l + (x[1] - l) * k, l + (x[2] - l) * k]);
};
const each = (x: RGB, f: (c: number) => number): RGB => clamp([f(x[0]), f(x[1]), f(x[2])]);
const contrast = (x: RGB, a: number) => each(x, (c) => c + a * c * (1 - c) * (2 * c - 1));
const brightness = (x: RGB, b: number) => each(x, (c) => Math.pow(c, Math.pow(2, -b)));
const temperature = (x: RGB, t: number): RGB => clamp([x[0] * (1 + 0.1 * t), x[1], x[2] * (1 - 0.1 * t)]);
const tint = (x: RGB, m: number): RGB => clamp([x[0], x[1] * (1 - 0.08 * m), x[2]]);
const highlights = (x: RGB, h: number) => each(x, (c) => c + 0.6 * h * c * c * (1 - c));
const shadows = (x: RGB, s: number) => each(x, (c) => c + 0.6 * s * c * (1 - c) * (1 - c));
const lift = (x: RGB, black: number, white: number) => each(x, (c) => black + c * (white - black));
const gain = (x: RGB, r: number, g: number, b: number): RGB => clamp([x[0] * r, x[1] * g, x[2] * b]);
const splitTone = (x: RGB, dark: RGB, light: RGB): RGB => {
  const l = luma(x);
  const d = (1 - l) ** 2;
  const w = l ** 2;
  return clamp([x[0] + d * dark[0] + w * light[0], x[1] + d * dark[1] + w * light[1], x[2] + d * dark[2] + w * light[2]]);
};

type Step =
  | ["saturation" | "vibrance" | "contrast" | "brightness" | "temperature" | "tint" | "highlights" | "shadows", number]
  | ["lift", number, number]
  | ["gain", number, number, number]
  | ["split_tone", RGB, RGB];

function run(x: RGB, s: Step): RGB {
  switch (s[0]) {
    case "saturation": return saturation(x, s[1]);
    case "vibrance": return vibrance(x, s[1]);
    case "contrast": return contrast(x, s[1]);
    case "brightness": return brightness(x, s[1]);
    case "temperature": return temperature(x, s[1]);
    case "tint": return tint(x, s[1]);
    case "highlights": return highlights(x, s[1]);
    case "shadows": return shadows(x, s[1]);
    case "lift": return lift(x, s[1], s[2]);
    case "gain": return gain(x, s[1], s[2], s[3]);
    case "split_tone": return splitTone(x, s[1], s[2]);
  }
}

// The same list as LOOKS in grade.py (names and descriptions come from the registry).
export const LOOK_STEPS: Record<string, Step[]> = {
  natural: [["contrast", 0.12], ["vibrance", 0.12]],
  warm: [["temperature", 0.5], ["split_tone", [0, 0, -0.02], [0.03, 0.01, 0]], ["saturation", 1.06]],
  cool: [["temperature", -0.5], ["tint", 0.08], ["saturation", 0.95]],
  vivid: [["contrast", 0.25], ["saturation", 1.3], ["vibrance", 0.2]],
  matte: [["lift", 0.07, 0.94], ["contrast", -0.15], ["saturation", 0.9]],
  faded: [["lift", 0.12, 0.92], ["saturation", 0.7], ["temperature", 0.15]],
  film: [["contrast", 0.35], ["split_tone", [-0.02, 0.01, 0.03], [0.04, 0.015, -0.03]], ["saturation", 0.9], ["lift", 0.03, 0.98]],
  "teal-orange": [["split_tone", [-0.08, 0.03, 0.07], [0.09, 0.02, -0.07]], ["contrast", 0.2], ["saturation", 1.1]],
  mono: [["saturation", 0], ["contrast", 0.25]],
  night: [["gain", 0.7, 0.8, 1.0], ["brightness", -0.35], ["saturation", 0.6], ["contrast", 0.1]],
};

export function applyLook(x: RGB, look: string, strength: number): RGB {
  const steps = LOOK_STEPS[look];
  if (!steps || strength <= 0) return x;
  let y = x;
  for (const s of steps) y = run(y, s);
  return clamp([x[0] + (y[0] - x[0]) * strength, x[1] + (y[1] - x[1]) * strength, x[2] + (y[2] - x[2]) * strength]);
}

export function applyAdjust(x: RGB, adjust: Record<string, number>): RGB {
  let y = x;
  for (const key of COLOUR_ADJUST) {
    const v = adjust[key] ?? 0;
    if (Math.abs(v) < 1e-9) continue;
    y = key === "saturation" ? saturation(y, 1 + v) : run(y, [key, v] as Step);
  }
  return y;
}

/** Adjustments first (the corrections), then the look. */
export function colour(x: RGB, look: string | null | undefined, strength: number, adjust: Record<string, number>): RGB {
  const y = applyAdjust(x, adjust);
  return look ? applyLook(y, look, strength) : y;
}

export function changesColour(look: string | null | undefined, strength: number, adjust: Record<string, number>): boolean {
  return (!!look && !!LOOK_STEPS[look] && strength > 0) || COLOUR_ADJUST.some((k) => Math.abs(adjust[k] ?? 0) > 1e-9);
}

const lutCache = new Map<string, Float32Array>();

/** The 3D table as RGBA floats, red changing fastest (a 3D texture's order). Kept for the last few settings. */
export function lut(look: string | null | undefined, strength: number, adjust: Record<string, number>, size = LUT_SIZE): Float32Array {
  const key = JSON.stringify([look ?? null, strength, COLOUR_ADJUST.map((k) => adjust[k] ?? 0), size]);
  const hit = lutCache.get(key);
  if (hit) return hit;
  const out = new Float32Array(size * size * size * 4);
  let o = 0;
  for (let b = 0; b < size; b++)
    for (let g = 0; g < size; g++)
      for (let r = 0; r < size; r++) {
        const c = colour([r / (size - 1), g / (size - 1), b / (size - 1)], look, strength, adjust);
        out[o++] = c[0];
        out[o++] = c[1];
        out[o++] = c[2];
        out[o++] = 1;
      }
  if (lutCache.size > 24) lutCache.delete(lutCache.keys().next().value!);
  lutCache.set(key, out);
  return out;
}

// --- detail steps (the same as grade.py) ----------------------------------------------------------------

export const sharpenWeight = (sharpness: number) => Math.floor(c01(sharpness) * 8 + 0.5);
export const blurSigma = (blur: number, width: number) => c01(blur) * 0.02 * width;
export const vignetteAngle = (vignette: number) => c01(vignette) * 1.0;
export const GRAIN_FRAMES = 4;
export const GRAIN_SCALE = 3;
export const grainSize = (w: number, h: number): [number, number] => [Math.ceil(w / GRAIN_SCALE), Math.ceil(h / GRAIN_SCALE)];
export const grainAmp = (grain: number) => c01(grain) * 0.25;

function hash(x: number): number {
  x >>>= 0;
  x ^= x >>> 16;
  x = Math.imul(x, 0x7feb352d) >>> 0;
  x ^= x >>> 15;
  x = Math.imul(x, 0x846ca68b) >>> 0;
  x ^= x >>> 16;
  return x >>> 0;
}

/** Unit grain for one of the frames, -1 to 1, row by row from the top. */
export function grainNoise(w: number, h: number, frame: number): Float32Array {
  const out = new Float32Array(w * h);
  const base = frame * w * h;
  for (let i = 0; i < w * h; i++) {
    const n = base + i;
    const a = hash((n * 2) >>> 0) / 4294967296;
    const b = hash((n * 2 + 1) >>> 0) / 4294967296;
    out[i] = a + b - 1;
  }
  return out;
}
