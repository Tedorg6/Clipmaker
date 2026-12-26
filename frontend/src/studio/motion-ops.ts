// Editing operations for motion and layout: held frames, playing backwards, punch-ins, position and keyframes,
// inset videos (picture in picture) and more pieces of video. Like ops.ts, each changes the document it is given
// (an immer draft) and leaves it valid by the backend's rules.
import { VIDEO_WHITE } from "../content/colors";
import { FREEZE_MAX, MIN_ITEM, REVERSE_MAX, itemDuration, itemEnd, mainTrack, type Doc, type VideoItem, type VideoTrack } from "./doc";
import { newEffect } from "./effects";
import { CHANNELS, keyed, valueAt, type Channel, type Ease, type Keyframe, type Keyframes } from "./keyframes";
import { fitRegion, slots } from "./layouts";
import { activeAt, clamp, clone, r3, relayout, sourceTimeAt, split } from "./ops";

const EPS = 1e-6;

// --- held frames and playing backwards ---------------------------------------------------------------------

/** The frame of the video showing at timeline time `t` in piece `it`. */
export function frameAt(it: VideoItem, t: number, fps: number): number {
  if (it.freeze) return it.sourceIn;
  const local = clamp(t - it.start, 0, itemDuration(it));
  const last = Math.max(it.sourceIn, it.sourceOut - 1 / fps);
  return r3(clamp(it.reverse ? it.sourceOut - local * it.speed : sourceTimeAt(it, it.start + local), it.sourceIn, last));
}

/** Hold the frame at the playhead for `length` seconds: the piece there is split and a still of that frame goes
 * between the two parts (or before or after it, at its very start or end). Returns the still's id. */
export function holdFrame(doc: Doc, t: number, length: number, holdId: string, restId: string): string | null {
  const act = activeAt(doc, t);
  if (!act) return null;
  const it = act.b && act.mix > 0.5 ? act.b : act.a;
  if (it.freeze) return null;
  const fps = doc.canvas.fps;
  const items = mainTrack(doc).items;
  let at = items.indexOf(it) + 1;
  // At the very start or end, the still shows the piece's first or last frame (nothing jumps).
  let frame = frameAt(it, t, fps);
  if (t - it.start < MIN_ITEM) {
    at -= 1;
    frame = frameAt(it, it.start, fps);
  } else if (itemEnd(it) - t < MIN_ITEM) frame = frameAt(it, itemEnd(it), fps);
  else if (!split(doc, t, restId)) return null;
  const still: VideoItem = clone({
    ...it, id: holdId, freeze: true, reverse: false, speed: 1, sourceIn: frame, sourceOut: r3(frame + clamp(length, MIN_ITEM, FREEZE_MAX)),
    effects: [], keyframes: {}, transitionOut: null, fadeIn: 0, fadeOut: 0,
  });
  items.splice(at, 0, still);
  relayout(doc);
  return holdId;
}

export const canReverse = (it: VideoItem) => !it.freeze && it.sourceOut - it.sourceIn <= REVERSE_MAX + EPS;

export function setReverse(doc: Doc, ids: string[], on: boolean): void {
  for (const it of mainTrack(doc).items) if (ids.includes(it.id) && (!on || canReverse(it))) it.reverse = on;
}

export function setKeepPitch(doc: Doc, ids: string[], on: boolean): void {
  for (const it of mainTrack(doc).items) if (ids.includes(it.id)) it.keepPitch = on;
}

/** How long a held frame is held. */
export function setHold(doc: Doc, id: string, length: number): void {
  const it = mainTrack(doc).items.find((x) => x.id === id && x.freeze);
  if (!it) return;
  it.sourceOut = r3(it.sourceIn + clamp(length, MIN_ITEM, FREEZE_MAX));
  relayout(doc);
}

// --- punch-ins ---------------------------------------------------------------------------------------------

export const PUNCH = { length: 0.6, amount: 15, lead: 0.1 }; // a word's punch-in starts just before it

/** A quick zoom in and back out on the piece at `t`, starting there (moved earlier if the piece ends first).
 * Returns the piece's id, or null if no piece is long enough. */
export function punchIn(doc: Doc, t: number, length = PUNCH.length, amount = PUNCH.amount): string | null {
  const act = activeAt(doc, t);
  if (!act) return null;
  const it = act.b && act.mix > 0.5 ? act.b : act.a;
  const dur = itemDuration(it);
  const len = r3(Math.min(length, dur));
  if (len < 0.2) return null;
  const start = r3(clamp(t - it.start, 0, dur - len));
  const e = newEffect("punch-in", start);
  e.params = { ...e.params, amount, length: len };
  it.effects = [...(it.effects ?? []), e];
  return it.id;
}

