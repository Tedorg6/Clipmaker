// Changes to the document's sound: music, sound effects and sound detached from a piece of video (audio tracks),
// and the fades on pieces. Pure functions on a draft document, like ops.ts; the editor wraps them in edits.
import { audioTracks, itemDuration, mainTrack, MIN_ITEM, soundDuration, type AudioItem, type AudioTrack, type Doc } from "./doc";
import { newId } from "./ops";

export type Role = "music" | "effects" | "voice";
const TRACK_NAMES: Record<Role, string> = { music: "Music", effects: "Sounds", voice: "Voice" };
export const FADE_MAX = 10; // seconds, as the document allows
export const MUSIC_VOLUME = -6; // dB: a new song sits under the voice
export const DUCK_DEFAULT = -12;
const MAX_LENGTH = 4 * 3600;

export function findSound(doc: Doc, id: string): { track: AudioTrack; item: AudioItem; index: number } | null {
  for (const track of audioTracks(doc)) {
    const index = track.items.findIndex((i) => i.id === id);
    if (index >= 0) return { track, item: track.items[index], index };
  }
  return null;
}

export const isSound = (doc: Doc, id: string) => findSound(doc, id) !== null;

/** The track sounds of this kind go on (made the first time, after the others). */
export function soundTrack(doc: Doc, role: Role): AudioTrack {
  const found = audioTracks(doc).find((t) => t.role === role && !t.locked);
  if (found) return found;
  const ids = new Set(doc.tracks.map((t) => t.id));
  let id = `t-${role}`;
  for (let n = 2; ids.has(id); n++) id = `t-${role}${n}`;
  const track = { id, kind: "audio", role, name: TRACK_NAMES[role], muted: false, hidden: false, locked: false, items: [] } as unknown as AudioTrack;
  doc.tracks.push(track);
  return track;
}

/** The document's name for an imported sound file or a built-in sound (added to its assets the first time). */
export function soundAsset(doc: Doc, source: { libraryId: number } | { builtin: string }): string {
  const key = "libraryId" in source ? `audio-${source.libraryId}` : `sound-${source.builtin}`;
  if (!doc.assets[key]) {
    doc.assets[key] = "libraryId" in source
      ? { kind: "audio", source: "library", libraryId: source.libraryId, name: null }
      : { kind: "audio", source: "builtin", libraryId: null, name: `sound:${source.builtin}` };
  }
  return key;
}

function newItem(id: string, assetId: string, start: number, sourceOut: number): AudioItem {
  return {
    id, type: "audio", assetId, start, sourceIn: 0, sourceOut, speed: 1, volumeDb: 0, muted: false, fadeIn: 0, fadeOut: 0,
    loop: false, length: null, duck: { enabled: false, amountDb: DUCK_DEFAULT },
  } as AudioItem;
}

/** A song at `at`, cut to end with the clip, a little under the voice, getting quieter when people talk. */
export function addMusic(doc: Doc, libraryId: number, fileLength: number, at: number, speech: boolean): string {
  const assetId = soundAsset(doc, { libraryId });
  const start = Math.max(0, Math.min(at, doc.duration - MIN_ITEM));
  const room = Math.max(MIN_ITEM, doc.duration - start);
  const it = newItem(newId(doc, "a"), assetId, start, Math.min(fileLength, room));
  it.volumeDb = MUSIC_VOLUME;
  it.fadeIn = Math.min(0.5, soundDuration(it) / 4);
  it.fadeOut = Math.min(1.5, soundDuration(it) / 4);
  it.duck = { enabled: speech, amountDb: DUCK_DEFAULT };
  soundTrack(doc, "music").items.push(it);
  return it.id;
}

/** A sound effect (built-in or imported) at `at`, as it is. */
export function addSound(doc: Doc, source: { libraryId: number } | { builtin: string }, fileLength: number, at: number): string {
  const assetId = soundAsset(doc, source);
  const it = newItem(newId(doc, "a"), assetId, Math.max(0, Math.min(at, doc.duration - 0.05)), fileLength);
  soundTrack(doc, "effects").items.push(it);
  return it.id;
}

export function moveSound(doc: Doc, id: string, start: number): void {
  const f = findSound(doc, id);
  if (f) f.item.start = Math.max(0, Math.min(start, Math.max(0, doc.duration - 0.05)));
}

/** Move an edge of a sound to timeline time `t`. `fileLength` is how long its file is (the end can't pass it). */
export function trimSound(doc: Doc, id: string, edge: "in" | "out", t: number, fileLength: number): void {
  const f = findSound(doc, id);
  if (!f) return;
  const it = f.item;
  const end = it.start + soundDuration(it);
  if (edge === "in") {
    const to = Math.max(0, Math.min(t, end - MIN_ITEM));
    if (it.loop) {
      it.length = Math.max(MIN_ITEM, end - to);
    } else {
      // The start moves, and the sound under it: what played at `to` still plays there.
      const into = Math.max(-it.sourceIn / it.speed, to - it.start);
      it.sourceIn = Math.max(0, it.sourceIn + into * it.speed);
      it.start = it.start + into;
      return void clampFades(it);
    }
    it.start = to;
  } else if (it.loop) {
    it.length = Math.min(MAX_LENGTH, Math.max(MIN_ITEM, t - it.start));
  } else {
    it.sourceOut = Math.min(fileLength, Math.max(it.sourceIn + MIN_ITEM * it.speed, it.sourceIn + (t - it.start) * it.speed));
  }
  clampFades(it);
}

