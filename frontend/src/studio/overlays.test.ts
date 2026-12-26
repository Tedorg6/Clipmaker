// The preview's overlay formulas must give the export's answers: these cases are written by tests/test_overlays.py
// from backend/timeline/overlays.py, and every number here is compared with them.
import { describe, expect, it } from "vitest";
import cases from "../../../tests/golden/overlay_cases.json";
import * as ov from "./overlays";

const close = (a: unknown, b: unknown, path = ""): void => {
  if (typeof b === "number") {
    expect(typeof a, path).toBe("number");
    expect(Math.abs((a as number) - b), `${path}: ${a} vs ${b}`).toBeLessThan(1e-6);
  } else if (Array.isArray(b)) {
    expect(Array.isArray(a), path).toBe(true);
    expect((a as unknown[]).length, `${path} length`).toBe(b.length);
    b.forEach((v, i) => close((a as unknown[])[i], v, `${path}[${i}]`));
  } else if (b && typeof b === "object") {
    for (const [k, v] of Object.entries(b)) close((a as Record<string, unknown>)[k], v, `${path}.${k}`);
  } else expect(a, path).toBe(b);
};

type WrapCase = (typeof cases.wrap)[number];

describe("text layout", () => {
  it.each(cases.wrap.map((c) => [c.text.slice(0, 30), c] as [string, WrapCase]))("wraps %s the same way", (_, c) => {
    const lay = ov.layoutText(c.text, c.style as ov.TextStyleLike, 1080, c.metrics as unknown as ov.FontMetrics);
    expect(lay.lines).toEqual(c.lines);
    close(lay.widths, c.widths, "widths");
    close(lay.blockW, c.blockW, "blockW");
    close(lay.blockH, c.blockH, "blockH");
    close(lay.lines.map((_, i) => ov.lineAnchor(lay, i)), c.anchors, "anchors");
    close(ov.boxPath(lay, { padding: 24, radius: 16, tail: true }), c.box, "box");
    close(ov.gradientBands(lay, "#FFD60A", "#FF4D00").slice(0, 4), c.bands, "bands");
  });

  it("picks the same font for other scripts", () => {
    for (const [text, want] of cases.scripts) expect(ov.scriptFont(text as string), text as string).toEqual(want);
  });
});

describe("motion", () => {
  it.each(cases.motion.map((c) => [c.name, c] as [string, (typeof cases.motion)[number]]))("%s has the same keys and slices", (_, c) => {
    const mo = ov.motion(c.item as ov.MotionItem, 1080, 1920, c.height, c.nChars);
    close(mo.keys, c.keys, "keys");
    expect(mo.fadeIn).toEqual(c.fadeIn);
    expect(mo.fadeOut).toEqual(c.fadeOut);
    for (const [t, key] of c.probes) close(ov.at(mo, t as number), key, `at ${t}`);
    close(ov.slices(mo, [540, 700], [-120, 60], 1.3).slice(0, 6), c.slices, "slices");
  });

  it("draws shapes on in the same steps", () => {
    const mo = ov.motion(cases.drawOn.item as ov.MotionItem, 1080, 1920, 120);
    close(mo.keys, cases.drawOn.keys, "keys");
  });

  it("rounds times to the same hundredths", () => {
    for (const [t, want] of cases.grid) expect(ov.grid(t)).toBe(want);
  });
});

describe("shapes and colours", () => {
  it.each(cases.shapes.map((c) => [c.shape, c] as [string, (typeof cases.shapes)[number]]))("%s has the same lines", (_, c) => {
    const lines = ov.shapeLines(c.shape, 360, 120);
    close(lines, c.lines, "lines");
    for (const [f, want] of Object.entries(c.partial)) close(ov.partial(lines, Number(f)), want, `partial ${f}`);
    expect(ov.shapeWidth(c.shape, 12, 120)).toBe(c.width);
  });

  it("rounds boxes the same way", () => {
    close(ov.roundedRect(-100, -40, 100, 40, 16), cases.boxes[0]);
    close(ov.roundedRect(-100, -40, 100, 40, 500, true), cases.boxes[1]);
    close(ov.roundedRect(-10, -10, 10, 10, 0), cases.boxes[2]);
  });

  it("mixes colours the same way", () => {
    for (const [a, b, f, want] of cases.mix) expect(ov.mixHex(a as string, b as string, f as number)).toBe(want);
  });

  it("follows libass's whole milliseconds inside a slice", () => {
    const s: ov.Slice = { t0: 1, t1: 1.5, p0: [0, 0], p1: [100, 0], org: [0, 0], s0: 1, s1: 2, r0: 0, r1: 10, a0: 0, a1: 1, chars: -1, draw: 1 };
    expect(ov.sliceValues(s, 1.25).p[0]).toBeCloseTo(50);
    expect(ov.sliceValues(s, 1.0004).p[0]).toBe(0);
    expect(ov.sliceAt([s], 1.5)).toBeNull();
    expect(ov.sliceAt([s], 1)).toBe(s);
  });
});
