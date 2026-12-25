import { describe, expect, it } from "vitest";
import {
  RANGE_VALUES,
  TARGET_VALUES,
  dragPos,
  dragVelocity,
  flingTarget,
  keyIndex,
  lengthBounds,
  lengthSentence,
  nearest,
  settle,
  step,
  typedIndex,
  valueParts,
  wheelSteps,
} from "./physics";

describe("values", () => {
  it("has Auto, 10 to 60 in fives, then 75, 90, 2, 2.5 and 3 minutes", () => {
    expect(TARGET_VALUES).toEqual(["auto", 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 75, 90, 120, 150, 180]);
    expect(RANGE_VALUES[0]).toBe(10);
    expect(RANGE_VALUES).not.toContain("auto");
  });
  it("reads values plainly", () => {
    expect(valueParts("auto")).toEqual({ number: "Auto", unit: "" });
    expect(valueParts(30)).toEqual({ number: "30", unit: "sec" });
    expect(valueParts(150)).toEqual({ number: "2.5", unit: "min" });
  });
});

describe("live sentence", () => {
  it("says the target and its 80 to 120 % window", () => {
    expect(lengthSentence({ mode: "target", seconds: 30 })).toBe("Clips about 30 seconds (24 to 36)");
    expect(lengthBounds({ mode: "target", seconds: 30 })).toEqual([24, 36]);
    expect(lengthSentence({ mode: "target", seconds: 120 })).toBe("Clips about 2 minutes (96 to 144 seconds)");
  });
  it("says ranges and auto", () => {
    expect(lengthSentence({ mode: "range", min: 20, max: 45 })).toBe("Clips 20 to 45 seconds");
    expect(lengthSentence({ mode: "range", min: 60, max: 120 })).toBe("Clips 60 seconds to 2 minutes");
    expect(lengthSentence({ mode: "range", min: 30, max: 30 })).toBe("Clips about 30 seconds");
    expect(lengthSentence({ mode: "auto" })).toMatch(/^Clips 20 to 60 seconds/);
  });
});

describe("snap", () => {
  it("settles exactly on the target without overshooting", () => {
    let m = { pos: 3.4, vel: 0, target: 3 };
    let lowest = m.pos;
    for (let i = 0; i < 200; i++) {
      m = step(m, 1 / 60);
      lowest = Math.min(lowest, m.pos);
    }
    expect(m.pos).toBeCloseTo(3, 3);
    expect(lowest).toBeGreaterThan(2.995); // critically damped: no wobble past the value
  });
  it("settles quickly, whatever the frame rate", () => {
    for (const dt of [1 / 30, 1 / 60, 1 / 144]) {
      const { motion, frames } = settle({ pos: 0, vel: 0, target: 1 }, dt);
      expect(motion.pos).toBe(1);
      expect(frames * dt).toBeLessThan(0.6);
    }
  });
  it("a fast fling carries a few values further, a slow release stays", () => {
    expect(flingTarget(5.2, 0, 17)).toBe(5);
    expect(flingTarget(5.2, 20, 17)).toBe(9);
    expect(flingTarget(5.2, -20, 17)).toBe(2);
    expect(flingTarget(15, 100, 17)).toBe(16); // never past the end
    expect(flingTarget(2, -100, 17, 3)).toBe(3); // nor below the lowest allowed value
  });
  it("a fling flows into the snap without jumping", () => {
    let m = { pos: 4, vel: 15, target: flingTarget(4, 15, 17) };
    let prev = m.pos;
    for (let i = 0; i < 60; i++) {
      m = step(m, 1 / 60);
      expect(Math.abs(m.pos - prev)).toBeLessThan(0.6);
      prev = m.pos;
    }
    expect(m.pos).toBeCloseTo(m.target, 2);
  });
});

describe("drag", () => {
  it("follows the finger, one row per row height", () => {
    expect(dragPos(5, -88, 44, 17)).toBe(7); // dragging up two rows shows longer values
    expect(dragPos(5, 44, 44, 17)).toBe(4);
  });
  it("pulls back past the ends", () => {
    const past = dragPos(0, 440, 44, 17); // ten rows past the start
    expect(past).toBeLessThan(0);
    expect(past).toBeGreaterThan(-10);
    expect(nearest(past, 17)).toBe(0);
  });
  it("measures the flick from the last tenth of a second", () => {
    const points = [
      { t: 0, y: 0 },
      { t: 400, y: 0 },
      { t: 450, y: -44 },
      { t: 500, y: -88 },
    ];
    expect(dragVelocity(points, 44)).toBeCloseTo(20, 5); // two rows in 0.1 s
    expect(dragVelocity([{ t: 0, y: 0 }], 44)).toBe(0);
    // Holding still before letting go: no fling.
    expect(dragVelocity([...points, { t: 700, y: -88 }], 44)).toBe(0);
  });
});

describe("mouse wheel and trackpad", () => {
  it("one notch is one value", () => {
    expect(wheelSteps(100, 0, 0).steps).toBe(1);
    expect(wheelSteps(-120, 0, 0).steps).toBe(-1);
    expect(wheelSteps(3, 1, 0).steps).toBe(1); // lines (Firefox)
  });
  it("a trackpad moves one value per 40 px", () => {
    let carry = 0;
    let total = 0;
    for (let i = 0; i < 20; i++) {
      const r = wheelSteps(6.5, 0, carry);
      carry = r.carry;
      total += r.steps;
    }
    expect(total).toBe(3); // 130 px
    expect(carry).toBeCloseTo(10, 5);
  });
  it("turning back starts afresh", () => {
    const r = wheelSteps(-12.5, 0, 30.5);
    expect(r.steps).toBe(0);
    expect(r.carry).toBeCloseTo(-12.5, 5);
  });
});

describe("keys and typing", () => {
  it("moves like a slider", () => {
    expect(keyIndex("ArrowUp", 5, 17)).toBe(6);
    expect(keyIndex("ArrowDown", 0, 17)).toBe(0);
    expect(keyIndex("PageUp", 5, 17)).toBe(9);
    expect(keyIndex("PageDown", 2, 17)).toBe(0);
    expect(keyIndex("Home", 9, 17)).toBe(0);
    expect(keyIndex("End", 0, 17)).toBe(16);
    expect(keyIndex("Home", 9, 17, 4)).toBe(4);
    expect(keyIndex("a", 1, 17)).toBeNull();
  });
  it("jumps to a typed length", () => {
    expect(typedIndex("45", TARGET_VALUES)).toBe(TARGET_VALUES.indexOf(45));
    expect(typedIndex("a", TARGET_VALUES)).toBe(0);
    expect(typedIndex("2m", TARGET_VALUES)).toBe(TARGET_VALUES.indexOf(120));
    expect(typedIndex("2.5 min", TARGET_VALUES)).toBe(TARGET_VALUES.indexOf(150));
    expect(typedIndex("33", TARGET_VALUES)).toBe(TARGET_VALUES.indexOf(35)); // the closest
    expect(typedIndex("100", TARGET_VALUES)).toBe(TARGET_VALUES.indexOf(90));
    expect(typedIndex("5", TARGET_VALUES)).toBe(TARGET_VALUES.indexOf(10));
    expect(typedIndex("2", TARGET_VALUES, 5)).toBe(5); // never below the lowest allowed
    expect(typedIndex("a", RANGE_VALUES)).toBe(-1);
    expect(typedIndex("x", TARGET_VALUES)).toBe(-1);
  });
});
