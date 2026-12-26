import { describe, expect, it } from "vitest";
import type { CaptionLayout, WindowWord } from "../api/client";
import { captionsTrack, mainTrack, type CaptionsTrack, type Doc, type VideoItem } from "./doc";
import { breakAt, clipWords, cutSource, fixCaption, isKept, joinAt, restoreSource, retimeWord, spanOf } from "./caption-ops";
import {
  addProgress, addShape, addSticker, addText, allLayers, duplicateLayer, findLayer, layerLabel, layersTrack, moveLayerTo,
  packRows, removeLayers, reorderLayer, TEXT_PRESETS, trimLayer,
} from "./overlay-ops";
import { relayout, trimTo } from "./ops";

function piece(id: string, sourceIn: number, sourceOut: number): VideoItem {
  return {
    id, type: "video", assetId: "src", start: 0, sourceIn, sourceOut, speed: 1, keepPitch: true, volumeDb: 0, muted: false, fadeIn: 0, fadeOut: 0,
    layout: { mode: "auto", crop: { track: "face", x: 0.5, y: 0.5 }, regions: null, split: 0.5 }, reverse: false, freeze: false, transform: { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {}, pip: null, look: null, adjust: {}, effects: [], transitionOut: null,
  } as VideoItem;
}

function doc(...items: VideoItem[]): Doc {
  const captions = {
    id: "t-captions", kind: "captions", name: "Captions", hidden: false, locked: false, source: "src",
    style: { preset: "bold" }, wordEdits: {}, wordTimes: {}, breaks: [], joins: [], emoji: {},
  } as unknown as CaptionsTrack;
  const d: Doc = {
    schemaVersion: 2, canvas: { width: 1080, height: 1920, fps: 30, background: { type: "blur", color: "#000000", color2: "#000000", assetId: null } },
    duration: 0, assets: { src: { kind: "video", source: "project", libraryId: null, name: null } },
    tracks: [{ id: "t-main", kind: "video", main: true, name: "Video", hidden: false, locked: false, muted: false, items }, captions],
    voice: { clean: 0 },
    markers: [],
  } as Doc;
  relayout(d);
  return d;
}

// One caption of three words, numbered 0-2 on the timeline and 10-12 in the transcript.
const layout = {
  width: 1080, height: 1920, alignment: 2, margin_v: 300,
  groups: [{ start: 0, end: 1.5, lines: [{ words: [0, 1, 2] }], word_times: [[0, 0, 0.5], [1, 0.5, 1], [2, 1, 1.5]] }],
  texts: { 0: "hello", 1: "big", 2: "world" }, sources: { 0: 10, 1: 11, 2: 12 },
} as unknown as CaptionLayout;

const words: WindowWord[] = [0, 1, 2, 3, 4, 5].map((k) => ({ text: `w${k}`, start: 10 + k, end: 10.6 + k }) as WindowWord);
const pieces = (d: Doc) => mainTrack(d).items.map((i) => [i.sourceIn, i.sourceOut]);

describe("fixing captions", () => {
  it("gives typed words to the caption's words in order, keeping their moments", () => {
    const d = doc(piece("v1", 0, 10));
    expect(fixCaption(d, layout, 0, "Hello large world")).toBe(1);
    expect(captionsTrack(d)!.wordEdits).toEqual({ 11: "large" });
  });

  it("joins extra typed words to the last word and hides words with nothing typed", () => {
    const d = doc(piece("v1", 0, 10));
    fixCaption(d, layout, 0, "hi there everyone");
    expect(captionsTrack(d)!.wordEdits).toEqual({ 10: "hi", 11: "there", 12: "everyone" });
    const e = doc(piece("v1", 0, 10));
    fixCaption(e, layout, 0, "hello world and more");
    expect(captionsTrack(e)!.wordEdits).toEqual({ 11: "world", 12: "and more" });
    const f = doc(piece("v1", 0, 10));
    fixCaption(f, layout, 0, "hello");
    expect(captionsTrack(f)!.wordEdits).toEqual({ 11: "", 12: "" });
  });

  it("splits and joins at a word, each undoing the other", () => {
    const d = doc(piece("v1", 0, 10));
    breakAt(d, 11);
    breakAt(d, 11);
    expect(captionsTrack(d)!.breaks).toEqual([11]);
    joinAt(d, 11);
    expect(captionsTrack(d)!).toMatchObject({ breaks: [], joins: [11] });
  });

  it("stores a word's new timing as moments in the video", () => {
    const d = doc(piece("v1", 20, 30));
    retimeWord(d, 11, 1.25, 2);
    expect(captionsTrack(d)!.wordTimes).toEqual({ 11: [21.25, 22] });
    retimeWord(d, 12, 3, 3.01); // too short: ignored
    expect(captionsTrack(d)!.wordTimes[12]).toBeUndefined();
  });
});

describe("edit by text", () => {
  it("lists the clip's words and knows which are heard", () => {
    const d = doc(piece("v1", 10.5, 14), piece("v2", 15, 16.5));
    expect(clipWords(d, words).map((w) => w.text)).toEqual(["w1", "w2", "w3", "w4", "w5"]);
    expect(words.map((w) => isKept(d, w))).toEqual([false, true, true, true, false, true]);
  });

  it("cuts a little either side of the words, never into the words beside them", () => {
    expect(spanOf(words, 2, 3)).toEqual([11.95, 13.65]); // a short pause stays on each side
    expect(spanOf(words, 0, 0)).toEqual([9.95, 10.65]);
  });

  it("splits a piece around the words cut, and puts them back as one piece", () => {
    const d = doc(piece("v1", 10, 16));
    expect(cutSource(d, 11.6, 13.65)).toBe(true);
    expect(pieces(d)).toEqual([[10, 11.6], [13.65, 16]]);
    expect(d.duration).toBeCloseTo(3.95, 3);
    restoreSource(d, 11.6, 13.65);
    expect(pieces(d)).toEqual([[10, 16]]);
    expect(d.duration).toBe(6);
  });

  it("drops slivers, refuses to cut everything, and brings back words at either end", () => {
    const d = doc(piece("v1", 10, 16));
    cutSource(d, 10.05, 11);
    expect(pieces(d)).toEqual([[11, 16]]);
    restoreSource(d, 10, 11);
    expect(pieces(d)).toEqual([[10, 16]]);
    expect(cutSource(d, 9, 17)).toBe(false);
    expect(pieces(d)).toEqual([[10, 16]]);
  });

  it("gives a new piece its own id", () => {
    const d = doc(piece("v1", 10, 16));
    cutSource(d, 12, 13);
    const ids = mainTrack(d).items.map((i) => i.id);
    expect(new Set(ids).size).toBe(2);
  });
});

describe("layers", () => {
  it("makes the layers track above the captions the first time", () => {
    const d = doc(piece("v1", 0, 10));
    const id = addText(d, TEXT_PRESETS[0], 2);
    expect(d.tracks.map((t) => t.kind)).toEqual(["video", "overlay", "captions"]);
    expect(layersTrack(d).items.map((i) => i.id)).toEqual([id]);
    expect(findLayer(d, id)!.item).toMatchObject({ type: "text", start: 2, duration: 3, text: "Your title" });
  });

  it("keeps every preset inside a short clip", () => {
    const d = doc(piece("v1", 0, 2));
    for (const p of TEXT_PRESETS) addText(d, p, 1);
    for (const it of allLayers(d)) expect(it.start + it.duration).toBeLessThanOrEqual(2 + 1e-9);
  });

  it("moves, trims, orders, copies and removes", () => {
    const d = doc(piece("v1", 0, 10));
    const a = addSticker(d, "🔥", 0);
    const b = addShape(d, "arrow", 1);
    moveLayerTo(d, a, 9);
    expect(findLayer(d, a)!.item.start).toBe(7); // 3 s long, kept inside the 10 s clip
    trimLayer(d, a, "in", 9.95);
    expect(findLayer(d, a)!.item).toMatchObject({ start: 9.8, duration: 0.2 });
    reorderLayer(d, a, 1);
    expect(allLayers(d).map((i) => i.id)).toEqual([b, a]);
    const c = duplicateLayer(d, b)!;
    expect(allLayers(d).map((i) => i.id)).toEqual([b, c, a]);
    expect(findLayer(d, c)!.item.transform.x).toBeCloseTo(findLayer(d, b)!.item.transform.x + 0.03);
    expect(removeLayers(d, [a, c])).toBe(2);
    expect(allLayers(d).map(layerLabel)).toEqual(["Arrow"]);
  });

  it("packs overlapping layers into rows", () => {
    const d = doc(piece("v1", 0, 10));
    const a = addSticker(d, "🔥", 0);
    const b = addSticker(d, "💡", 1);
    const c = addSticker(d, "✅", 3);
    expect(Object.fromEntries(packRows(allLayers(d)))).toEqual({ [a]: 0, [b]: 1, [c]: 0 });
  });

  it("follow the clip when it gets shorter or longer", () => {
    const d = doc(piece("v1", 0, 10));
    const bar = addProgress(d);
    const late = addSticker(d, "🔥", 8);
    trimTo(d, "v1", "out", 6, 600);
    expect(d.duration).toBe(6);
    expect(findLayer(d, bar)!.item).toMatchObject({ start: 0, duration: 6 });
    expect(findLayer(d, late)!.item).toMatchObject({ start: 4, duration: 2 });
    trimTo(d, "v1", "out", 10, 600);
    expect(findLayer(d, bar)!.item.duration).toBe(10); // a bar over the whole clip keeps covering it
    expect(findLayer(d, late)!.item).toMatchObject({ start: 4, duration: 2 });
  });
});
