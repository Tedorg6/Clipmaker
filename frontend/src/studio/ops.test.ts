import { describe, expect, it } from "vitest";
import { itemEnd, mainTrack, type Doc, type VideoItem } from "./doc";
import { activeAt, duplicateItem, moveItem, newId, relayout, removeItems, setShape, setSpeed, setTransition, snap, snapPoints, split, trimAtTimeline, trimTo } from "./ops";

export function item(id: string, sourceIn: number, sourceOut: number, extra: Partial<VideoItem> = {}): VideoItem {
  return {
    id, type: "video", assetId: "src", start: 0, sourceIn, sourceOut, speed: 1, keepPitch: true, volumeDb: 0, muted: false, fadeIn: 0, fadeOut: 0,
    layout: { mode: "auto", crop: { track: "face", x: 0.5, y: 0.5 }, regions: null, split: 0.5 }, reverse: false, freeze: false, transform: { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {}, pip: null, look: null, adjust: {}, effects: [], transitionOut: null, ...extra,
  };
}

export function doc(...items: VideoItem[]): Doc {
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

const items = (d: Doc) => mainTrack(d).items.map((i) => [i.id, i.start, i.sourceIn, i.sourceOut]);

describe("the magnetic main track", () => {
  it("puts clips end to end, overlapping by a transition, and sets the length", () => {
    const d = doc(item("v1", 10, 20, { transitionOut: { id: "crossfade", duration: 0.5 } }), item("v2", 40, 46, { speed: 2 }));
    expect(items(d)).toEqual([["v1", 0, 10, 20], ["v2", 9.5, 40, 46]]);
    expect(d.duration).toBe(12.5);
  });

  it("shortens a transition that no longer fits, and drops one after the last clip or between tiny clips", () => {
    const d = doc(item("v1", 0, 10, { transitionOut: { id: "crossfade", duration: 2 } }), item("v2", 0, 3));
    expect(mainTrack(d).items[0].transitionOut?.duration).toBe(1.5);
    const e = doc(item("v1", 0, 10), item("v2", 0, 3, { transitionOut: { id: "crossfade", duration: 1 } }));
    expect(mainTrack(e).items[1].transitionOut).toBeNull();
    const f = doc(item("v1", 0, 0.15, { transitionOut: { id: "crossfade", duration: 0.5 } }), item("v2", 0, 3));
    expect(mainTrack(f).items[0].transitionOut).toBeNull();
  });
});

describe("editing", () => {
  it("splits at the playhead, on a frame, keeping the transition on the second piece", () => {
    const d = doc(item("v1", 10, 20, { transitionOut: { id: "zoom-in", duration: 0.5 } }), item("v2", 30, 35));
    expect(split(d, 4.01, "v3")).toBe("v3");
    expect(items(d)).toEqual([["v1", 0, 10, 14], ["v3", 4, 14, 20], ["v2", 9.5, 30, 35]]);
    expect(mainTrack(d).items[0].transitionOut).toBeNull();
    expect(mainTrack(d).items[1].transitionOut?.id).toBe("zoom-in");
    expect(split(d, 0.05, "v4")).toBeNull(); // too near an edge
  });

  it("splits a sped-up clip at the right place in the source", () => {
    const d = doc(item("v1", 10, 20, { speed: 2 }));
    split(d, 2, "v2");
    expect(items(d)).toEqual([["v1", 0, 10, 14], ["v2", 2, 14, 20]]);
  });

  it("trims either edge, never shorter than the minimum or past the video", () => {
    const d = doc(item("v1", 10, 20), item("v2", 30, 35));
    trimAtTimeline(d, "v1", "in", 2, 600);
    expect(items(d)).toEqual([["v1", 0, 12, 20], ["v2", 8, 30, 35]]);
    trimAtTimeline(d, "v2", "out", 20, 600);
    expect(mainTrack(d).items[1].sourceOut).toBe(42);
    trimTo(d, "v1", "out", 5, 600);
    expect(mainTrack(d).items[0].sourceOut).toBe(12.2);
    trimTo(d, "v2", "out", 999, 600);
    expect(mainTrack(d).items[1].sourceOut).toBe(600);
    trimTo(d, "v1", "in", -5, 600);
    expect(mainTrack(d).items[0].sourceIn).toBe(0);
  });

  it("removes, moves and duplicates clips with the gaps closed", () => {
    const d = doc(item("v1", 0, 5), item("v2", 10, 12), item("v3", 20, 23));
    moveItem(d, "v3", 0);
    expect(items(d)).toEqual([["v3", 0, 20, 23], ["v1", 3, 0, 5], ["v2", 8, 10, 12]]);
    expect(removeItems(d, ["v1"])).toBe(1);
    expect(items(d)).toEqual([["v3", 0, 20, 23], ["v2", 3, 10, 12]]);
    expect(removeItems(d, ["v3", "v2"])).toBe(0); // the last clip stays
    const copy = duplicateItem(d, "v2", newId(d, "v"))!;
    expect(copy).not.toMatch(/^v[23]$/);
    expect(items(d)).toEqual([["v3", 0, 20, 23], ["v2", 3, 10, 12], [copy, 5, 10, 12]]);
    expect(d.duration).toBe(7);
  });

  it("sets transitions and speeds within the rules", () => {
    const d = doc(item("v1", 0, 4), item("v2", 10, 14));
    setTransition(d, "v1", { id: "crossfade", duration: 5 });
    expect(mainTrack(d).items[0].transitionOut?.duration).toBe(2);
    setTransition(d, "v2", { id: "crossfade", duration: 0.5 });
    expect(mainTrack(d).items[1].transitionOut).toBeNull();
    setSpeed(d, ["v2"], 9);
    expect(mainTrack(d).items[1].speed).toBe(4);
    expect(d.duration).toBe(4.5); // 4 s + 1 s, and the 2 s transition is cut to half of the 1 s clip
    setShape(d, "1:1");
    expect([d.canvas.width, d.canvas.height]).toEqual([1080, 1080]);
  });
});

describe("what plays when", () => {
  it("finds one clip, or two with the transition's progress", () => {
    const d = doc(item("v1", 10, 20, { transitionOut: { id: "crossfade", duration: 1 } }), item("v2", 40, 44));
    expect(activeAt(d, 3)).toMatchObject({ a: { id: "v1" }, mix: 0 });
    const mid = activeAt(d, 9.5)!;
    expect([mid.a.id, mid.b?.id, mid.mix]).toEqual(["v1", "v2", 0.5]);
    expect(activeAt(d, 10.2)?.a.id).toBe("v2");
    expect(activeAt(d, 99)?.a.id).toBe("v2");
    expect(itemEnd(mainTrack(d).items[1])).toBe(13);
  });

  it("snaps to the nearest point within reach", () => {
    const d = doc(item("v1", 0, 5), item("v2", 10, 12));
    const points = snapPoints(d, 3.3);
    expect(snap(3.25, points, 0.1)).toEqual({ t: 3.3, to: 3.3 });
    expect(snap(4.95, points, 0.1)).toEqual({ t: 5, to: 5 });
    expect(snap(4, points, 0.1)).toEqual({ t: 4, to: null });
  });
});
