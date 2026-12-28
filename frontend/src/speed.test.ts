import { describe, expect, it } from "vitest";
import { framesPerSecond, percentile, speedRows, speedTable } from "./speed";

describe("speed on this computer", () => {
  it("works out percentiles and frame rates", () => {
    expect(percentile([5, 1, 9, 3, 7], 0.95)).toBe(9);
    expect(percentile([5, 1, 9, 3, 7], 0.5)).toBe(5);
    expect(percentile([], 0.95)).toBe(0);
    expect(framesPerSecond([0, 1000 / 60, 2000 / 60, 3000 / 60])).toBeCloseTo(60);
    expect(framesPerSecond([10])).toBe(0);
  });

  it("puts each target next to what was measured, and says what to do when nothing was", () => {
    const rows = speedRows({ open: [{ seconds: 1.24, clipSeconds: 59.6, at: 0 }], playback: { fps: 24.4, overlays: 3, effects: 1, videos: 1, at: 0 } },
      [{ quality: "standard", clip_seconds: 30, seconds: 120, finished_at: 2 }, { quality: "draft", clip_seconds: 30, seconds: 54, finished_at: 1 }]);
    expect(rows.map((r) => r.met)).toEqual([true, null, null, false, null, true]);
    expect(rows[0].got).toBe("1.2 s for a 1:00 clip");
    expect(rows[5].got).toBe("0:30 clip in 0:54 (1.8 times its length)");
    expect(rows[1].got).toBeNull();
    const table = speedTable(rows, new Date(2026, 11, 28), "Chrome");
    expect(table).toContain("| Opening a clip in the editor | under 2 s for a 60-second clip | 1.2 s for a 1:00 clip | met |");
    expect(table).toContain("| Clicks and key presses | on screen within 100 ms | not measured yet |  |");
    expect(table).toContain("(Chrome)");
  });
});
