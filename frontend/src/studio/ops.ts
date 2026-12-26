// Editing operations on a timeline document. Each one changes the document it is given (an immer draft in
// the store) and leaves it valid by the backend's rules: the main track is magnetic (items end to end, a
// transition overlapping two clips by its length), nothing shorter than MIN_ITEM, speeds in range.
import { MIN_ITEM, SHAPES, SPEED_MAX, SPEED_MIN, itemDuration, itemEnd, mainTrack, type Doc, type Layout, type Shape, type Transition, type VideoItem } from "./doc";

const EPS = 1e-6;

/** A deep copy that also works on the store's immer drafts (structuredClone can't copy those). */
export const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

/** Times are kept to the thousandth of a second, like the backend's files. */
export const r3 = (v: number) => Math.round(v * 1000) / 1000;

export function clamp(v: number, lo: number, hi: number): number {
  return Math.min(Math.max(v, lo), hi);
}

/** The nearest frame boundary at the canvas frame rate. */
export function toFrame(t: number, fps: number): number {
  return Math.round(t * fps) / fps;
}

/** Put main-track items end to end again (after any change), keep transitions possible, set the length. */
export function relayout(doc: Doc): void {
  const before = doc.duration;
  const items = mainTrack(doc).items;
  let t = 0;
  items.forEach((it, i) => {
    it.start = r3(t);
    const next = items[i + 1];
    if (it.transitionOut) {
      // A transition can be at most half as long as either clip next to it (and the last clip has none).
      const half = next ? Math.min(itemDuration(it), itemDuration(next)) / 2 : 0;
      if (half < 0.1) it.transitionOut = null;
      else if (it.transitionOut.duration > half) it.transitionOut.duration = Math.floor(half * 1000) / 1000;
    }
    t = it.start + itemDuration(it) - (it.transitionOut && next ? it.transitionOut.duration : 0);
  });
  const last = items[items.length - 1];
  doc.duration = last ? r3(itemEnd(last)) : 0;
  fitLayers(doc, before);
}

/** Keep text, stickers and the rest inside the clip after its length changed. A progress bar that ran the
 * whole clip keeps running the whole clip. */
function fitLayers(doc: Doc, before: number): void {
  const len = doc.duration;
  if (len <= 0) return;
  for (const t of doc.tracks) {
    if (t.kind !== "overlay") continue;
    for (const it of t.items) {
      if (it.type === "progress" && it.start < 0.01 && Math.abs(it.start + it.duration - before) < 0.01) {
        it.duration = len;
        continue;
      }
      if (it.start + it.duration <= len + EPS) continue;
      const d = Math.min(it.duration, len);
      it.start = r3(Math.max(0, Math.min(it.start, len - d)));
      it.duration = r3(Math.min(d, len - it.start));
    }
  }
}

/** The main-track item playing at timeline time `t` (the later one during a transition). */
export function itemIndexAt(doc: Doc, t: number): number {
  const items = mainTrack(doc).items;
  for (let i = items.length - 1; i >= 0; i--) if (t >= items[i].start - EPS) return i;
  return 0;
}

export function sourceTimeAt(it: VideoItem, t: number): number {
  return it.sourceIn + (t - it.start) * it.speed;
}

export function timelineTimeOf(it: VideoItem, sourceTime: number): number {
  return it.start + (sourceTime - it.sourceIn) / it.speed;
}

/** What is showing at `t`: one clip, or two during a transition with how far it has got (0 to 1). */
export type Active = { a: VideoItem; b?: VideoItem; mix: number; transition?: Transition };

export function activeAt(doc: Doc, t: number): Active | null {
  const items = mainTrack(doc).items;
  if (!items.length) return null;
  const time = clamp(t, 0, doc.duration);
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    const next = items[i + 1];
    if (next && it.transitionOut && time >= next.start - EPS && time < itemEnd(it) - EPS) {
      return { a: it, b: next, mix: clamp((time - next.start) / it.transitionOut.duration, 0, 1), transition: it.transitionOut };
    }
    if (time < itemEnd(it) - EPS || !next) return { a: it, mix: 0 };
  }
  return { a: items[items.length - 1], mix: 0 };
}

/** Split the main-track clip under `t` into two. Returns the new piece's id, or null if `t` is too near an edge. */
export function split(doc: Doc, t: number, newId: string): string | null {
  const items = mainTrack(doc).items;
  const at = toFrame(t, doc.canvas.fps);
  const i = items.findIndex((it) => at > it.start + MIN_ITEM - EPS && at < itemEnd(it) - MIN_ITEM + EPS);
  if (i < 0) return null;
  const it = items[i];
  const cut = r3(sourceTimeAt(it, at));
  const piece: VideoItem = clone({ ...it, id: newId, sourceIn: cut });
  it.sourceOut = cut;
  it.transitionOut = null;
  items.splice(i + 1, 0, piece);
  relayout(doc);
  return newId;
}

