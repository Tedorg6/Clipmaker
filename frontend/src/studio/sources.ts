// What the timeline draws from: the source video's thumbnails and sound levels (made when the video was
// opened), its words with their times, fetched for the stretch of the video the clip uses, and the waveforms
// and beats of the music and sounds added to the clip.
import { useEffect, useMemo, useState } from "react";
import { api, type BuiltinSound, type ProjectDetail, type WindowWord } from "../api/client";
import { mainTrack, speaks, type Doc } from "./doc";

export type StripInfo = { interval: number; tile_w: number; tile_h: number; cols: number; rows: number; count: number; sheets: string[] };
export type Wave = { step: number; peaks: number[] };

function useJson<T>(url: string | null | undefined): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    if (!url) return;
    let alive = true;
    fetch(url)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => alive && d && setData(d as T))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [url]);
  return data;
}

export function useWave(project: ProjectDetail): Wave | null {
  const d = useJson<{ step: number; peaks: number[] }>(project.waveform_url);
  return useMemo(() => (d ? { step: d.step, peaks: d.peaks } : null), [d]);
}

export type Strip = StripInfo & { images: HTMLImageElement[] };

/** The thumbnail sheets, loaded as images so the timeline can draw from them. */
export function useStrip(project: ProjectDetail): Strip | null {
  const info = useJson<StripInfo>(project.strip_url);
  const [strip, setStrip] = useState<Strip | null>(null);
  useEffect(() => {
    if (!info || !project.strip_url) return;
    const base = project.strip_url.replace(/strip\.json(\?.*)?$/, "");
    let alive = true;
    const images = info.sheets.map((name) => {
      const img = new Image();
      img.decoding = "async";
      img.src = base + name;
      return img;
    });
    Promise.all(images.map((img) => img.decode().catch(() => undefined))).then(() => alive && setStrip({ ...info, images }));
    return () => {
      alive = false;
    };
  }, [info, project.strip_url]);
  return strip;
}

export type Words = { words: WindowWord[]; from: number; to: number };

/** The transcript's words over the part of the video the clip's pieces use (plus a margin to trim into). */
export function useWords(project: ProjectDetail, doc: Doc): Words | null {
  const hasSpeech = project.has_transcript && !project.no_speech;
  const items = mainTrack(doc).items.filter((i) => i.assetId === "src");
  const lo = Math.min(...items.map((i) => i.sourceIn));
  const hi = Math.max(...items.map((i) => i.sourceOut));
  const [words, setWords] = useState<Words | null>(null);
  const covered = words && words.from <= lo && words.to >= hi;
  useEffect(() => {
    if (!hasSpeech || covered) return;
    const from = Math.max(0, lo - 60);
    const to = hi + 60;
    let alive = true;
    api
      .words(project.id, from, to)
      .then((w) => alive && setWords({ words: w.words, from, to }))
      .catch(() => alive && setWords({ words: [], from, to }));
    return () => {
      alive = false;
    };
  }, [hasSpeech, covered, lo, hi, project.id]);
  return hasSpeech ? words : { words: [], from: 0, to: Infinity };
}

/** Where each heard word starts and ends on the timeline (a word belongs to a piece when its middle is in it). */
export function wordEdges(doc: Doc, words: WindowWord[]): number[] {
  const out: number[] = [];
  for (const it of mainTrack(doc).items) {
    if (!speaks(it)) continue;
    for (const w of words) {
      const mid = (w.start + w.end) / 2;
      if (mid < it.sourceIn || mid > it.sourceOut) continue;
      out.push(it.start + (Math.max(w.start, it.sourceIn) - it.sourceIn) / it.speed, it.start + (Math.min(w.end, it.sourceOut) - it.sourceIn) / it.speed);
    }
  }
  return out;
}

// --- music and sounds ----------------------------------------------------------------------------------------

/** What the timeline draws for a sound: its waveform (a peak every `step` seconds of the file) and its beats. */
export type SoundInfo = { duration: number; step: number; peaks: number[]; beats: number[] };

const soundInfos = new Map<string, Promise<SoundInfo | null>>();
let builtins: Promise<BuiltinSound[]> | null = null;

