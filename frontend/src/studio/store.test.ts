import { describe, expect, it } from "vitest";
import { createEditorStore, redo, undo, UNDO_LIMIT } from "./store";
import { mainTrack, type Doc } from "./doc";
import { relayout, trimTo } from "./ops";

function doc(): Doc {
  const d = {
    schemaVersion: 2, canvas: { width: 1080, height: 1920, fps: 30, background: { type: "blur", color: "#000000", color2: "#000000", assetId: null } },
    duration: 0, assets: { src: { kind: "video", source: "project", libraryId: null, name: null } },
    tracks: [{ id: "t-main", kind: "video", main: true, name: "Video", hidden: false, locked: false, muted: false, items: [
      { id: "v1", type: "video", assetId: "src", start: 0, sourceIn: 10, sourceOut: 20, speed: 1, keepPitch: true, volumeDb: 0, muted: false, fadeIn: 0, fadeOut: 0,
        layout: { mode: "auto", crop: { track: "face", x: 0.5, y: 0.5 }, regions: null, split: 0.5 }, reverse: false, freeze: false, transform: { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {}, pip: null, look: null, adjust: {}, effects: [], transitionOut: null }] }],
    voice: { clean: 0 },
    markers: [],
    jumpZoom: false,
    clean: null,
  } as Doc;
  relayout(d);
  return d;
}

describe("undo and redo", () => {
  it("undoes document changes only, with their names", () => {
    const s = createEditorStore(1, doc(), 3);
    s.getState().edit("Trimmed the start", (d) => trimTo(d, "v1", "in", 12, 600));
    s.getState().select(["v1"]);
    s.getState().setPlayhead(4);
    expect(s.temporal.getState().pastStates.map((p) => p.label)).toEqual(["Opened the clip"]);
    expect(s.getState().save).toBe("pending");
    undo(s);
    expect(mainTrack(s.getState().doc).items[0].sourceIn).toBe(10);
    expect(s.getState().playhead).toBe(4); // not part of the undo
    redo(s);
    expect(mainTrack(s.getState().doc).items[0].sourceIn).toBe(12);
    expect(s.getState().label).toBe("Trimmed the start");
  });

  it("makes a drag one step, and a new drag another", () => {
    const s = createEditorStore(1, doc(), 1);
    for (const t of [11, 12, 13, 14]) s.getState().edit("Trimmed the start", (d) => trimTo(d, "v1", "in", t, 600), "drag-1");
    s.getState().endGroup();
    for (const t of [15, 16]) s.getState().edit("Trimmed the start", (d) => trimTo(d, "v1", "in", t, 600), "drag-2");
    expect(s.temporal.getState().pastStates.length).toBe(2);
    undo(s);
    expect(mainTrack(s.getState().doc).items[0].sourceIn).toBe(14);
    undo(s);
    expect(mainTrack(s.getState().doc).items[0].sourceIn).toBe(10);
  });

  it("keeps the last 200 steps", () => {
    const s = createEditorStore(1, doc(), 1);
    for (let i = 0; i < UNDO_LIMIT + 20; i++) s.getState().edit(`Step ${i}`, (d) => trimTo(d, "v1", "in", 10 + i * 0.01, 600));
    expect(s.temporal.getState().pastStates.length).toBe(UNDO_LIMIT);
  });

  it("starts over after a reload from the server", () => {
    const s = createEditorStore(1, doc(), 1);
    s.getState().edit("Trimmed", (d) => trimTo(d, "v1", "in", 12, 600));
    s.getState().replaceDoc(doc(), 7, "Reloaded the newest version");
    expect(s.temporal.getState().pastStates.length).toBe(0);
    expect([s.getState().version, s.getState().save]).toEqual([7, "saved"]);
  });
});

describe("editing through the store (immer drafts)", () => {
  it("splits, duplicates and reframes", async () => {
    const { split, duplicateItem, setLayout } = await import("./ops");
    const s = createEditorStore(1, doc(), 1);
    s.getState().edit("Split", (d) => void split(d, 4, "v2"));
    s.getState().edit("Duplicate", (d) => void duplicateItem(d, "v2", "v3"));
    s.getState().edit("Frame", (d) => setLayout(d, ["v3"], { mode: "full", crop: { track: "manual", x: 0.2, y: 0.5 }, regions: null, split: 0.5 }));
    const items = mainTrack(s.getState().doc).items;
    expect(items.map((i) => [i.id, i.sourceIn, i.sourceOut, i.start])).toEqual([["v1", 10, 14, 0], ["v2", 14, 20, 4], ["v3", 14, 20, 10]]);
    expect(items[2].layout.crop.x).toBe(0.2);
    expect(items[1].layout.crop.x).toBe(0.5); // the copy doesn't share its layout with the original
    expect(s.getState().doc.duration).toBe(16);
  });
});

describe("changes that change nothing", () => {
  it("make no step and need no save", () => {
    const s = createEditorStore(1, doc(), 1);
    s.getState().edit("Split a piece", () => undefined);
    expect([s.temporal.getState().pastStates.length, s.getState().save, s.getState().label]).toEqual([0, "saved", "Opened the clip"]);
  });
});
