// Framing math, the same as the backend's (framing.crop_size, render._key_at), so the preview matches the render.
import type { CropPlan } from "../api/client";

export const SHAPE_SIZES: Record<string, [number, number]> = {
  "9:16": [1080, 1920],
  "1:1": [1080, 1080],
  "4:5": [1080, 1350],
  "16:9": [1920, 1080],
};

/** The biggest window of the source with the output's shape (even numbers). */
export function cropSize(srcW: number, srcH: number, outW: number, outH: number): [number, number] {
  const target = outW / outH;
  let cw: number;
  let ch: number;
  if (srcW / srcH > target) {
    ch = srcH - (srcH % 2);
    cw = Math.min(srcW, Math.round((ch * target) / 2) * 2);
  } else {
    cw = srcW - (srcW % 2);
    ch = Math.min(srcH, Math.round(cw / target / 2) * 2);
  }
  return [Math.max(2, cw), Math.max(2, ch)];
}

export function clamp(v: number, lo: number, hi: number): number {
  return Math.min(Math.max(v, lo), hi);
}

type Key = { t: number; x: number; y: number };

export function keyAt(keys: Key[], t: number): [number, number] {
  if (!keys.length) return [NaN, NaN];
  if (t <= keys[0].t) return [keys[0].x, keys[0].y];
  for (let i = 0; i + 1 < keys.length; i++) {
    const a = keys[i];
    const b = keys[i + 1];
    if (a.t <= t && t <= b.t) {
      const f = (t - a.t) / Math.max(b.t - a.t, 1e-6);
      return [a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f];
    }
  }
  const last = keys[keys.length - 1];
  return [last.x, last.y];
}

export type Frame =
  | { layout: "fit" }
  | { layout: "track"; x0: number; y0: number; cw: number; ch: number }
  | { layout: "split"; top: [number, number, number, number]; bottom: [number, number, number, number] };

/** What part of the source shows at `sourceTime` (seconds into the video), in source pixels. */
export function frameAt(plan: CropPlan, sourceTime: number, outW: number, outH: number): Frame {
  const t = sourceTime - (plan.clip_start ?? 0);
  const segs = plan.segments;
  let seg = segs[0];
  for (const s of segs) {
    if (t >= s.start) seg = s;
  }
  if (!seg || seg.layout === "fit") return { layout: "fit" };
  const local = t - seg.start;
  if (seg.layout === "split" && seg.keys.length && (seg.keys_b ?? []).length) {
    const [hcw, hch] = cropSize(plan.src_w, plan.src_h, outW, Math.round(outH / 2 / 2) * 2);
    const box = (k: Key): [number, number, number, number] => [
      clamp(k.x - hcw / 2, 0, plan.src_w - hcw),
      clamp(k.y - hch / 2, 0, plan.src_h - hch),
      hcw,
      hch,
    ];
    return { layout: "split", top: box(seg.keys[0]), bottom: box(seg.keys_b![0]) };
  }
  const { crop_w: cw, crop_h: ch } = plan;
  let [x, y] = seg.keys.length ? keyAt(seg.keys, local) : [plan.src_w / 2, plan.src_h / 2];
  if (!isFinite(x)) [x, y] = [plan.src_w / 2, plan.src_h / 2];
  return {
    layout: "track",
    x0: Math.round(clamp(x - cw / 2, 0, plan.src_w - cw)),
    y0: Math.round(clamp(y - ch / 2, 0, plan.src_h - ch)),
    cw,
    ch,
  };
}

/** A plan made in the browser for "My choice" framing (same as the backend's manual plan). */
export function manualPlan(srcW: number, srcH: number, outW: number, outH: number, fx: number, fy: number, start: number, end: number): CropPlan {
  const [cw, ch] = cropSize(srcW, srcH, outW, outH);
  const x = clamp(fx * srcW, cw / 2, srcW - cw / 2);
  const y = clamp(fy * srcH, ch / 2, srcH - ch / 2);
  return {
    src_w: srcW,
    src_h: srcH,
    crop_w: cw,
    crop_h: ch,
    clip_start: start,
    faces_found: false,
    segments: [{ start: 0, end: Math.max(0.1, end - start), layout: "track", keys: [{ t: 0, x, y }], keys_b: [] }],
  };
}

/** A plan that shows the middle (used until the real one arrives). */
export function centerPlan(srcW: number, srcH: number, outW: number, outH: number, start: number, end: number): CropPlan {
  return manualPlan(srcW, srcH, outW, outH, 0.5, 0.5, start, end);
}

export function formatClock(seconds: number, tenths = true): string {
  const s = Math.max(0, seconds);
  const m = Math.floor(s / 60);
  const rest = s - m * 60;
  const sec = tenths ? rest.toFixed(1).padStart(4, "0") : String(Math.floor(rest)).padStart(2, "0");
  return `${m}:${sec}`;
}
