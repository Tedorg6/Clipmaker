import { describe, expect, it } from "vitest";
import type { Doc } from "./doc";
import { aboutTime, fileSize, partsIn, presetOf, PRESETS } from "./export-helpers";

function doc(width: number, height: number, extra: unknown[] = [], assets: Record<string, unknown> = {}): Doc {
  return { schemaVersion: 2, canvas: { width, height, fps: 30 }, duration: 6, assets: { src: { kind: "video", source: "project" }, ...assets },
    tracks: [{ id: "t-main", kind: "video", main: true, items: [{ id: "v1", type: "video", assetId: "src", start: 0, sourceIn: 0, sourceOut: 6 }] },
      ...extra], markers: [] } as unknown as Doc;
}

describe("export choices", () => {
  it("knows which preset a canvas already is", () => {
    expect(presetOf(doc(1080, 1920))).toBe("vertical");
    expect(presetOf(doc(1080, 1080))).toBe("square");
    expect(presetOf(doc(1080, 1350))).toBe("portrait");
    expect(presetOf(doc(1920, 1080))).toBe("landscape");
    expect(presetOf(doc(1000, 700))).toBe("own"); // its own size: offered as a card of its own
    expect(PRESETS.map((p) => p.label)).toEqual(["TikTok, Reels and Shorts", "Square", "Portrait", "Landscape"]);
  });

  it("says times and sizes the way people say them", () => {
    expect(aboutTime(0.4)).toBe("a moment");
    expect(aboutTime(46.2)).toBe("about 46 s");
    expect(aboutTime(150)).toBe("about 3 min");
    expect(fileSize(2_400)).toBe("2 KB");
    expect(fileSize(400)).toBe("1 KB");
    expect(fileSize(2_400_000)).toBe("2.4 MB");
    expect(fileSize(17_200_000)).toBe("17 MB");
    expect(fileSize(1_300_000_000)).toBe("1.3 GB");
  });
});

describe("template parts", () => {
  it("offers only what the clip has", () => {
    expect(partsIn(doc(1080, 1920))).toEqual(["look", "layout"]);
    const full = doc(1080, 1920, [
      { id: "t-capt", kind: "captions", style: { preset: "bold" }, wordEdits: {} },
      { id: "t-layers", kind: "overlay", items: [
        { id: "x1", type: "text", start: 0, duration: 2, text: "hi" },
        { id: "i1", type: "image", assetId: "logo", start: 0, duration: 6 },
      ] },
      { id: "t-music", kind: "audio", role: "music", items: [{ id: "m1", type: "audio", assetId: "song", start: 0, sourceIn: 0, sourceOut: 6 }] },
    ], { logo: { kind: "image", source: "library", libraryId: 3 } });
    expect(partsIn(full)).toEqual(["captions", "text", "look", "layout", "logo", "music"]);
    // A cover title and a built-in picture aren't a text style or a logo.
    const other = doc(1080, 1920, [{ id: "t", kind: "overlay", items: [
      { id: "cover-title", type: "text", start: 0, duration: 1, text: "T" },
      { id: "i1", type: "image", assetId: "pic", start: 0, duration: 6 },
    ] }], { pic: { kind: "image", source: "builtin", name: "x" } });
    expect(partsIn(other)).toEqual(["look", "layout"]);
  });
});
