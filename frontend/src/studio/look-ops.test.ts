import { describe, expect, it } from "vitest";
import { mainTrack, type Doc } from "./doc";
import { addEffect, lookToAll, moveEffect, removeEffect, resetAdjust, setAdjust, setLook, setStrength, targetPieces, transitionToAll, updateEffect } from "./look-ops";

function doc(lengths: number[]): Doc {
  let at = 0;
  const items = lengths.map((len, k) => {
    const it = { id: `v${k + 1}`, type: "video", assetId: "src", start: at, sourceIn: 10 + at, sourceOut: 10 + at + len, speed: 1,
      layout: { mode: "auto", crop: { track: "face" } }, look: null, adjust: {}, effects: [], transitionOut: null };
    at += len;
    return it;
  });
  return { schemaVersion: 2, canvas: { width: 1080, height: 1920, fps: 30 }, duration: at, assets: {},
    tracks: [{ id: "t-main", kind: "video", main: true, items }], markers: [] } as unknown as Doc;
}

describe("looks, adjustments and effects on pieces", () => {
  it("goes on the selected pieces, or the one under the playhead", () => {
    const d = doc([2, 3, 4]);
    expect(targetPieces(d, ["v3", "v1"], 0).map((p) => p.id)).toEqual(["v1", "v3"]);
    expect(targetPieces(d, [], 2.5).map((p) => p.id)).toEqual(["v2"]);
    expect(targetPieces(d, ["captions"], 99).map((p) => p.id)).toEqual(["v3"]);
  });

  it("sets and clears a look, keeping its strength", () => {
    const d = doc([2, 3]);
    setLook(d, ["v1"], "warm");
    setStrength(d, ["v1"], 0.4);
    setLook(d, ["v1"], "film");
    expect(mainTrack(d).items[0].look).toEqual({ id: "film", strength: 0.4 });
    setStrength(d, ["v1"], 3);
    expect(mainTrack(d).items[0].look?.strength).toBe(1);
    setLook(d, ["v1"], null);
    expect(mainTrack(d).items[0].look).toBeNull();
  });

  it("keeps only adjustments that do something, and copies a look to every piece", () => {
    const d = doc([2, 3, 4]);
    setAdjust(d, ["v2"], "contrast", 0.3);
    setAdjust(d, ["v2"], "grain", 0.2);
    setAdjust(d, ["v2"], "grain", 0);
    expect(mainTrack(d).items[1].adjust).toEqual({ contrast: 0.3 });
    setLook(d, ["v2"], "mono");
    lookToAll(d, "v2");
    for (const it of mainTrack(d).items) expect([it.look?.id, it.adjust]).toEqual(["mono", { contrast: 0.3 }]);
    mainTrack(d).items[0].adjust!.contrast = 0.9;
    expect(mainTrack(d).items[1].adjust?.contrast).toBe(0.3); // copies, not shared
    resetAdjust(d, ["v1"]);
    expect(mainTrack(d).items[0].adjust).toEqual({});
  });

  it("adds effects at the playhead and edits, reorders and removes them", () => {
    const d = doc([2, 3]);
    addEffect(d, ["v2"], "shake", 3.04);
    addEffect(d, ["v2"], "blur-out", 3.04);
    addEffect(d, ["v2"], "flash", 0.5); // the playhead is in another piece: from the piece's start
    const fx = () => mainTrack(d).items[1].effects!;
    expect(fx().map((e) => [e.id, e.start])).toEqual([["shake", 1], ["blur-out", 2.4], ["flash", 0]]);
    expect(fx()[0].params).toEqual({ amount: 16, length: 1 });
    updateEffect(d, "v2", 0, { params: { amount: 30 }, enabled: false, start: -1 });
    expect(fx()[0]).toMatchObject({ start: 0, enabled: false, params: { amount: 30, length: 1 } });
    moveEffect(d, "v2", 0, 1);
    moveEffect(d, "v2", 0, -1); // already first: nothing
    expect(fx().map((e) => e.id)).toEqual(["blur-out", "shake", "flash"]);
    removeEffect(d, "v2", 1);
    expect(fx().map((e) => e.id)).toEqual(["blur-out", "flash"]);
  });

  it("puts a transition at every cut, as long as both neighbours allow", () => {
    const d = doc([2, 0.5, 3, 3]);
    transitionToAll(d, { id: "crossfade", duration: 1.2 });
    expect(mainTrack(d).items.map((i) => i.transitionOut?.duration ?? null)).toEqual([0.2, 0.2, 1.2, null]);
    transitionToAll(d, null);
    expect(mainTrack(d).items.every((i) => !i.transitionOut)).toBe(true);
  });
});
