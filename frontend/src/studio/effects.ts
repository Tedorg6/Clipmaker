// What each effect does at a frame, for the preview: the same numbers as backend/timeline/effects.py
// (effects.test.ts checks them against tests/golden/effect_cases.json). Times are seconds from the start of the
// piece, at whole frames; sizes are pixels of the export frame.
import type { EffectRef } from "./doc";

const EPS = 1e-6;

type Param = { key: string; default: number | string; min?: number; max?: number; choices?: string[] };
const P = (key: string, def: number, min: number, max: number): Param => ({ key, default: def, min, max });
const LEN = (def: number) => P("length", def, 0, 30);

export const EFFECT_PARAMS: Record<string, Param[]> = {
  shake: [P("amount", 16, 2, 60), LEN(1.0)],
  "zoom-pulse": [P("amount", 8, 2, 30), P("every", 0.5, 0.2, 2), LEN(2.0)],
  "slow-zoom": [P("amount", 12, 2, 40), { key: "direction", default: "in", choices: ["in", "out"] }, LEN(0)],
  "punch-in": [P("amount", 15, 4, 40), LEN(0.6)],
  "blur-in": [P("amount", 24, 2, 60), LEN(0.6)],
  "blur-out": [P("amount", 24, 2, 60), LEN(0.6)],
  "rgb-split": [P("amount", 8, 1, 40), LEN(1.0)],
  flash: [P("amount", 100, 10, 100), LEN(0.3)],
  "bw-pop": [LEN(1.0)],
  mirror: [LEN(0)],
  "vignette-pulse": [P("amount", 80, 10, 100), P("every", 0.6, 0.2, 2), LEN(2.0)],
  // Not in the Effects list: the clip's "Jump-cut zoom" switch puts it on every other piece (jumpEffects).
  "jump-zoom": [P("amount", 8, 2, 20), LEN(0)],
};

/** A piece's effects with the jump-cut zoom first when it's on: pieces 2, 4, 6... (index 1, 3, 5...) are 8%
 * bigger, so the picture changes size at every cut. Matches jump_effects in backend/timeline/effects.py. */
export function jumpEffects(on: boolean, index: number, effects: EffectRef[]): EffectRef[] {
  if (!on || index < 0 || index % 2 === 0) return effects;
  return [{ id: "jump-zoom", start: 0, params: {}, enabled: true }, ...effects];
}

export type FrameValues = {
  rect?: [number, number, number, number]; // the bigger copy: x, y, width, height
  sigma?: number;
  shift?: number;
  flash?: number;
  mono?: boolean;
  mirror?: boolean;
  vignette?: number;
};

export function param(e: EffectRef, key: string): number | string {
  const spec = EFFECT_PARAMS[e.id]?.find((p) => p.key === key);
  if (!spec) return 0;
  const v = e.params?.[key] ?? spec.default;
  if (spec.choices) return typeof v === "string" && spec.choices.includes(v) ? v : spec.default;
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(spec.max!, Math.max(spec.min!, n)) : Number(spec.default);
}
const num = (e: EffectRef, key: string) => Number(param(e, key));

export function effectWindow(e: EffectRef, piece: number): [number, number] {
  const length = num(e, "length");
  const start = e.start ?? 0;
  const end = length <= 0 ? piece : Math.min(piece, start + length);
  return [start, Math.max(start, end)];
}
const active = (e: EffectRef, piece: number, t: number) => {
  const [s, end] = effectWindow(e, piece);
  return s - EPS <= t && t < end - EPS;
};
const progress = (e: EffectRef, piece: number, t: number) => {
  const [s, end] = effectWindow(e, piece);
  return Math.min(1, Math.max(0, (t - s) / Math.max(end - s, 1e-9)));
};
const scaled = (v: number, w: number) => (v * w) / 1080;
/** Python's round(): halves go to the even neighbour. */
export function pyRound(v: number, digits = 0): number {
  const m = 10 ** digits;
  const x = v * m;
  const f = Math.floor(x);
  const d = x - f;
  const r = d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;
  return digits ? Number((r / m).toFixed(digits)) : r;
}