/** Move one edge of a clip to a time in the source video (seconds). The other edge stays. */
export function trimTo(doc: Doc, id: string, edge: "in" | "out", sourceTime: number, sourceDuration: number): void {
  const it = mainTrack(doc).items.find((x) => x.id === id);
  if (!it) return;
  const minLen = MIN_ITEM * it.speed;
  if (edge === "in") it.sourceIn = r3(clamp(sourceTime, 0, it.sourceOut - minLen));
  else it.sourceOut = r3(clamp(sourceTime, it.sourceIn + minLen, sourceDuration));
  relayout(doc);
}

/** Trim by dragging an edge on the timeline: `timelineTime` is where the edge was dropped. */
export function trimAtTimeline(doc: Doc, id: string, edge: "in" | "out", timelineTime: number, sourceDuration: number): void {
  const it = mainTrack(doc).items.find((x) => x.id === id);
  if (!it) return;
  // The start edge moves the source in point; the clip keeps its place and the ones after it follow.
  const delta = edge === "in" ? (timelineTime - it.start) * it.speed : (timelineTime - itemEnd(it)) * it.speed;
  trimTo(doc, id, edge, (edge === "in" ? it.sourceIn : it.sourceOut) + delta, sourceDuration);
}

/** Remove clips from the main track; the gap closes. The last clip can't be removed. Returns how many went. */
export function removeItems(doc: Doc, ids: string[]): number {
  const main = mainTrack(doc);
  const keep = main.items.filter((it) => !ids.includes(it.id));
  if (!keep.length) return 0;
  const gone = main.items.length - keep.length;
  main.items = keep;
  relayout(doc);
  return gone;
}

export function moveItem(doc: Doc, id: string, toIndex: number): void {
  const items = mainTrack(doc).items;
  const from = items.findIndex((x) => x.id === id);
  if (from < 0) return;
  const [it] = items.splice(from, 1);
  items.splice(clamp(toIndex, 0, items.length), 0, it);
  relayout(doc);
}

export function duplicateItem(doc: Doc, id: string, newId: string): string | null {
  const items = mainTrack(doc).items;
  const i = items.findIndex((x) => x.id === id);
  if (i < 0) return null;
  items.splice(i + 1, 0, clone({ ...items[i], id: newId, transitionOut: null }));
  relayout(doc);
  return newId;
}

export function setTransition(doc: Doc, id: string, transition: Transition | null): void {
  const items = mainTrack(doc).items;
  const i = items.findIndex((x) => x.id === id);
  if (i < 0 || i === items.length - 1) return;
  items[i].transitionOut = transition ? { ...transition } : null;
  relayout(doc);
}

export function setSpeed(doc: Doc, ids: string[], speed: number): void {
  for (const it of mainTrack(doc).items) if (ids.includes(it.id)) it.speed = r3(clamp(speed, SPEED_MIN, SPEED_MAX));
  relayout(doc);
}

export function setLayout(doc: Doc, ids: string[], layout: Layout): void {
  for (const it of mainTrack(doc).items) if (ids.includes(it.id)) it.layout = clone(layout);
}

export function setShape(doc: Doc, shape: Shape): void {
  [doc.canvas.width, doc.canvas.height] = SHAPES[shape];
}

/** A fresh id for a new item, unique in this document. */
export function newId(doc: Doc, prefix: string): string {
  const used = new Set(doc.tracks.flatMap((t) => ("items" in t ? t.items.map((i) => i.id) : [])));
  let n = used.size + 1;
  while (used.has(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
}

/** Snap `t` to the nearest candidate within `threshold` seconds. */
export function snap(t: number, candidates: number[], threshold: number): { t: number; to: number | null } {
  let best: number | null = null;
  for (const c of candidates) if (Math.abs(c - t) <= threshold && (best === null || Math.abs(c - t) < Math.abs(best - t))) best = c;
  return best === null ? { t, to: null } : { t: best, to: best };
}

/** Where things can snap on the timeline: the playhead, clip edges and markers. */
export function snapPoints(doc: Doc, playhead: number, except?: string): number[] {
  const out = [0, doc.duration, playhead, ...doc.markers.map((m) => m.t)];
  for (const it of mainTrack(doc).items) if (it.id !== except) out.push(it.start, itemEnd(it));
  return out;
}

/** Tick spacing for the ruler: about one label every 80 pixels. */
export function rulerStep(zoom: number): number {
  const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300];
  return steps.find((s) => s * zoom >= 80) ?? 600;
}

/** Where a clip dragged to time `t` lands among the others (its new index). */
export function dropIndex(items: VideoItem[], id: string, t: number): number {
  const others = items.filter((x) => x.id !== id);
  let i = 0;
  while (i < others.length && t > (others[i].start + itemEnd(others[i])) / 2) i++;
  return i;
}
