import { describe, expect, it } from "vitest";
import { place } from "./watermark";

// The same cases as tests/test_watermark.py: the preview and the export put the logo in the same place.
describe("watermark placement", () => {
  it("matches the export", () => {
    expect(place("top-right", 0.2, 0.05, 400, 200, 1080, 1920)).toEqual({ x: 0.85, y: 0.0563, width: 216 });
    expect(place("bottom-left", 0.2, 0.05, 400, 200, 1080, 1920)).toEqual({ x: 0.15, y: 0.9438, width: 216 });
    expect(place("center", 0.2, 0, 100, 100, 1080, 1920)).toEqual({ x: 0.5, y: 0.5, width: 216 });
    expect(place("top", 0.1, 0.1, 300, 300, 1920, 1080)).toEqual({ x: 0.5, y: 0.2667, width: 192 });
  });
});