/** Punch-ins on chosen words (timeline times), skipping any that would overlap one already there. Returns how
 * many were added. */
export function punchInsAt(doc: Doc, times: number[], length = PUNCH.length, amount = PUNCH.amount): number {
  let added = 0;
  for (const t of [...times].sort((a, b) => a - b)) {
    const at = Math.max(0, t - PUNCH.lead);
    const act = activeAt(doc, at);
    if (!act) continue;
    const it = act.a;
    const local = at - it.start;
    const busy = (it.effects ?? []).some((e) => e.id === "punch-in" && Math.abs(e.start - local) < length);
    if (!busy && punchIn(doc, at, length, amount)) added++;
  }
  return added;
}

// --- position, size and keyframes --------------------------------------------------------------------------

/** Anything with a position: a piece of video (main track or inset) or a layer. */
export type Placed = { start: number; transform: Record<Channel, number> & { flipX: boolean; flipY: boolean }; keyframes: Keyframes };

export const CHANNEL_RANGE: Record<Channel, { min: number; max: number; step: number }> = {
  x: { min: -0.5, max: 1.5, step: 0.005 },
  y: { min: -0.5, max: 1.5, step: 0.005 },
  scale: { min: 0.05, max: 20, step: 0.01 },
  rotation: { min: -180, max: 180, step: 1 },
  opacity: { min: 0, max: 1, step: 0.01 },
};

const keyTime = (item: Placed, t: number, fps: number) => r3(Math.max(0, Math.round((t - item.start) * fps) / fps));
const sameTime = (a: number, b: number, fps: number) => Math.abs(a - b) < 0.5 / fps;

/** The value a channel has at timeline time `t`. */
export function channelAt(item: Placed, ch: Channel, t: number): number {
  return valueAt(keyed(item.keyframes, ch) ?? undefined, t - item.start, item.transform[ch]);
}

/** The key of a channel at timeline time `t` (to the frame), if there is one. */
export function keyAtTime(item: Placed, ch: Channel, t: number, fps: number): Keyframe | null {
  const at = keyTime(item, t, fps);
  return keyed(item.keyframes, ch)?.find((k) => sameTime(k.t, at, fps)) ?? null;
}

/** Set a value at the playhead: a channel with keys gets (or changes) the key there; one without changes for
 * the whole item. */
export function setChannel(item: Placed, ch: Channel, v: number, t: number, fps: number): void {
  const r = CHANNEL_RANGE[ch];
  const value = Math.round(clamp(v, r.min, r.max) * 1e4) / 1e4;
  const ks = keyed(item.keyframes, ch);
  if (!ks) {
    item.transform[ch] = value;
    return;
  }
  const at = keyTime(item, t, fps);
  const found = ks.find((k) => sameTime(k.t, at, fps));
  if (found) found.v = value;
  else ks.push({ t: at, v: value, ease: [...ks].reverse().find((k) => k.t < at)?.ease ?? "linear" });
  item.keyframes[ch] = ks.sort((a, b) => a.t - b.t);
}

/** Add a key at the playhead with the value there, or take away the one that is there. Taking away the last key
 * keeps the value it had, for the whole item. */
export function toggleKey(item: Placed, ch: Channel, t: number, fps: number): void {
  const at = keyTime(item, t, fps);
  const ks = keyed(item.keyframes, ch) ?? [];
  const i = ks.findIndex((k) => sameTime(k.t, at, fps));
  if (i >= 0) {
    const [gone] = ks.splice(i, 1);
    if (ks.length) item.keyframes[ch] = ks;
    else {
      item.transform[ch] = gone.v;
      delete item.keyframes[ch];
    }
    return;
  }
  const v = valueAt(ks.length ? ks : undefined, at, item.transform[ch]);
  item.keyframes[ch] = [...ks, { t: at, v, ease: [...ks].reverse().find((k) => k.t < at)?.ease ?? "linear" }].sort((a, b) => a.t - b.t);
}

/** How the stretch from the key at the playhead to the next one moves. */
export function setEase(item: Placed, ch: Channel, t: number, fps: number, ease: Ease): void {
  const k = keyAtTime(item, ch, t, fps);
  if (k) k.ease = ease;
}

/** No more keys on a channel: it keeps the value it has at the playhead. */
export function clearKeys(item: Placed, ch: Channel, t: number): void {
  item.transform[ch] = Math.round(channelAt(item, ch, t) * 1e4) / 1e4;
  delete item.keyframes[ch];
}

