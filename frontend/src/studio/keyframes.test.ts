import { describe, expect, it } from "vitest";
import data from "../../../tests/golden/keyframe_cases.json";
import { EASES, STEP, ease, points, valueAt, type Ease, type Keyframe } from "./keyframes";

describe("keyframes match the export's (tests/golden/keyframe_cases.json)", () => {
  it("uses the same step", () => expect(STEP).toBe(data.step));

  it.each(EASES)("eases %s the same way", (name) => {
    for (const [u, v] of (data.ease as Record<string, number[][]>)[name]) expect(ease(name as Ease, u)).toBeCloseTo(v, 10);
  });

  it.each(data.sets.map((s) => [s.name, s] as const))("gives the same values and points for %s", (_, set) => {
    const keys = set.keys as Keyframe[];
    for (const [t, v] of set.values) expect(valueAt(keys, t, 7)).toBeCloseTo(v, 10);
    expect(points(keys, 3.5)).toEqual(set.points);
  });
});
