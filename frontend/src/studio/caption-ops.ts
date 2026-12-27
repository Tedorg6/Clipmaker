// Changes to the captions from the timeline and the transcript: fixing a caption's words, moving its edges,
// splitting and joining captions, and cutting or bringing back words of the video (edit by text).
//
// The caption layout numbers words along the timeline; the document keys changes by the word's number in the
// transcript. `CaptionLayout.sources` maps one to the other.
import type { CaptionLayout, WindowWord } from "../api/client";
import { captionsTrack, itemEnd, mainTrack, speaks, type Doc, type VideoItem } from "./doc";
import { newId, r3, relayout, sourceTimeAt } from "./ops";

const MIN_PIECE = 0.1; // seconds: shorter pieces left by a cut are dropped
const NEAR = 0.05;

export function sourceOf(lay: CaptionLayout, n: number): number | null {
  const v = lay.sources?.[String(n)];
  return v === undefined ? null : v;
}

/** Fix the words of one caption from what was typed. Words keep their moments: the typed words go to them in
 * order; extra typed words join the last one, and words with nothing typed are hidden. */
export function fixCaption(doc: Doc, lay: CaptionLayout, group: number, typed: string): number {
  const t = captionsTrack(doc);
  const g = lay.groups[group];
  if (!t || !g) return 0;
  const nums = g.lines.flatMap((l) => l.words);
  const tokens = typed.trim().split(/\s+/).filter(Boolean);
  let changed = 0;
  nums.forEach((n, k) => {
    const i = sourceOf(lay, n);
    if (i === null) return;
    const word = k === nums.length - 1 ? tokens.slice(k).join(" ") : tokens[k] ?? "";
    const shown = lay.texts[String(n)] ?? "";
    if (word.toLocaleLowerCase() === shown.toLocaleLowerCase()) return;
    t.wordEdits[String(i)] = word.slice(0, 60);
    changed++;
  });
  return changed;
}

/** Always start a new caption at this transcript word. */
export function breakAt(doc: Doc, i: number): void {
  const t = captionsTrack(doc);
  if (!t) return;
  t.joins = t.joins.filter((x) => x !== i);
  if (!t.breaks.includes(i)) t.breaks = [...t.breaks, i].sort((a, b) => a - b);
}

/** Never start a new caption at this transcript word (join it to the caption before). */
export function joinAt(doc: Doc, i: number): void {
  const t = captionsTrack(doc);
  if (!t) return;
  t.breaks = t.breaks.filter((x) => x !== i);
  if (!t.joins.includes(i)) t.joins = [...t.joins, i].sort((a, b) => a - b);
}

/** The moment in the video (source seconds) under a timeline time. */
export function sourceAt(doc: Doc, t: number): number {
  const items = mainTrack(doc).items;
  const it = items.find((i) => t >= i.start - 1e-6 && t <= itemEnd(i) + 1e-6) ?? (t < items[0].start ? items[0] : items[items.length - 1]);
  return sourceTimeAt(it, Math.max(it.start, Math.min(t, itemEnd(it))));
}

/** Move when a word starts or ends (timeline seconds), stored as moments in the video. */
export function retimeWord(doc: Doc, i: number, start: number, end: number): void {
  const t = captionsTrack(doc);
  if (!t || end - start < 0.05) return;
  t.wordTimes[String(i)] = [r3(sourceAt(doc, start)), r3(sourceAt(doc, end))];
}

// --- edit by text ------------------------------------------------------------------------------------------

/** Is a word heard in the clip (its middle inside a piece)? */
export function isKept(doc: Doc, w: { start: number; end: number }): boolean {
  const mid = (w.start + w.end) / 2;
  return mainTrack(doc).items.some((it) => speaks(it) && mid >= it.sourceIn && mid <= it.sourceOut);
}

/** The words from the clip's first moment to its last, in the order they were said. */
export function clipWords(doc: Doc, words: WindowWord[]): WindowWord[] {
  const items = mainTrack(doc).items.filter((i) => i.assetId === "src");
  if (!items.length) return [];
  const lo = Math.min(...items.map((i) => i.sourceIn));
  const hi = Math.max(...items.map((i) => i.sourceOut));
  return words.filter((w) => (w.start + w.end) / 2 >= lo - 0.01 && (w.start + w.end) / 2 <= hi + 0.01);
}

/** The stretch of video to take out for words `a`..`b` of `list`: from a little before the first word to a
 * little after the last, so nothing of them is left, but never into the word before or after. A short pause
 * stays on each side, so the words that remain don't run into each other. */
export function spanOf(list: WindowWord[], a: number, b: number): [number, number] {
  const first = list[a];
  const last = list[b];
  const prev = list[a - 1];
  const next = list[b + 1];
  const s0 = prev ? Math.max(prev.end, first.start - NEAR) : first.start - NEAR;
  const s1 = next ? Math.min(next.start, last.end + NEAR) : last.end + NEAR;
  return [r3(Math.max(0, s0)), r3(s1)];
}

/** The stretch to take out for a whole sentence (words `a`..`b` of `list`): from just before its first word
 * to just before the word after it, so the pause after the sentence goes with it and the one before stays. */