/** The times (timeline seconds) of every key of an item, for stepping between them. */
export function keyTimes(item: Placed): number[] {
  const out = new Set<number>();
  for (const ch of CHANNELS) for (const k of keyed(item.keyframes, ch) ?? []) out.add(r3(item.start + k.t));
  return [...out].sort((a, b) => a - b);
}

export function resetPosition(item: Placed): void {
  Object.assign(item.transform, { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false });
  for (const ch of CHANNELS) delete item.keyframes[ch];
}

// --- inset videos and more pieces --------------------------------------------------------------------------

/** Every piece of video that isn't on the main track (insets), with its track. */
export function insetItems(doc: Doc): { item: VideoItem; track: VideoTrack }[] {
  return doc.tracks.flatMap((t) => (t.kind === "video" && !t.main ? t.items.map((item) => ({ item, track: t })) : []));
}

/** Any piece of video by id, main track or inset. */
export function findVideo(doc: Doc, id: string): { item: VideoItem; track: VideoTrack } | null {
  for (const t of doc.tracks) {
    if (t.kind !== "video") continue;
    const item = t.items.find((i) => i.id === id);
    if (item) return { item, track: t };
  }
  return null;
}

/** Add an inset: a part of `assetId` from `sourceIn` for `length` seconds, starting at `at`, in the top right
 * corner. It goes on its own track above the main one (a new one if the insets there would overlap). */
export type Region = NonNullable<NonNullable<VideoItem["pip"]>["region"]>;

