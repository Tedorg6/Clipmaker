import { describe, expect, it } from "vitest";
import data from "../../../tests/golden/effect_cases.json";
import type { EffectRef } from "./doc";
import { frameValues } from "./effects";

describe("the preview draws each effect with the export's numbers (tests/test_effects.py writes them)", () => {
  for (const c of data.cases) {
    const e = c.effect as unknown as EffectRef;
    it(`${e.id} from ${e.start}s${e.enabled === false ? ", switched off" : ""}`, () => {
      data.moments.forEach((t, i) => {
        const got = frameValues(e, data.piece, data.width, data.height, t);
        const want = c.values[i];
        if (want === null) expect(got).toBeNull();
        else {
          expect(got).not.toBeNull();
          for (const [k, v] of Object.entries(want)) {
            if (typeof v === "number") expect((got as Record<string, number>)[k]).toBeCloseTo(v, 5);
            else expect((got as Record<string, unknown>)[k]).toEqual(v);
          }
        }
      });
    });
  }
});
