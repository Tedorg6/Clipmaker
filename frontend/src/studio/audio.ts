// The preview's copy of backend/timeline/audio.py: when music gets quieter under speech (the speech times come
// from the server, worked out from the transcript exactly as the export does), and what Clean up voice does live.
// audio.test.ts checks this gives the same numbers as the Python, using tests/golden/audio_cases.json.

export const ATTACK = 0.25;
export const RELEASE = 0.5;
export const MERGE_GAP = 0.6;

export type Segment = [number, number];

const r3 = (x: number) => Math.round(x * 1000) / 1000;
const clip01 = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x);

export function merge(spans: Segment[]): Segment[] {
  const out: Segment[] = [];
  for (const [a, b] of [...spans].filter(([a, b]) => b > a).sort((p, q) => p[0] - q[0] || p[1] - q[1])) {
    const last = out[out.length - 1];
    if (last && a - last[1] < MERGE_GAP) last[1] = Math.max(last[1], b);
    else out.push([a, b]);
  }
  return out.map(([a, b]) => [r3(a), r3(b)]);
}

/** 0 (the music at its own level) to 1 (fully quieter) at timeline time t. */
export function duckWeight(t: number, segments: Segment[]): number {
  let w = 0;
  for (const [a, b] of segments) {
    w = Math.max(w, Math.min(clip01((t - (a - ATTACK)) / ATTACK), clip01((b + RELEASE - t) / RELEASE)));
    if (w >= 1) break;
  }
  return w;
}

export function duckGain(t: number, segments: Segment[], amountDb: number): number {
  return Math.pow(10, (amountDb * duckWeight(t, segments)) / 20);
}

/** What the preview does live for Clean up voice (the noise reduction is heard with "Hear a sample"). */
export function cleanPreview(clean: number) {
  const c = Math.min(1, Math.max(0, clean));
  return { highpass: 80, threshold_db: -20, ratio: Math.round((1.5 + 2.5 * c) * 100) / 100, attack: 0.005, release: 0.15, knee: 3 };
}

export const dbToGain = (db: number) => Math.pow(10, db / 20);

/** A piece's or sound's fade at local time `t` of `length` seconds: 0 to 1. */
export function fadeGain(t: number, length: number, fadeIn: number, fadeOut: number): number {
  let g = 1;
  if (fadeIn > 0) g = Math.min(g, clip01(t / Math.min(fadeIn, length)));
  if (fadeOut > 0) g = Math.min(g, clip01((length - t) / Math.min(fadeOut, length)));
  return g;
}