function clampFades(it: AudioItem): void {
  const d = soundDuration(it);
  it.fadeIn = Math.min(it.fadeIn, d, FADE_MAX);
  it.fadeOut = Math.min(it.fadeOut, d, FADE_MAX);
}

/** Set a fade of a sound, or of a piece of video, in seconds (0 for none). */
export function setFade(doc: Doc, id: string, edge: "in" | "out", seconds: number): void {
  const sound = findSound(doc, id)?.item;
  const piece = sound ? null : mainTrack(doc).items.find((i) => i.id === id);
  const target = sound ?? piece;
  if (!target) return;
  const d = sound ? soundDuration(sound) : itemDuration(piece!);
  const v = Math.round(Math.max(0, Math.min(seconds, d, FADE_MAX)) * 100) / 100;
  if (edge === "in") target.fadeIn = v;
  else target.fadeOut = v;
}

/** Loop a song until the clip ends (or stop looping: it plays once again, up to where its file ends). */
export function loopToFit(doc: Doc, id: string, on: boolean): void {
  const f = findSound(doc, id);
  if (!f) return;
  const it = f.item;
  if (on) {
    it.loop = true;
    it.length = Math.min(MAX_LENGTH, Math.max(MIN_ITEM, doc.duration - it.start));
  } else {
    it.loop = false;
    it.length = null;
  }
  clampFades(it);
}

/** Move the sound of pieces to their own items on a Voice track, where they can be moved apart from the
 * pictures; the pieces are then muted. Returns the new sound items' ids. */
export function detachAudio(doc: Doc, pieceIds: string[]): string[] {
  const made: string[] = [];
  for (const p of mainTrack(doc).items) {
    if (!pieceIds.includes(p.id) || p.muted) continue;
    const it = newItem(newId(doc, "a"), p.assetId, p.start, p.sourceOut);
    Object.assign(it, { sourceIn: p.sourceIn, speed: p.speed, volumeDb: p.volumeDb, fadeIn: p.fadeIn, fadeOut: p.fadeOut });
    soundTrack(doc, "voice").items.push(it);
    p.muted = true;
    p.fadeIn = 0;
    p.fadeOut = 0;
    made.push(it.id);
  }
  return made;
}

/** Remove sounds; a sound track left empty goes too. */
export function removeSounds(doc: Doc, ids: string[]): void {
  for (const t of audioTracks(doc)) t.items = t.items.filter((i) => !ids.includes(i.id));
  doc.tracks = doc.tracks.filter((t) => t.kind !== "audio" || t.items.length > 0);
}

/** Sound items that overlap in time sit in rows, like layers. */
export function soundRows(items: AudioItem[]): Map<string, number> {
  const ends: number[] = [];
  const rows = new Map<string, number>();
  for (const it of [...items].sort((a, b) => a.start - b.start)) {
    let r = ends.findIndex((e) => e <= it.start + 1e-6);
    if (r < 0) {
      r = ends.length;
      ends.push(0);
    }
    ends[r] = it.start + soundDuration(it);
    rows.set(it.id, r);
  }
  return rows;
}

/** Where the beats of a music item fall on the timeline (its file's beats, through its trim, speed and loop). */
export function itemBeats(it: AudioItem, beats: number[], limit = 2000): number[] {
  const out: number[] = [];
  const unit = it.sourceOut - it.sourceIn;
  const end = it.start + soundDuration(it);
  if (unit <= 0) return out;
  const inside = beats.filter((b) => b >= it.sourceIn && b < it.sourceOut);
  for (let k = 0; ; k++) {
    const base = it.start + (k * unit) / it.speed;
    if (base >= end || out.length >= limit) break;
    for (const b of inside) {
      const t = base + (b - it.sourceIn) / it.speed;
      if (t >= end) break;
      out.push(Math.round(t * 1000) / 1000);
    }
    if (!it.loop) break;
  }
  return out;
}

/** Every beat on the timeline, for snapping: `beatsOf` gives a sound asset's beats, if it has any. */
export function timelineBeats(doc: Doc, beatsOf: (assetId: string) => number[] | undefined): number[] {
  const out: number[] = [];
  for (const t of audioTracks(doc)) {
    if (t.muted || t.hidden) continue;
    for (const it of t.items) {
      const b = beatsOf(it.assetId);
      if (b?.length && !it.muted) out.push(...itemBeats(it, b));
    }
  }
  out.sort((a, b) => a - b);
  return out.filter((t, i) => i === 0 || t - out[i - 1] > 0.01); // the same song twice: its beats once
}
