import { describe, expect, it } from "vitest";
import { mainTrack, type Doc } from "./doc";
import { addInset, channelAt, clearKeys, frameAt, holdFrame, insetItems, keyAtTime, punchIn, punchInsAt, removeInsets, setChannel, setReverse, toggleKey, trimInset, type Placed } from "./motion-ops";
import { relayout, removeItems, split, trimAtTimeline } from "./ops";
import { doc, item } from "./ops.test";

const parts = (d: Doc) => mainTrack(d).items.map((i) => [i.id, i.start, i.sourceIn, i.sourceOut, i.freeze, i.reverse]);

describe("held frames", () => {
  it("splits the piece at the playhead and holds that frame between the parts", () => {
    const d = doc(item("v1", 10, 20));
    expect(holdFrame(d, 4, 1.5, "h", "r")).toBe("h");
    expect(parts(d)).toEqual([["v1", 0, 10, 14, false, false], ["h", 4, 14, 15.5, true, false], ["r", 5.5, 14, 20, false, false]]);
    expect(d.duration).toBe(11.5);
    const h = mainTrack(d).items[1];
    expect([h.speed, h.effects, h.keyframes]).toEqual([1, [], {}]);
  });
  it("goes before or after a piece at its very start or end, and holds the frame showing there", () => {
    const d = doc(item("v1", 10, 20, { speed: 2 }));
    holdFrame(d, 0.05, 1, "a", "x");
    holdFrame(d, d.duration - 0.05, 1, "b", "y");
    expect(parts(d)).toEqual([["a", 0, 10, 11, true, false], ["v1", 1, 10, 20, false, false], ["b", 6, 19.967, 20.967, true, false]]);
  });
  it("finds the frame of a piece played backwards", () => {
    const it = item("v1", 10, 20, { reverse: true });
    expect(frameAt(it, 2, 30)).toBe(18);
    const d = doc(it);
    holdFrame(d, 2, 1, "h", "r");
    expect(parts(d)).toEqual([["v1", 0, 18, 20, false, true], ["h", 2, 18, 19, true, false], ["r", 3, 10, 18, false, true]]);
  });
  it("splitting or trimming a held frame changes how long it is held, never the frame", () => {
    const d = doc(item("v1", 5, 6), item("h", 30, 34, { freeze: true }));
    split(d, 2, "h2");
    expect(parts(d).slice(1)).toEqual([["h", 1, 30, 31, true, false], ["h2", 2, 30, 33, true, false]]);
    trimAtTimeline(d, "h2", "in", 3, 60);
    expect(parts(d)[2]).toEqual(["h2", 2, 30, 32, true, false]);
  });
});

describe("playing backwards", () => {
  it("only for pieces of at most 30 seconds, and trimming keeps to that", () => {
    const d = doc(item("v1", 0, 40), item("v2", 50, 60));
    setReverse(d, ["v1", "v2"], true);
    expect(mainTrack(d).items.map((i) => i.reverse)).toEqual([false, true]);
    // The start of a backwards piece is the end of its stretch of video.
    trimAtTimeline(d, "v2", "in", 42, 100);
    expect(parts(d)[1]).toEqual(["v2", 40, 50, 58, false, true]);
    trimAtTimeline(d, "v2", "out", 90, 100);
    expect(parts(d)[1]).toEqual(["v2", 40, 28, 58, false, true]);
  });
  it("splits into a first part that shows the end of the stretch", () => {
    const d = doc(item("v1", 10, 20, { reverse: true }));
    split(d, 3, "v2");
    expect(parts(d)).toEqual([["v1", 0, 17, 20, false, true], ["v2", 3, 10, 17, false, true]]);
  });
});

describe("splitting shares out effects and keyframes", () => {
  it("each effect goes with the part it starts in, and both parts get a key at the cut", () => {
    const d = doc(item("v1", 0, 10, {
      effects: [{ id: "punch-in", start: 1, params: { amount: 15, length: 3 }, enabled: true }, { id: "punch-in", start: 6, params: { amount: 15, length: 0.6 }, enabled: true },
        { id: "slow-zoom", start: 0, params: { amount: 12, direction: "in", length: 0 }, enabled: true }],
      keyframes: { scale: [{ t: 0, v: 1, ease: "linear" }, { t: 8, v: 2, ease: "linear" }] },
    }));
    split(d, 2, "v2");
    const [a, b] = mainTrack(d).items;
    expect(a.effects.map((e) => [e.id, e.start, e.params.length])).toEqual([["punch-in", 1, 1], ["slow-zoom", 0, 0]]);
    expect(b.effects.map((e) => [e.id, e.start, e.params.length])).toEqual([["punch-in", 4, 0.6], ["slow-zoom", 0, 0]]);
    expect(a.keyframes.scale).toEqual([{ t: 0, v: 1, ease: "linear" }, { t: 2, v: 1.25, ease: "linear" }]);
    expect(b.keyframes.scale).toEqual([{ t: 0, v: 1.25, ease: "linear" }, { t: 6, v: 2, ease: "linear" }]);
  });
});