export function sentenceSpan(list: WindowWord[], a: number, b: number): [number, number] {
  const [s0] = spanOf(list, a, b);
  const next = list[b + 1];
  const s1 = next ? Math.max(list[b].end + NEAR, next.start - NEAR) : list[b].end + NEAR;
  return [s0, r3(s1)];
}

/** Take words out by their numbers in the transcript (neighbours go as one cut). Returns how many went. */
export function cutWordNumbers(doc: Doc, list: WindowWord[], numbers: number[]): number {
  const at = new Map(list.map((w, k) => [w.i, k]));
  const ks = [...new Set(numbers)].map((i) => at.get(i)).filter((k): k is number => k !== undefined).sort((a, b) => a - b);
  const runs: [number, number][] = [];
  for (const k of ks) {
    const last = runs[runs.length - 1];
    if (last && last[1] === k - 1) last[1] = k;
    else runs.push([k, k]);
  }
  let n = 0;
  for (const [a, b] of runs.reverse()) {
    const [s0, s1] = spanOf(list, a, b);
    if (cutSource(doc, s0, s1)) n += b - a + 1;
  }
  return n;
}

/** Take whole sentences out, each given by its words' numbers in the transcript. Returns how many went. */
export function cutSentences(doc: Doc, list: WindowWord[], sentences: number[][]): number {
  const at = new Map(list.map((w, k) => [w.i, k]));
  const spans: [number, number][] = [];
  for (const ws of sentences) {
    const ks = ws.map((i) => at.get(i)).filter((k): k is number => k !== undefined);
    if (ks.length) spans.push(sentenceSpan(list, Math.min(...ks), Math.max(...ks)));
  }
  let n = 0;
  for (const [s0, s1] of spans.sort((x, y) => y[0] - x[0])) if (cutSource(doc, s0, s1)) n++;
  return n;
}

/** Take a stretch of the video out of the clip: pieces that cover it are trimmed or split. Only pieces whose
 * words are heard are touched (an imported video's times are its own; a held frame or a backwards piece the
 * user put there stays). Returns false if that would leave nothing (and changes nothing). */
export function cutSource(doc: Doc, s0: number, s1: number): boolean {
  const main = mainTrack(doc);
  const used = new Set(doc.tracks.flatMap((t) => ("items" in t ? t.items.map((i) => i.id) : [])));
  const freshId = () => {
    let n = used.size + 1;
    while (used.has(`v${n}`)) n++;
    used.add(`v${n}`);
    return `v${n}`;
  };
  const out: VideoItem[] = [];
  for (const it of main.items) {
    if (!speaks(it) || s1 <= it.sourceIn + 1e-6 || s0 >= it.sourceOut - 1e-6) {
      out.push(it);
      continue;
    }
    const keepBefore = s0 - it.sourceIn >= MIN_PIECE;
    const keepAfter = it.sourceOut - s1 >= MIN_PIECE;
    if (keepBefore && keepAfter) {
      const after: VideoItem = JSON.parse(JSON.stringify(it));
      after.id = freshId();
      after.sourceIn = r3(s1);
      it.sourceOut = r3(s0);
      it.transitionOut = null;
      out.push(it, after);
    } else if (keepBefore) {
      it.sourceOut = r3(s0);
      out.push(it);
    } else if (keepAfter) {
      it.sourceIn = r3(s1);
      out.push(it);
    }
  }
  if (!out.length) return false;
  main.items = out;
  relayout(doc);
  return true;
}

/** Put a stretch of the video back: the piece that ends where it starts grows over it (and joins the piece
 * after it when they meet), or the piece that starts where it ends grows back, or a new piece goes in. */
export function restoreSource(doc: Doc, s0: number, s1: number): void {
  const main = mainTrack(doc);
  const items = main.items;
  const own = items.filter(speaks);
  const before = own.find((it) => Math.abs(it.sourceOut - s0) < NEAR * 2);
  const after = own.find((it) => Math.abs(it.sourceIn - s1) < NEAR * 2);
  if (before) {
    if (after && after !== before && items.indexOf(after) === items.indexOf(before) + 1 && after.speed === before.speed
      && JSON.stringify(after.layout) === JSON.stringify(before.layout) && after.volumeDb === before.volumeDb && after.muted === before.muted) {
      before.sourceOut = after.sourceOut;
      before.transitionOut = after.transitionOut;
      main.items = items.filter((i) => i !== after);
    } else before.sourceOut = r3(Math.max(before.sourceOut, s1));
  } else if (after) {
    after.sourceIn = r3(Math.min(after.sourceIn, s0));
  } else {
    // In the middle of nowhere: a new piece after the last piece that comes before it in the video.
    const earlier = own.filter((i) => i.sourceOut <= s0).sort((a, b) => b.sourceOut - a.sourceOut)[0] ?? own[0] ?? items[0];
    const piece: VideoItem = JSON.parse(JSON.stringify(earlier));
    piece.id = newId(doc, "v");
    piece.sourceIn = r3(s0);
    piece.sourceOut = r3(s1);
    piece.transitionOut = null;
    main.items.splice(items.indexOf(earlier) + 1, 0, piece);
  }
  relayout(doc);
}
