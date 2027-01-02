import { describe, expect, it } from "vitest";
import { count, effectLabel, ratioPos, signed, sureWords } from "./insightsFormat";

describe("Insights chart helpers", () => {
  it("puts your usual in the middle and doubling at equal steps", () => {
    expect(ratioPos(1)).toBe(50);
    expect(ratioPos(2) - 50).toBeCloseTo(50 - ratioPos(0.5));
    expect(ratioPos(2)).toBeCloseTo(88);
    expect(ratioPos(10)).toBe(ratioPos(2)); // further out is drawn at the edge
    expect(ratioPos(0)).toBe(ratioPos(0.5));
  });

  it("labels effects plainly", () => {
    expect(effectLabel(0.26)).toBe("+26%");
    expect(effectLabel(-0.31)).toBe("−31%");
    expect(effectLabel(0.03)).toBe("about usual");
  });

  it("writes counts in full under ten thousand, then compact", () => {
    expect(count(1284)).toBe((1284).toLocaleString());
    expect(count(12900)).toMatch(/12\.9/);
    expect(signed(0)).toBe("no change");
    expect(signed(-40)).toBe("−40");
    expect(signed(350)).toBe("+350");
  });

  it("calls fewer than 8 posts an early signal, whatever the maths says", () => {
    expect(sureWords({ posts: 5, confidence: "high" })).toBe("Early signal");
    expect(sureWords({ posts: 16, confidence: "high" })).toBe("High");
  });
});
