import { describe, expect, it } from "vitest";
import data from "../../../tests/golden/grade_cases.json";
import { colour, grainNoise, grainSize, lut, sharpenWeight, type RGB } from "./grade";

describe("the preview's looks match the export's (tests/test_grade.py writes the cases)", () => {
  for (const c of data.cases) {
    const name = c.look ? `${c.look} at ${c.strength}` : JSON.stringify(c.adjust);
    it(`${name}${c.look && Object.keys(c.adjust).length ? " with adjustments" : ""}`, () => {
      data.colours.forEach((x, i) => {
        const got = colour(x as RGB, c.look, c.strength, c.adjust as Record<string, number>);
        for (let k = 0; k < 3; k++) expect(got[k]).toBeCloseTo(c.out[i][k], 7);
      });
    });
  }

  it("grain is the same noise", () => {
    for (const [key, want] of Object.entries(data.noise)) {
      const [size, frame] = key.split("@");
      const [w, h] = size.split("x").map(Number);
      const got = grainNoise(w, h, Number(frame));
      want.forEach((v, i) => expect(got[i]).toBeCloseTo(v, 6));
    }
  });

  it("detail settings round the same way", () => {
    for (const [s, n] of Object.entries(data.sharpen)) expect(sharpenWeight(Number(s))).toBe(n);
    for (const [s, size] of Object.entries(data.grainSize)) {
      const [w, h] = s.split("x").map(Number);
      expect(grainSize(w, h)).toEqual(size);
    }
  });

  it("the table holds the colours, red changing fastest", () => {
    const t = lut("warm", 1, {}, 3);
    expect(t.length).toBe(27 * 4);
    const at = (r: number, g: number, b: number) => Array.from(t.slice(((b * 3 + g) * 3 + r) * 4, ((b * 3 + g) * 3 + r) * 4 + 3));
    const want = colour([1, 0.5, 0], "warm", 1, {});
    at(2, 1, 0).forEach((v, k) => expect(v).toBeCloseTo(want[k], 6));
    expect(lut("warm", 1, {}, 3)).toBe(t); // kept
  });
});
