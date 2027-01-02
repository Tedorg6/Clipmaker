import { describe, expect, it } from "vitest";
import { mainTrack, type Doc } from "./doc";
import { doc, item } from "./ops.test";
import { addTeaser, removeTeaser, teaserLength, teaserPiece } from "./teaser";

function withText(d: Doc, start: number): Doc {
  d.tracks.push({
    id: "t-text", kind: "overlay", name: "Text", hidden: false, locked: false, muted: false,
    items: [{ id: "hook", type: "text", start: 0, duration: 3 } as never, { id: "late", type: "text", start: start, duration: 2 } as never],
  } as never);
  return d;
}

describe("a teaser opening", () => {
  it("plays a stretch of the payoff first, with a flash into the clip from the start", () => {
    const d = withText(doc(item("v1", 100, 130)), 10);
    expect(addTeaser(d, 120, 122.5)).toBe(true);
    const [t, v] = mainTrack(d).items;
    expect(t.id.startsWith("teaser")).toBe(true);
    expect([t.sourceIn, t.sourceOut]).toEqual([119.94, 122.64]);
    expect(t.transitionOut).toEqual({ id: "dip-white", duration: 0.3 });
    expect(v.id).toBe("v1");
    expect(teaserLength(d)).toBeCloseTo(2.4, 5); // 2.7 s, less the 0.3 s flash
    expect(d.duration).toBeCloseTo(32.4, 5);
    // A title at the start stays at the start; text timed to a later moment moves with the video.
    const text = d.tracks.find((x) => x.id === "t-text") as unknown as { items: { id: string; start: number }[] };
    expect(text.items.map((i) => i.start)).toEqual([0, 12.4]);
    expect(addTeaser(d, 120, 122)).toBe(false); // only one
  });

  it("is only added where the clip plays that moment, and comes out cleanly", () => {
    const d = withText(doc(item("v1", 100, 130)), 10);
    expect(addTeaser(d, 140, 142)).toBe(false);
    expect(teaserPiece(d)).toBeNull();
    addTeaser(d, 120, 122.5);
    expect(removeTeaser(d)).toBe(true);
    expect(mainTrack(d).items.map((i) => i.id)).toEqual(["v1"]);
    expect(d.duration).toBe(30);
    const text = d.tracks.find((x) => x.id === "t-text") as unknown as { items: { start: number }[] };
    expect(text.items.map((i) => i.start)).toEqual([0, 10]);
    expect(removeTeaser(d)).toBe(false);
  });
});
