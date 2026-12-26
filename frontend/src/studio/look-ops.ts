// Document edits for looks, adjustments and effects. Each works on the pieces it is given (the selection, or the
// piece under the playhead when nothing is selected).
import { itemDuration, mainTrack, type Doc, type EffectRef, type VideoItem } from "./doc";
import { newEffect } from "./effects";
import { setTransition } from "./ops";

/** The pieces a look or effect goes on: the selected ones, or the one under the playhead. */
export function targetPieces(doc: Doc, selection: string[], time: number): VideoItem[] {
  const items = mainTrack(doc).items;
  const picked = items.filter((i) => selection.includes(i.id));
  if (picked.length) return picked;
  const at = items.find((i) => time >= i.start && time < i.start + itemDuration(i)) ?? items[items.length - 1];
  return at ? [at] : [];
}

const each = (d: Doc, ids: string[], f: (it: VideoItem) => void) => {
  for (const it of mainTrack(d).items) if (ids.includes(it.id)) f(it);
};

export function setLook(d: Doc, ids: string[], look: string | null, strength?: number): void {
  each(d, ids, (it) => {
    it.look = look ? { id: look, strength: strength ?? it.look?.strength ?? 1 } : null;
  });
}

export function setStrength(d: Doc, ids: string[], strength: number): void {
  each(d, ids, (it) => {
    if (it.look) it.look.strength = Math.min(1, Math.max(0, strength));
  });
}

export function setAdjust(d: Doc, ids: string[], key: string, value: number): void {
  each(d, ids, (it) => {
    const a = { ...(it.adjust ?? {}) };
    if (Math.abs(value) < 1e-9) delete a[key];
    else a[key] = value;
    it.adjust = a;
  });
}

export function resetAdjust(d: Doc, ids: string[]): void {
  each(d, ids, (it) => {
    it.adjust = {};
  });
}

/** Copy one piece's look and adjustments to every piece. */
export function lookToAll(d: Doc, fromId: string): void {
  const items = mainTrack(d).items;
  const from = items.find((i) => i.id === fromId);
  if (!from) return;
  for (const it of items) {
    it.look = from.look ? { ...from.look } : null;
    it.adjust = { ...(from.adjust ?? {}) };
  }
}

/** Add an effect to each piece at the playhead (or at its start when the playhead is elsewhere). */
export function addEffect(d: Doc, ids: string[], id: string, time: number): void {
  each(d, ids, (it) => {
    const local = time - it.start;
    const inside = local >= 0 && local < itemDuration(it) - 0.1;
    const start = id === "blur-out" ? Math.max(0, itemDuration(it) - 0.6) : inside ? Math.round(local * 10) / 10 : 0;
    it.effects = [...(it.effects ?? []), newEffect(id, start)];
  });
}

const effectsOf = (d: Doc, pieceId: string): EffectRef[] | null => {
  const it = mainTrack(d).items.find((i) => i.id === pieceId);
  return it ? (it.effects ??= []) : null;
};

export function updateEffect(d: Doc, pieceId: string, index: number, change: Partial<EffectRef> & { params?: Record<string, number | string> }): void {
  const list = effectsOf(d, pieceId);
  const e = list?.[index];
  if (!e) return;
  if (change.params) e.params = { ...(e.params ?? {}), ...change.params };
  if (change.start !== undefined) e.start = Math.max(0, change.start);
  if (change.enabled !== undefined) e.enabled = change.enabled;
}

export function removeEffect(d: Doc, pieceId: string, index: number): void {
  effectsOf(d, pieceId)?.splice(index, 1);
}

/** Move an effect up (-1) or down (+1) the list: effects are drawn from the top down. */
export function moveEffect(d: Doc, pieceId: string, index: number, by: -1 | 1): void {
  const list = effectsOf(d, pieceId);
  if (!list || index + by < 0 || index + by >= list.length) return;
  const [e] = list.splice(index, 1);
  list.splice(index + by, 0, e);
}

/** Every cut gets this transition (or none), each as long as asked or as long as both neighbouring pieces allow. */
export function transitionToAll(d: Doc, transition: { id: string; duration: number } | null): void {
  const items = mainTrack(d).items;
  const ids = items.slice(0, -1).map((i) => i.id);
  for (const id of ids) {
    const list = mainTrack(d).items;
    const i = list.findIndex((x) => x.id === id);
    const room = Math.floor((Math.min(itemDuration(list[i]), itemDuration(list[i + 1])) / 2) * 10) / 10;
    const dur = transition ? Math.min(transition.duration, room) : 0;
    setTransition(d, id, transition && dur >= 0.1 ? { id: transition.id, duration: dur } : null);
  }
}
