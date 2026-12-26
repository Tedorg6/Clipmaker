// Keyframes: a value that changes across an item's time, eased from each key to the next.
// The same formulas as backend/timeline/keyframes.py (checked against tests/golden/keyframe_cases.json): a
// key's ease shapes the stretch to the next key, and eased stretches are drawn through points STEP apart.

export const EASES = ["linear", "in", "out", "inOut", "bounce"] as const;
export type Ease = (typeof EASES)[number];
export const STEP = 0.05;
export const CHANNELS = ["x", "y", "scale", "rotation", "opacity"] as const;
export type Channel = (typeof CHANNELS)[number];

export interface Keyframe {
  t: number;
  v: number;
  ease: Ease;
}
export type Keyframes = Partial<Record<Channel, Keyframe[]>>;

export const EASE_LABEL: Record<Ease, string> = {
  linear: "Steady",
  in: "Ease in",
  out: "Ease out",
  inOut: "Ease in and out",
  bounce: "Bounce",
};

export function ease(name: Ease, u: number): number {
  u = Math.min(1, Math.max(0, u));
  if (name === "in") return u * u * u;
  if (name === "out") return 1 - (1 - u) ** 3;
  if (name === "inOut") return u < 0.5 ? 4 * u * u * u : 1 - (-2 * u + 2) ** 3 / 2;
  if (name === "bounce") {
    const n = 7.5625;
    const d = 2.75;
    if (u < 1 / d) return n * u * u;
    if (u < 2 / d) {
      u -= 1.5 / d;
      return n * u * u + 0.75;
    }
    if (u < 2.5 / d) {
      u -= 2.25 / d;
      return n * u * u + 0.9375;
    }
    u -= 2.625 / d;
    return n * u * u + 0.984375;
  }
  return u;
}

const sorted = (keys: readonly Keyframe[]) => [...keys].sort((a, b) => a.t - b.t);

/** The keyed value at t (seconds from the item's start), eased exactly; `fallback` with no keys. */
export function valueAt(keys: readonly Keyframe[] | undefined, t: number, fallback: number): number {
  if (!keys || !keys.length) return fallback;
  const ks = sorted(keys);
  if (t <= ks[0].t) return ks[0].v;
  for (let i = 1; i < ks.length; i++) {
    const a = ks[i - 1];
    const b = ks[i];
    if (t < b.t) {
      const span = b.t - a.t;
      if (span <= 1e-9) return b.v;
      return a.v + (b.v - a.v) * ease(a.ease, (t - a.t) / span);
    }
  }
  return ks[ks.length - 1].v;
}

const round6 = (v: number) => Math.round(v * 1e6) / 1e6;

/** The times (0..total) the value must be drawn through: each key, and every STEP inside eased stretches. */
export function points(keys: readonly Keyframe[], total: number): number[] {
  const ks = sorted(keys);
  const out = new Set<number>();
  for (const k of ks) if (k.t >= 0 && k.t <= total) out.add(round6(k.t));
  for (let i = 1; i < ks.length; i++) {
    const a = ks[i - 1];
    const b = ks[i];
    if (a.ease === "linear" || Math.abs(b.v - a.v) < 1e-9 || b.t - a.t <= 1e-9) continue;
    const n = Math.max(2, Math.ceil((b.t - a.t) / STEP - 1e-9));
    for (let j = 1; j < n; j++) {
      const t = a.t + ((b.t - a.t) * j) / n;
      if (t >= 0 && t <= total) out.add(round6(t));
    }
  }
  return [...out].sort((a, b) => a - b);
}

/** The keys of one channel, sorted, or null when it has none. */
export function keyed(keyframes: Keyframes | undefined, channel: Channel): Keyframe[] | null {
  const ks = keyframes?.[channel];
  return ks && ks.length ? sorted(ks) : null;
}
