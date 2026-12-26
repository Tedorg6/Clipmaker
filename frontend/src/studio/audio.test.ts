import { describe, expect, it } from "vitest";
import cases from "../../../tests/golden/audio_cases.json";
import { ATTACK, cleanPreview, duckGain, duckWeight, fadeGain, MERGE_GAP, merge, RELEASE, type Segment } from "./audio";

describe("the preview's ducking matches the export's", () => {
  it("uses the same timings", () => {
    expect([ATTACK, RELEASE, MERGE_GAP]).toEqual([cases.attack, cases.release, cases.mergeGap]);
  });

  for (const [n, c] of cases.envelopes.entries()) {
    it(`envelope ${n + 1}`, () => {
      const segs = c.segments as Segment[];
      c.times.forEach((t, i) => {
        expect(duckWeight(t, segs)).toBeCloseTo(c.weights[i], 6);
        expect(duckGain(t, segs, c.amountDb)).toBeCloseTo(c.gains[i], 6);
      });
    });
  }

  it("joins speech across short pauses", () => {
    for (const m of cases.merges) expect(merge(m.spans as Segment[])).toEqual(m.merged);
  });

  it("cleans the voice live the same way", () => {
    for (const [c, want] of Object.entries(cases.clean)) expect(cleanPreview(Number(c))).toEqual(want);
  });

  it("fades in and out over a piece", () => {
    expect(fadeGain(0, 4, 1, 0)).toBe(0);
    expect(fadeGain(0.5, 4, 1, 0)).toBe(0.5);
    expect(fadeGain(3.5, 4, 0, 2)).toBe(0.25);
    expect(fadeGain(2, 4, 0, 0)).toBe(1);
    expect(fadeGain(1, 2, 5, 0)).toBe(0.5); // a fade longer than the piece is cut to it
  });
});
