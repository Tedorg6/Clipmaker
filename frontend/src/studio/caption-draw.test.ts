import { describe, expect, it } from "vitest";
import type { CaptionLayout } from "../api/client";
import { joinerFor, karaokeTimes } from "./caption-draw";

// The export writes karaoke as \k (pause) and \kf (fill) lengths in whole centiseconds, counted from the
// caption's start rounded to a centisecond (backend/pipeline/captions.py, _karaoke_text). The preview has to
// fill each word over exactly the same stretch, or the colour runs ahead of the export or behind it.
function layout(start: number, words: [number, number, number][]): CaptionLayout {
  return { groups: [{ start, end: 3, font_size: 100, lines: [{ words: words.map(([i]) => i) }], word_times: words }] } as unknown as CaptionLayout;
}

describe("karaoke timing", () => {
  it("adds up the export's whole centiseconds", () => {
    const got = karaokeTimes(layout(1.004, [[0, 1.0, 1.3], [1, 1.5, 1.9], [2, 1.85, 2.2]]), 0);
    // Word 0 starts before the caption does: no pause, and it fills from the rounded start (1.00).
    expect(got.get(0)).toEqual([1.0, 1.3]);
    // A pause of 0.196 s is written as 20 centiseconds.
    expect(got.get(1)).toEqual([1.5, 1.9]);
    // Word 2 starts while word 1 is still filling: it waits for it, and keeps its own end.
    const [a, b] = got.get(2)!;
    expect(a).toBeCloseTo(1.9, 9);
    expect(b).toBeCloseTo(2.2, 9);
  });

  it("gives a word with no time of its own one centisecond, where the last one ended", () => {
    const lay = layout(0, [[0, 0, 0.5]]);
    lay.groups[0].lines[0].words.push(1);
    const [a, b] = karaokeTimes(lay, 0).get(1)!;
    expect(a).toBeCloseTo(0.5, 9);
    expect(b).toBeCloseTo(0.51, 9);
  });
});

describe("word spacing", () => {
  it("joins words without spaces only in scripts written that way", () => {
    expect(joinerFor("Noto Sans JP")).toBe("");
    expect(joinerFor("Noto Sans Thai")).toBe("");
    expect(joinerFor("Montserrat Black")).toBe(" ");
  });
});
