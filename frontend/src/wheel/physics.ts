/**
 * The length wheel's motion, with no browser in it so it can be tested on its own.
 *
 * Positions are in rows: 0 is the first value, 1 the next, and so on; a position between two whole
 * numbers means the wheel is between two values. Speeds are in rows per second.
 */

/** What the wheel can show: Auto, 10 to 60 seconds in 5-second steps, 75, 90, 2 min, 2.5 min, 3 min. */
export const WHEEL_SECONDS = [10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 75, 90, 120, 150, 180] as const;
export type WheelValue = "auto" | number;
export const TARGET_VALUES: WheelValue[] = ["auto", ...WHEEL_SECONDS];
export const RANGE_VALUES: WheelValue[] = [...WHEEL_SECONDS];

/** A target allows 80 to 120 % of it (the same rule as the backend). */
export const TARGET_SPREAD = [0.8, 1.2] as const;
export const AUTO_RANGE = [20, 60] as const;

export const PAGE = 4; // Page Up / Page Down move this many values
export const TRACKPAD_PX = 40; // a trackpad moves one value per this many pixels
const SPRING = 22; // how stiff the snap is (radians per second); critically damped, so no wobble
const MOMENTUM = 0.18; // seconds of coasting a fling adds before it snaps
const RUBBER = 0.35; // how far past the ends a drag can pull, as a share of the distance dragged

export type Motion = { pos: number; vel: number; target: number };

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** The value nearest a position. */
export function nearest(pos: number, count: number, min = 0): number {
  return clamp(Math.round(pos), min, count - 1);
}

/** Where a fling ends: the current position plus a little coasting, on a whole value. */
export function flingTarget(pos: number, vel: number, count: number, min = 0): number {
  return nearest(pos + vel * MOMENTUM, count, min);
}

/**
 * One step of the snap: a critically damped spring pulls the position to the target, keeping the speed
 * it had (so a fling flows into the snap). Small steps keep it stable whatever the frame rate.
 */
export function step(m: Motion, dt: number): Motion {
  let { pos, vel } = m;
  const n = Math.max(1, Math.ceil(dt / (1 / 240)));
  const h = dt / n;
  for (let i = 0; i < n; i++) {
    const acc = -SPRING * SPRING * (pos - m.target) - 2 * SPRING * vel;
    vel += acc * h;
    pos += vel * h;
  }
  return { pos, vel, target: m.target };
}

export function settled(m: Motion): boolean {
  return Math.abs(m.pos - m.target) < 0.002 && Math.abs(m.vel) < 0.02;
}

/** Run the snap to the end (for tests and for checking it always settles). Returns the frames it took. */
export function settle(m: Motion, dt = 1 / 60, maxFrames = 600): { motion: Motion; frames: number } {
  let frames = 0;
  while (!settled(m) && frames < maxFrames) {
    m = step(m, dt);
    frames++;
  }
  return { motion: { ...m, pos: m.target, vel: 0 }, frames };
}

/** The position while dragging: rows follow the finger, and pull back (rubber band) past either end. */
export function dragPos(startPos: number, dy: number, rowH: number, count: number, min = 0): number {
  const raw = startPos - dy / rowH;
  if (raw < min) return min - (min - raw) * RUBBER;
  if (raw > count - 1) return count - 1 + (raw - (count - 1)) * RUBBER;
  return raw;
}

/** Speed of a drag from its last few points (rows per second), so a quick flick carries on. */
export function dragVelocity(points: { t: number; y: number }[], rowH: number): number {
  if (points.length < 2) return 0;
  const last = points[points.length - 1];
  let first = points[0];
  for (const p of points)
    if (last.t - p.t <= 100) {
      first = p;
      break;
    }
  const dt = (last.t - first.t) / 1000;
  if (dt <= 0) return 0;
  return -(last.y - first.y) / rowH / dt;
}

/**
 * Mouse wheel and trackpad. A mouse wheel notch is one value. A trackpad sends many small amounts:
 * they add up, and every 40 px is one value. Returns the values to move and what is left over.
 */