function shakeSize(e: EffectRef, w: number, h: number): [number, number] {
  const a = scaled(num(e, "amount"), w);
  const sw = w + 2 * Math.ceil(a) + 2;
  return [sw, 2 * pyRound((h * sw) / w / 2)];
}

function zoom(e: EffectRef, piece: number, t: number): number {
  const [s] = effectWindow(e, piece);
  const a = num(e, "amount") / 100;
  if (e.id === "zoom-pulse") {
    const x = (t - s + EPS) / num(e, "every");
    return 1 + a * (1 - (x - Math.floor(x))) ** 3;
  }
  if (e.id === "jump-zoom") return 1 + a;
  const u = progress(e, piece, t);
  if (e.id === "punch-in") return 1 + a * Math.min(smooth(u / PUNCH_EDGE), smooth((1 - u) / PUNCH_EDGE));
  return 1 + a * (param(e, "direction") === "in" ? u : 1 - u);
}

export const PUNCH_EDGE = 0.3; // a punch-in zooms in over the first 30% of its length and out over the last 30%

function smooth(x: number): number {
  x = Math.min(1, Math.max(0, x));
  return x * x * (3 - 2 * x);
}

/** What the effect does at time t, or null when it isn't on. */
export function frameValues(e: EffectRef, piece: number, w: number, h: number, t: number): FrameValues | null {
  if (e.enabled === false || !EFFECT_PARAMS[e.id] || !active(e, piece, t)) return null;
  switch (e.id) {
    case "shake": {
      const [sw, sh] = shakeSize(e, w, h);
      const a = scaled(num(e, "amount"), w);
      const dx = a * (0.6 * Math.sin(2 * Math.PI * 7.3 * t) + 0.4 * Math.sin(2 * Math.PI * 3.1 * t + 1.3));
      const dy = a * (0.6 * Math.sin(2 * Math.PI * 6.1 * t + 0.7) + 0.4 * Math.sin(2 * Math.PI * 2.3 * t + 2.1));
      return { rect: [Math.trunc((w - sw) / 2 + dx), Math.trunc((h - sh) / 2 + dy), sw, sh] };
    }
    case "zoom-pulse":
    case "slow-zoom":
    case "punch-in":
    case "jump-zoom": {
      const z = zoom(e, piece, t);
      const sw = 2 * Math.trunc((w * z) / 2);
      const sh = 2 * Math.trunc((h * z) / 2);
      return { rect: [Math.floor((w - sw) / 2), Math.floor((h - sh) / 2), sw, sh] };
    }
    case "blur-in":
    case "blur-out": {
      const u = progress(e, piece, t);
      const s = scaled(num(e, "amount"), w);
      return { sigma: pyRound(s * (e.id === "blur-in" ? (1 - u) ** 2 : u ** 2), 3) };
    }
    case "rgb-split":
      return { shift: Math.max(1, pyRound(scaled(num(e, "amount"), w))) };
    case "flash":
      return { flash: pyRound((num(e, "amount") / 100) * (1 - progress(e, piece, t)), 4) };
    case "bw-pop":
      return { mono: true };
    case "mirror":
      return { mirror: true };
    default: {
      const [s] = effectWindow(e, piece);
      const angle = (num(e, "amount") / 100) * (0.55 + 0.45 * (0.5 - 0.5 * Math.cos((2 * Math.PI * (t - s)) / num(e, "every"))));
      return { vignette: pyRound(angle, 6) };
    }
  }
}

/** The default settings of a new effect. */
export function newEffect(id: string, start: number): EffectRef {
  const params: Record<string, number | string> = {};
  for (const p of EFFECT_PARAMS[id] ?? []) params[p.key] = p.default;
  return { id, start: Math.max(0, start), params, enabled: true };
}
