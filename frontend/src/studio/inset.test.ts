import { describe, expect, it } from "vitest";
import cases from "../../../tests/golden/inset_cases.json";
import { erf, insetPictures } from "./inset";

type Sample = [number, number, number | number[]];

function check(samples: Sample[], data: Uint8ClampedArray, w: number, grey: boolean) {
  let worst = 0;
  for (const [x, y, want] of samples) {
    const i = (y * w + x) * 4;
    const got = grey ? [data[i + 3]] : [data[i], data[i + 1], data[i + 2], data[i + 3]];
    const exp = Array.isArray(want) ? want : [want];
    got.forEach((g, k) => (worst = Math.max(worst, Math.abs(g - exp[k]))));
  }
  return worst;
}

describe("inset pictures match the export's (tests/golden/inset_cases.json)", () => {
  it("makes the same mask, border and shadow, to within one level", () => {
    for (const c of cases) {
      const p = insetPictures(c.bw, c.bh, c.radius, c.border, c.color, c.shadow, c.canvas, c.pad);
      expect(p.pad).toBe(c.pad);
      expect(check(c.mask as Sample[], p.mask, c.bw, true)).toBeLessThanOrEqual(1);
      expect(p.over === null).toBe(c.over === null);
      if (p.over) expect(check(c.over as Sample[], p.over, c.bw, false)).toBeLessThanOrEqual(1);
      expect(p.under === null).toBe(c.under === null);
      if (p.under) expect(check(c.under as Sample[], p.under, c.bw + 2 * c.pad, false)).toBeLessThanOrEqual(1);
    }
  });

  it("has an error function close to the real one", () => {
    expect(erf(0)).toBe(0);
    expect(erf(0.5)).toBeCloseTo(0.5204998778, 6);
    expect(erf(-1.2)).toBeCloseTo(-0.9103139782, 6);
  });
});