export function wheelSteps(deltaY: number, deltaMode: number, carry: number): { steps: number; carry: number } {
  const notch = deltaMode !== 0 || (Math.abs(deltaY) >= 50 && Number.isInteger(deltaY));
  if (notch) return { steps: Math.sign(deltaY), carry: 0 };
  // A change of direction starts afresh, so turning back feels immediate.
  let acc = Math.sign(deltaY) !== Math.sign(carry) && carry !== 0 ? deltaY : carry + deltaY;
  const steps = Math.trunc(acc / TRACKPAD_PX) || 0; // no -0
  acc -= steps * TRACKPAD_PX;
  return { steps, carry: acc };
}

/** Keys a slider uses. Up and Right make it longer. Returns the new index, or null for other keys. */
export function keyIndex(key: string, index: number, count: number, min = 0): number | null {
  switch (key) {
    case "ArrowUp":
    case "ArrowRight":
      return clamp(index + 1, min, count - 1);
    case "ArrowDown":
    case "ArrowLeft":
      return clamp(index - 1, min, count - 1);
    case "PageUp":
      return clamp(index + PAGE, min, count - 1);
    case "PageDown":
      return clamp(index - PAGE, min, count - 1);
    case "Home":
      return min;
    case "End":
      return count - 1;
    default:
      return null;
  }
}

/**
 * Typing a length jumps to the closest one: "45" is 45 seconds, "33" is 35, "a" is Auto, and minutes
 * work too ("2m", "2.5 min"). Only values from index `min` up count. Returns the index, or -1.
 */
export function typedIndex(typed: string, values: WheelValue[], min = 0): number {
  const t = typed.trim().toLowerCase();
  if (!t) return -1;
  if ("auto".startsWith(t)) return values.indexOf("auto") >= min ? values.indexOf("auto") : -1;
  const m = /^(\d+(?:[.,]\d+)?)\s*(m|mi|min|s|se|sec)?$/.exec(t);
  if (!m) return -1;
  const n = parseFloat(m[1].replace(",", "."));
  const seconds = m[2]?.startsWith("m") ? n * 60 : n;
  let best = -1;
  values.forEach((v, i) => {
    if (i < min || v === "auto") return;
    if (best < 0 || Math.abs(v - seconds) < Math.abs((values[best] as number) - seconds)) best = i;
  });
  return best;
}

/** How a value reads: "Auto", "30 sec", "2.5 min". */
export function valueParts(v: WheelValue): { number: string; unit: string } {
  if (v === "auto") return { number: "Auto", unit: "" };
  if (v >= 120) return { number: String(v / 60), unit: "min" };
  return { number: String(v), unit: "sec" };
}

/** Short form for sentences: "45 sec", "2.5 min". */
export function valueShort(v: number): string {
  const p = valueParts(v);
  return `${p.number} ${p.unit}`;
}

export function valueWords(v: WheelValue): string {
  if (v === "auto") return "Auto";
  if (v >= 120) return `${v / 60} minutes`;
  return `${v} seconds`;
}

export type ClipLength = { mode: "auto" } | { mode: "target"; seconds: number } | { mode: "range"; min: number; max: number };

/** Shortest and longest clip for a choice (the same rule as the backend). */
export function lengthBounds(l: ClipLength): [number, number] {
  if (l.mode === "auto") return [AUTO_RANGE[0], AUTO_RANGE[1]];
  if (l.mode === "target") return [Math.round(l.seconds * TARGET_SPREAD[0]), Math.round(l.seconds * TARGET_SPREAD[1])];
  return [l.min, l.max];
}

function secondsWords(s: number): string {
  return s >= 120 ? `${s / 60} minutes` : `${s} seconds`;
}

/** The live sentence under the wheel: "Clips about 30 seconds (24 to 36)". */
export function lengthSentence(l: ClipLength): string {
  if (l.mode === "auto") return "Clips 20 to 60 seconds, as long as each moment needs";
  if (l.mode === "target") {
    const [lo, hi] = lengthBounds(l);
    return `Clips about ${secondsWords(l.seconds)} (${lo} to ${hi}${l.seconds >= 120 ? " seconds" : ""})`;
  }
  if (l.min === l.max) return `Clips about ${secondsWords(l.min)}`;
  if (l.max < 120) return `Clips ${l.min} to ${l.max} seconds`;
  if (l.min >= 120) return `Clips ${l.min / 60} to ${l.max / 60} minutes`;
  return `Clips ${secondsWords(l.min)} to ${secondsWords(l.max)}`;
}
