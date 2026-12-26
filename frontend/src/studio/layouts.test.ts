import { describe, expect, it } from "vitest";
import data from "../../../tests/golden/layout_cases.json";
import { cover, defaultRegions, gradientRows, pipPad, pipSize, regionPx, slots, type Region } from "./layouts";

describe("layout geometry matches the export's (tests/golden/layout_cases.json)", () => {
  it("cuts the frame into the same slots", () => {
    for (const c of data.slots) expect(slots(c.mode, c.split, c.w, c.h)).toEqual(c.slots);
  });

  it("finds the same pixels for regions and covers", () => {
    const sizes: [number, number][] = [[1080, 960], [1080, 672], [540, 1080], [1080, 1248], [360, 320]];
    for (const c of data.regions) {
      const [sw, sh] = c.src;
      expect(regionPx(c.region, sw, sh)).toEqual(c.px);
      expect(sizes.map(([a, b]) => cover(c.region, sw, sh, a, b))).toEqual(c.covers);
    }
  });

  it("paints gradient backgrounds with the same rows", () => {
    for (const c of data.gradients) expect(Array.from(gradientRows(c.color, c.color2, c.h))).toEqual(c.rows);
  });

  it("sizes insets the same way", () => {
    for (const c of data.pips) {
      const got = pipSize(c.pip as { region: Region | null; width: number; shadow: boolean }, c.src[0], c.src[1], c.canvasW);
      expect([got.w, got.h, got.part]).toEqual([c.w, c.h, c.part]);
      expect(pipPad(c.pip, c.canvasW)).toBe(c.pad);
    }
  });
});

describe("starting boxes", () => {
  const shape = (r: Region, sw: number, sh: number) => (r.w * sw) / (r.h * sh);

  it("are in their slot's shape and inside the picture", () => {
    for (const [mode, facecam] of [["split", true], ["split", false], ["side", false], ["side", true]] as const) {
      const regs = defaultRegions(mode, 1920, 1080, 1080, 1920, 0.4, facecam);
      const sl = slots(mode, 0.4, 1080, 1920);
      regs.forEach((r, i) => {
        expect(r.x).toBeGreaterThanOrEqual(0);
        expect(r.x + r.w).toBeLessThanOrEqual(1 + 1e-9);
        expect(r.y + r.h).toBeLessThanOrEqual(1 + 1e-9);
        expect(shape(r, 1920, 1080)).toBeCloseTo(sl[i][2] / sl[i][3], 2);
      });
    }
  });

  it("put the facecam in the top left corner", () => {
    const [cam, game] = defaultRegions("split", 1920, 1080, 1080, 1920, 0.35, true);
    expect(cam.x).toBeLessThan(0.1);
    expect(cam.y).toBeLessThan(0.1);
    expect(game.w).toBeGreaterThan(cam.w);
  });
});
