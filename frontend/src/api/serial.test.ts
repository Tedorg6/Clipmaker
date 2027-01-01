import { describe, expect, it } from "vitest";
import { serialLatest } from "./serial";

describe("serialLatest", () => {
  it("sends one at a time, and the newest value last", async () => {
    const sent: number[] = [];
    const applied: number[] = [];
    let inFlight = 0;
    let most = 0;
    const save = serialLatest(async (v: number) => {
      sent.push(v);
      inFlight++;
      most = Math.max(most, inFlight);
      // Older requests take longer, as a busy server might: without ordering they would land last.
      await new Promise((r) => setTimeout(r, v === 1 ? 30 : 5));
      applied.push(v);
      inFlight--;
    });
    save(1);
    save(2);
    save(3);
    await save(4);
    expect(most).toBe(1);
    expect(sent).toEqual([1, 4]); // 2 and 3 were overtaken while 1 was being sent
    expect(applied.at(-1)).toBe(4);
  });

  it("keeps going after a failed send", async () => {
    const sent: string[] = [];
    const save = serialLatest(async (v: string) => {
      sent.push(v);
      if (v === "a") throw new Error("offline");
    });
    save("a");
    await save("b");
    expect(sent).toEqual(["a", "b"]);
  });
});
