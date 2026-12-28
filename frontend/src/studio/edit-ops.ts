// Copy and paste, markers, "delete and close the gap", and setting the selected item's start or end at the
// playhead (I and O). Like ops.ts, each one changes the document it is given and leaves it valid.
import { itemDuration, mainTrack, MIN_ITEM, type AudioItem, type Doc, type OverlayItem, type VideoItem } from "./doc";
import { clone, itemIndexAt, newId, r3, relayout, trimAtTimeline } from "./ops";
import { findLayer, isLayer, layersTrack, MIN_LAYER, overlayTracks, trimLayer } from "./overlay-ops";
import { findSound, isSound, trimSound } from "./sound-ops";

/** What Ctrl+C keeps: pieces of the video, layers, or sounds, with where the first one started. */
export type Clipboard =
  | { kind: "pieces"; items: VideoItem[] }
  | { kind: "layers"; items: { item: OverlayItem; trackId: string }[]; from: number }
  | { kind: "sounds"; items: { item: AudioItem; trackId: string }[]; from: number };

const soundEnd = (it: AudioItem) => it.start + (it.sourceOut - it.sourceIn) / (it.speed || 1);

/** A copy of what's selected (one kind at a time: sounds, then layers, then pieces), or null. */
export function copyOf(doc: Doc, selection: string[]): Clipboard | null {
  const ids = selection.filter((s) => s !== "captions");
  const sounds = ids.map((id) => (isSound(doc, id) ? findSound(doc, id) : null)).filter((f) => f !== null);
  if (sounds.length) {
    return { kind: "sounds", items: sounds.map((f) => ({ item: clone(f.item), trackId: f.track.id })), from: Math.min(...sounds.map((f) => f.item.start)) };
  }
  const layers = ids.map((id) => (isLayer(doc, id) ? findLayer(doc, id) : null)).filter((f) => f !== null && f.item.type !== "progress");
  if (layers.length) {
    return { kind: "layers", items: layers.map((f) => ({ item: clone(f!.item), trackId: f!.track.id })), from: Math.min(...layers.map((f) => f!.item.start)) };
  }
  const pieces = mainTrack(doc).items.filter((it) => ids.includes(it.id));
  return pieces.length ? { kind: "pieces", items: pieces.map((it) => clone(it)) } : null;
}

/**
 * Paste at timeline time `t`: layers and sounds keep their spacing from there; pieces go in after the piece
 * under the playhead. Returns the new ids, to select them.
 */
export function pasteAt(doc: Doc, clip: Clipboard, t: number): string[] {
  const made: string[] = [];
  if (clip.kind === "pieces") {
    const items = mainTrack(doc).items;
    let at = itemIndexAt(doc, t) + 1;
    for (const src of clip.items) {
      const id = newId(doc, "v");
      items.splice(at++, 0, { ...clone(src), id, transitionOut: null });
      made.push(id);
    }
    relayout(doc);
    return made;
  }
  if (clip.kind === "layers") {
    for (const { item, trackId } of clip.items) {
      const track = overlayTracks(doc).find((tr) => tr.id === trackId && !tr.locked) ?? layersTrack(doc);
      const copy = clone(item);
      copy.id = newId(doc, item.id.replace(/\d+$/, "") || "x");
      copy.start = r3(Math.max(0, Math.min(t + (item.start - clip.from), doc.duration - MIN_LAYER)));
      copy.duration = r3(Math.max(MIN_LAYER, Math.min(item.duration, doc.duration - copy.start)));
      track.items.push(copy);
      made.push(copy.id);
    }
    return made;
  }
  for (const { item, trackId } of clip.items) {
    const track = doc.tracks.find((tr) => tr.id === trackId && tr.kind === "audio");
    if (!track || track.kind !== "audio") continue;
    const copy = clone(item);
    copy.id = newId(doc, "a");
    copy.start = r3(Math.max(0, Math.min(t + (item.start - clip.from), Math.max(0, doc.duration - 0.05))));
    track.items.push(copy);
    made.push(copy.id);
  }
  return made;
}

/**
 * Delete and close the gap: layers and sounds after a deleted one on the same track move earlier by its
 * length. Pieces of the video always close up, so for them this is the same as Delete.
 * Returns how many were removed.
 */
export function rippleDelete(doc: Doc, ids: string[]): number {
  let n = 0;
  for (const id of ids) {
    const layer = findLayer(doc, id);
    if (layer && !layer.track.locked) {
      const { start, duration } = layer.item;
      layer.track.items.splice(layer.index, 1);
      for (const it of layer.track.items) if (it.start >= start + duration - 1e-6) it.start = r3(it.start - duration);
      n++;
      continue;
    }
    const sound = findSound(doc, id);
    if (sound) {
      const { start } = sound.item;
      const length = soundEnd(sound.item) - start;
      sound.track.items.splice(sound.index, 1);
      for (const it of sound.track.items) if (it.start >= start + length - 1e-6) it.start = r3(Math.max(0, it.start - length));
      n++;
    }
  }
  const pieces = ids.filter((id) => mainTrack(doc).items.some((it) => it.id === id));
  if (pieces.length && pieces.length < mainTrack(doc).items.length) {
    mainTrack(doc).items = mainTrack(doc).items.filter((it) => !pieces.includes(it.id));
    relayout(doc);
    n += pieces.length;
  }
  return n;
}

/**
 * I and O: the selected item's start ("in") or end ("out") moves to the playhead. Only inside the item, so it
 * gets shorter and never runs past its file; it has to stay at least the shortest length.
 * Returns whether anything changed.
 */
export function edgeAtPlayhead(doc: Doc, id: string, edge: "in" | "out", t: number): boolean {
  const piece = mainTrack(doc).items.find((it) => it.id === id);
  if (piece) {
    const end = piece.start + itemDuration(piece);
    if (t <= piece.start + MIN_ITEM || t >= end - MIN_ITEM) return false;
    trimAtTimeline(doc, id, edge, t, Number.POSITIVE_INFINITY);
    return true;
  }
  const layer = findLayer(doc, id);
  if (layer) {
    const { start, duration } = layer.item;
    if (layer.track.locked || t <= start + MIN_LAYER || t >= start + duration - MIN_LAYER) return false;
    trimLayer(doc, id, edge, t);
    return true;
  }
  const sound = findSound(doc, id);
  if (sound) {
    if (t <= sound.item.start + 0.05 || t >= soundEnd(sound.item) - 0.05) return false;
    trimSound(doc, id, edge, t, Number.POSITIVE_INFINITY);
    return true;
  }
  return false;
}

/** M: a marker at `t`, or, if there is one within half a frame, none. Markers stay in time order. */
export function toggleMarker(doc: Doc, t: number, fps: number): "added" | "removed" {
  const near = doc.markers.findIndex((m) => Math.abs(m.t - t) <= 0.5 / fps + 1e-6);
  if (near >= 0) {
    doc.markers.splice(near, 1);
    return "removed";
  }
  doc.markers.push({ t: r3(Math.max(0, Math.min(t, doc.duration))), note: "" });
  doc.markers.sort((a, b) => a.t - b.t);
  return "added";
}
