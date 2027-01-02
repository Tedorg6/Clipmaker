// Teaser opening (brief section 6.2): a clause from the clip's payoff shown first, then the clip from the start.
// The teaser is the first piece of the main track, its id starting with "teaser".
import type { Doc, VideoItem } from "./doc";
import { mainTrack, speaks } from "./doc";
import { newId, relayout } from "./ops";

const PAD_BEFORE = 0.06;
const PAD_AFTER = 0.14;
/** Text and stickers timed to a moment (starting later than this) move with the video when a teaser goes in or out. */
const TIMED_FROM = 0.5;

export function teaserPiece(doc: Doc): VideoItem | null {
  const items = mainTrack(doc).items;
  return items.length > 1 && items[0].id.startsWith("teaser") ? items[0] : null;
}

function shiftTimed(doc: Doc, from: number, by: number): void {
  for (const t of doc.tracks) {
    if (t.kind !== "overlay" && t.kind !== "video") continue;
    if (t === mainTrack(doc)) continue;
    for (const it of t.items) if (it.start >= from) it.start = Math.max(0, Math.round((it.start + by) * 1000) / 1000);
  }
}

/** Put source seconds s0..s1 first, with a short white flash into the clip. False if no piece plays them. */
export function addTeaser(doc: Doc, s0: number, s1: number): boolean {
  const items = mainTrack(doc).items;
  const host = items.find((it) => it.assetId === "src" && speaks(it) && it.sourceIn <= s0 + 0.01 && it.sourceOut >= s1 - 0.01);
  if (!host || teaserPiece(doc)) return false;
  const piece: VideoItem = JSON.parse(JSON.stringify(host));
  piece.id = newId(doc, "teaser");
  piece.sourceIn = Math.round(Math.max(host.sourceIn, s0 - PAD_BEFORE) * 1000) / 1000;
  piece.sourceOut = Math.round(Math.min(host.sourceOut, s1 + PAD_AFTER) * 1000) / 1000;
  piece.speed = 1;
  piece.effects = [];
  piece.keyframes = {};
  piece.fadeIn = 0;
  piece.fadeOut = 0;
  piece.transitionOut = { id: "dip-white", duration: 0.3 };
  items.unshift(piece);
  relayout(doc);
  shiftTimed(doc, TIMED_FROM, teaserLength(doc));
  return true;
}

/** How much the teaser adds at the start (its length, less the flash that overlaps the clip). */
export function teaserLength(doc: Doc): number {
  const items = mainTrack(doc).items;
  return teaserPiece(doc) && items.length > 1 ? items[1].start : 0;
}

export function removeTeaser(doc: Doc): boolean {
  const piece = teaserPiece(doc);
  if (!piece) return false;
  const by = teaserLength(doc);
  mainTrack(doc).items.shift();
  relayout(doc);
  shiftTimed(doc, by + TIMED_FROM, -by);
  return true;
}