describe("punch-ins", () => {
  it("starts at the playhead, moved earlier when the piece would end first", () => {
    const d = doc(item("v1", 0, 3), item("v2", 10, 13));
    expect(punchIn(d, 1, 0.6, 20)).toBe("v1");
    expect(punchIn(d, 2.9, 0.6, 20)).toBe("v1");
    const e = mainTrack(d).items[0].effects;
    expect(e.map((x) => [x.start, x.params.length, x.params.amount])).toEqual([[1, 0.6, 20], [2.4, 0.6, 20]]);
  });
  it("on chosen words, just before each, skipping ones that would overlap", () => {
    const d = doc(item("v1", 0, 10));
    expect(punchInsAt(d, [5, 2, 2.3])).toBe(2);
    expect(mainTrack(d).items[0].effects.map((x) => x.start)).toEqual([1.9, 4.9]);
  });
});

describe("position and keyframes", () => {
  const placed = (): Placed => ({ start: 2, transform: { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {} });
  it("a value without keys changes for the whole item; with keys, the key at the playhead", () => {
    const p = placed();
    setChannel(p, "scale", 1.5, 3, 30);
    expect([p.transform.scale, p.keyframes]).toEqual([1.5, {}]);
    toggleKey(p, "scale", 2, 30);
    toggleKey(p, "scale", 4, 30);
    setChannel(p, "scale", 2, 4, 30);
    expect(p.keyframes.scale).toEqual([{ t: 0, v: 1.5, ease: "linear" }, { t: 2, v: 2, ease: "linear" }]);
    expect(channelAt(p, "scale", 3)).toBe(1.75);
    expect(keyAtTime(p, "scale", 4.01, 30)?.v).toBe(2);
  });
  it("taking away the last key keeps its value; clearing keeps the value at the playhead", () => {
    const p = placed();
    toggleKey(p, "rotation", 3, 30);
    setChannel(p, "rotation", 30, 3, 30);
    toggleKey(p, "rotation", 3, 30);
    expect([p.transform.rotation, p.keyframes.rotation]).toEqual([30, undefined]);
    toggleKey(p, "opacity", 2, 30);
    toggleKey(p, "opacity", 4, 30);
    setChannel(p, "opacity", 0, 4, 30);
    clearKeys(p, "opacity", 3);
    expect([p.transform.opacity, p.keyframes.opacity]).toEqual([0.5, undefined]);
  });
  it("keeps values in range", () => {
    const p = placed();
    setChannel(p, "opacity", 3, 2, 30);
    setChannel(p, "scale", -1, 2, 30);
    expect([p.transform.opacity, p.transform.scale]).toEqual([1, 0.05]);
  });
});

describe("insets", () => {
  it("go on a track above the main one, a new one only when they would overlap", () => {
    const d = doc(item("v1", 0, 20));
    addInset(d, "i1", "src", 2, 30, 4);
    addInset(d, "i2", "src", 8, 30, 4);
    addInset(d, "i3", "cam", 3, 0, 2);
    expect(d.tracks.map((t) => t.id)).toEqual(["t-main", "t-inset1", "t-inset2"]);
    expect(insetItems(d).map(({ item: i, track }) => [i.id, track.id, i.start, i.sourceIn, i.sourceOut, i.muted])).toEqual([
      ["i1", "t-inset1", 2, 30, 34, true], ["i2", "t-inset1", 8, 30, 34, true], ["i3", "t-inset2", 3, 0, 2, false]]);
    trimInset(d, "i1", "in", 1, 60);
    trimInset(d, "i1", "out", 9, 60);
    expect(insetItems(d)[0].item).toMatchObject({ start: 1, sourceIn: 29, sourceOut: 37 });
    // A shorter clip pulls its insets in.
    removeItems(d, []);
    mainTrack(d).items[0].sourceOut = 6;
    relayout(d);
    expect(insetItems(d).map(({ item: i }) => [i.id, i.start, i.sourceIn, i.sourceOut])).toEqual([["i1", 0, 29, 35], ["i2", 2, 30, 34], ["i3", 3, 0, 2]]);
    removeInsets(d, ["i3"]);
    expect(d.tracks.map((t) => t.id)).toEqual(["t-main", "t-inset1"]);
  });
});