/** The built-in sound effects (made by the app on first run), loaded once. */
export function builtinSounds(): Promise<BuiltinSound[]> {
  builtins ??= api.sounds().catch(() => {
    builtins = null;
    return [];
  });
  return builtins;
}

function loadInfo(doc: Doc, assetId: string, wave: Wave | null, sourceDuration: number): Promise<SoundInfo | null> | null {
  const a = doc.assets[assetId];
  if (!a) return null;
  if (a.source === "project") return wave ? Promise.resolve({ duration: sourceDuration, step: wave.step, peaks: wave.peaks, beats: [] }) : null;
  const key = a.source === "library" ? `lib:${a.libraryId}` : `builtin:${a.name}`;
  let p = soundInfos.get(key);
  if (!p) {
    if (a.source === "library" && a.libraryId != null) {
      p = api.assetSound(a.libraryId).catch(() => null);
    } else if (a.source === "builtin" && a.name?.startsWith("sound:")) {
      const name = a.name.slice(6);
      p = builtinSounds().then((all) => {
        const b = all.find((x) => x.name === name);
        return b ? { duration: b.duration, step: b.step, peaks: b.peaks, beats: [] } : null;
      });
    } else return null;
    soundInfos.set(key, p);
  }
  return p;
}

/** The waveform and beats of every sound the document uses, by asset id (filled in as they arrive). */
export function useSoundInfo(doc: Doc, wave: Wave | null, sourceDuration: number): Map<string, SoundInfo> {
  const [infos, setInfos] = useState(() => new Map<string, SoundInfo>());
  const ids = useMemo(
    () => [...new Set(doc.tracks.flatMap((t) => (t.kind === "audio" ? t.items.map((i) => i.assetId) : [])))].sort().join("|"),
    [doc.tracks],
  );
  useEffect(() => {
    let alive = true;
    const wanted = ids ? ids.split("|") : [];
    Promise.all(wanted.map(async (id) => [id, await loadInfo(doc, id, wave, sourceDuration)] as const)).then((pairs) => {
      if (!alive) return;
      const next = new Map<string, SoundInfo>();
      for (const [id, info] of pairs) if (info) next.set(id, info);
      setInfos(next);
    });
    return () => {
      alive = false;
    };
  }, [ids, wave, sourceDuration]); // eslint-disable-line react-hooks/exhaustive-deps
  return infos;
}

// --- reversed pieces -----------------------------------------------------------------------------------------

const reversedCopies = new Map<string, string>(); // what was asked for -> the copy's address
const reversedAsked = new Set<string>();
const reversedWanted = new Map<string, { key: string; timer: ReturnType<typeof setTimeout> }>(); // per piece
const reversedListeners = new Set<() => void>();

/** Called when a reversed copy becomes ready. */
export function onReversedReady(fn: () => void): () => void {
  reversedListeners.add(fn);
  return () => void reversedListeners.delete(fn);
}

/**
 * The light copy of a reversed piece's part, played backwards (made by the server, kept), or null until it is
 * ready. A piece being trimmed asks for a new part with every move: only the part it still wants half a second
 * later is made.
 */
export function reversedUrl(clipId: number, pieceId: string, libraryId: number | null, start: number, end: number): string | null {
  const key = `${clipId}|${libraryId ?? "src"}|${start.toFixed(3)}|${end.toFixed(3)}`;
  const ready = reversedCopies.get(key);
  if (ready) return ready;
  if (reversedAsked.has(key)) return null;
  const was = reversedWanted.get(pieceId);
  if (was?.key === key) return null;
  if (was) clearTimeout(was.timer);
  const timer = setTimeout(() => {
    reversedWanted.delete(pieceId);
    reversedAsked.add(key);
    api
      .reversed(clipId, start, end, libraryId)
      .then((r) => {
        reversedCopies.set(key, r.url);
        for (const fn of reversedListeners) fn();
      })
      .catch(() => setTimeout(() => reversedAsked.delete(key), 5000)); // try again a little later
  }, 500);
  reversedWanted.set(pieceId, { key, timer });
  return null;
}
