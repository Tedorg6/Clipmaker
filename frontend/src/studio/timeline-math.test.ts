// The small pieces of timeline math the drawing and dragging use, and the framing names the inspector shows.
import { describe, expect, it } from "vitest";
import type { FramingMode } from "../api/client";
import { relayout, dropIndex, rulerStep } from "./ops";
import { framingOf, layoutFor } from "./framing";
import { dbToGain, hexToRgb, lastEnd } from "./preview/engine";
import { mainTrack, type Doc, type VideoItem } from "./doc";

function item(id: string, sourceIn: number, sourceOut: number): VideoItem {
  return {
    id, type: "video", assetId: "src", start: 0, sourceIn, sourceOut, speed: 1, keepPitch: true, volumeDb: 0, muted: false, fadeIn: 0, fadeOut: 0,
    layout: { mode: "auto", crop: { track: "face", x: 0.5, y: 0.5 }, regions: null, split: 0.5 }, reverse: false, freeze: false, transform: { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {}, pip: null, look: null, adjust: {}, effects: [], transitionOut: null,
  };
}

function laidDoc(...items: VideoItem[]): Doc {
  const d: Doc = {
    schemaVersion: 2, canvas: { width: 1080, height: 1920, fps: 30, background: { type: "blur", color: "#000000", color2: "#000000", assetId: null } },
    duration: 0, assets: { src: { kind: "video", source: "project", libraryId: null, name: null } },
    tracks: [{ id: "t-main", kind: "video", main: true, name: "Video", hidden: false, locked: false, muted: false, items }],
    voice: { clean: 0 },
    markers: [],
    jumpZoom: false,
    clean: null,
  };
  relayout(d);
  return d;
}
const laid = (...items: VideoItem[]) => mainTrack(laidDoc(...items)).items;

describe("the ruler", () => {
  it("labels about every 80 pixels, at a round number of seconds", () => {
    expect([rulerStep(400), rulerStep(40), rulerStep(10), rulerStep(2), rulerStep(0.1)]).toEqual([0.25, 2, 10, 60, 600]);
    for (const zoom of [2, 3, 7, 13, 40, 90, 250, 400]) expect(rulerStep(zoom) * zoom).toBeGreaterThanOrEqual(80);
  });
});

describe("dropping a dragged piece", () => {
  // a: 0–4, b: 4–8, c: 8–15
  const items = laid(item("a", 0, 4), item("b", 10, 14), item("c", 20, 27));
  it("lands after every piece whose middle it passed", () => {
    expect(dropIndex(items, "a", 1)).toBe(0);
    expect(dropIndex(items, "a", 6.5)).toBe(1); // past the middle of b (6)
    expect(dropIndex(items, "a", 12)).toBe(2); // past the middle of c (11.5)
    expect(dropIndex(items, "c", 1)).toBe(0);
    expect(dropIndex(items, "c", 2.5)).toBe(1);
    expect(dropIndex(items, "b", 30)).toBe(2);
  });
});

describe("framing names", () => {
  it("go to a layout and back unchanged (as backend/timeline/migrate.py does)", () => {
    const modes: FramingMode[] = ["auto", "face", "center", "manual", "fit", "split"];
    for (const m of modes) expect(framingOf(layoutFor(m, 0.3, 0.7))).toBe(m);
    expect(layoutFor("manual", 0.3, 0.7).crop).toEqual({ track: "manual", x: 0.3, y: 0.7 });
  });
});

describe("the preview's sound and length", () => {
  it("turns decibels into a gain", () => {
    expect(dbToGain(0)).toBe(1);
    expect(dbToGain(-6)).toBeCloseTo(0.501, 3);
    expect(dbToGain(6)).toBeCloseTo(1.995, 3);
  });
  it("knows where the last piece ends", () => {
    expect(lastEnd(laidDoc(item("a", 0, 4), item("b", 10, 12.5)))).toBe(6.5);
    expect(lastEnd(laidDoc())).toBe(0);
  });
  it("reads a background colour", () => {
    expect(hexToRgb("#FF8000")).toEqual([1, 128 / 255, 0]);
  });
});