export function addInset(doc: Doc, id: string, assetId: string, at: number, sourceIn: number, length: number, region: Region | null = null): string {
  const main = mainTrack(doc).items[0];
  const start = r3(clamp(at, 0, Math.max(0, doc.duration - MIN_ITEM)));
  const len = r3(Math.max(MIN_ITEM, Math.min(length, doc.duration - start)));
  const item: VideoItem = clone({
    ...main, id, assetId, start, sourceIn: r3(sourceIn), sourceOut: r3(sourceIn + len), speed: 1, keepPitch: true, volumeDb: 0,
    muted: assetId === "src", fadeIn: 0, fadeOut: 0, reverse: false, freeze: false, look: null, adjust: {}, effects: [], transitionOut: null,
    layout: { mode: "full", crop: { track: "center", x: 0.5, y: 0.5 }, regions: null, split: 0.5 },
    transform: { x: 0.74, y: 0.2, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {},
    pip: { region, width: 0.38, radius: 28, borderWidth: 0, borderColor: VIDEO_WHITE, shadow: true },
  });
  const free = doc.tracks.find((t): t is VideoTrack => t.kind === "video" && !t.main && t.items.every((o) => o.start >= start + len - EPS || itemEnd(o) <= start + EPS));
  if (free) {
    free.items.push(item);
    free.items.sort((a, b) => a.start - b.start);
  } else {
    const n = doc.tracks.filter((t) => t.kind === "video" && !t.main).length + 1;
    const used = new Set(doc.tracks.map((t) => t.id));
    let tid = `t-inset${n}`;
    for (let k = n; used.has(tid); k++) tid = `t-inset${k + 1}`;
    const track: VideoTrack = { id: tid, kind: "video", name: n > 1 ? `Inset ${n}` : "Inset", main: false, hidden: false, locked: false, muted: false, items: [item] } as VideoTrack;
    // Above the main track and its insets, under the layers and captions.
    const after = doc.tracks.reduce((last, t, i) => (t.kind === "video" ? i : last), 0);
    doc.tracks.splice(after + 1, 0, track);
  }
  return id;
}

/** Move an inset in time (it keeps its length), within the clip. */
export function moveInset(doc: Doc, id: string, start: number): void {
  const found = findVideo(doc, id);
  if (!found || found.track.main) return;
  found.item.start = r3(clamp(start, 0, Math.max(0, doc.duration - itemDuration(found.item))));
  found.track.items.sort((a, b) => a.start - b.start);
}

/** Trim an inset's start or end on the timeline (the picture stays put: trimming the start moves its source
 * in point with it). */
export function trimInset(doc: Doc, id: string, edge: "in" | "out", t: number, sourceDuration: number): void {
  const found = findVideo(doc, id);
  if (!found || found.track.main) return;
  const it = found.item;
  if (edge === "in") {
    const lo = Math.max(0, it.start - it.sourceIn / it.speed);
    const s = clamp(t, lo, itemEnd(it) - MIN_ITEM);
    it.sourceIn = r3(it.sourceIn + (s - it.start) * it.speed);
    it.start = r3(s);
  } else {
    const end = clamp(t, it.start + MIN_ITEM, Math.min(doc.duration, it.start + (sourceDuration - it.sourceIn) / it.speed));
    it.sourceOut = r3(it.sourceIn + (end - it.start) * it.speed);
  }
}

export const isInset = (doc: Doc, id: string) => findVideo(doc, id)?.track.main === false;

export function removeInsets(doc: Doc, ids: string[]): void {
  for (const t of doc.tracks) if (t.kind === "video" && !t.main) t.items = t.items.filter((i) => !ids.includes(i.id));
  doc.tracks = doc.tracks.filter((t) => !(t.kind === "video" && !t.main && t.items.length === 0));
}

/** Add a piece of video to the main track after piece `after` (or at the end): `assetId` from `sourceIn` to
 * `sourceOut`, framed like the piece before it. */
export function addPiece(doc: Doc, id: string, assetId: string, sourceIn: number, sourceOut: number, after?: string): string {
  const items = mainTrack(doc).items;
  const i = after ? items.findIndex((x) => x.id === after) : items.length - 1;
  const like = items[Math.max(0, i)];
  const piece: VideoItem = clone({
    ...like, id, assetId, sourceIn: r3(sourceIn), sourceOut: r3(Math.max(sourceIn + MIN_ITEM, sourceOut)), speed: 1, reverse: false, freeze: false,
    effects: [], keyframes: {}, transitionOut: null, fadeIn: 0, fadeOut: 0, muted: false,
    layout: assetId === like.assetId ? like.layout : { mode: "fit", crop: { track: "center", x: 0.5, y: 0.5 }, regions: null, split: 0.5 },
  });
  items.splice(i + 1, 0, piece);
  relayout(doc);
  return id;
}

/** The document's entry for a picture or video from the project's imported files (added if it isn't there yet). */
export function libraryAsset(doc: Doc, kind: "image" | "video", libraryId: number, name: string): string {
  const found = Object.keys(doc.assets).find((k) => doc.assets[k].kind === kind && doc.assets[k].libraryId === libraryId);
  if (found) return found;
  const key = `${kind === "image" ? "img" : "vid"}-${libraryId}`;
  doc.assets[key] = { kind, source: "library", libraryId, name };
  return key;
}

// --- layouts ---------------------------------------------------------------------------------------------------

/** The width / height of each slot of a split or side-by-side layout, in frame pixels. */
export function slotAspects(mode: "split" | "side", split: number, outW: number, outH: number): [number, number] {
  const [a, b] = slots(mode, split, outW, outH);
  return [a[2] / a[3], b[2] / b[3]];
}

/** A box given a slot's shape (`aspect`, in pixels of a `srcW` x `srcH` picture), about the same centre and as
 * wide as before where it fits. */
export function reshape(r: Region, aspect: number, srcW: number, srcH: number): Region {
  let w = r.w;
  let h = (w * srcW) / (aspect * srcH);
  if (h > 1) {
    h = 1;
    w = (aspect * srcH) / srcW;
  }
  return fitRegion({ x: r.x + (r.w - w) / 2, y: r.y + (r.h - h) / 2, w, h });
}

/** Change the first part's share of a split or side-by-side layout; both boxes keep the shapes of their slots. */
export function setSplit(doc: Doc, ids: string[], split: number, srcW: number, srcH: number): void {
  for (const it of mainTrack(doc).items) {
    const l = it.layout;
    if (!ids.includes(it.id) || (l.mode !== "split" && l.mode !== "side")) continue;
    l.split = Math.round(clamp(split, 0.25, 0.75) * 100) / 100;
    if (l.regions) {
      const asp = slotAspects(l.mode, l.split, doc.canvas.width, doc.canvas.height);
      l.regions = [reshape(l.regions[0], asp[0], srcW, srcH), reshape(l.regions[1], asp[1], srcW, srcH)];
    }
  }
}

/** Put the two parts of a split or side-by-side layout the other way round (each in the other's slot shape). */
export function swapRegions(doc: Doc, ids: string[], srcW: number, srcH: number): void {
  for (const it of mainTrack(doc).items) {
    const l = it.layout;
    if (!ids.includes(it.id) || !l.regions || (l.mode !== "split" && l.mode !== "side")) continue;
    l.split = Math.round((1 - l.split) * 100) / 100;
    const asp = slotAspects(l.mode, l.split, doc.canvas.width, doc.canvas.height);
    l.regions = [reshape(l.regions[1], asp[0], srcW, srcH), reshape(l.regions[0], asp[1], srcW, srcH)];
  }
}
