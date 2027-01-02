import { describe, expect, it } from "vitest";
import { addKeywords, cleanKeyword, clockAt, fetchedWords } from "./trendsText";

describe("trends words", () => {
  it("says when data was fetched in plain words", () => {
    const now = 1_000_000;
    expect(fetchedWords(now - 30, now)).toBe("just now");
    expect(fetchedWords(now - 5 * 60, now)).toBe("5 minutes ago");
    expect(fetchedWords(now - 3600, now)).toBe("an hour ago");
    expect(fetchedWords(now - 5 * 3600, now)).toBe("5 hours ago");
    expect(fetchedWords(now - 40 * 3600, now)).toBe("yesterday");
    expect(fetchedWords(now - 5 * 86400, now)).toMatch(/^on /);
    expect(fetchedWords(now + 100, now)).toBe("just now"); // a clock a little ahead never says "in the future"
  });

  it("shows where a moment starts", () => {
    expect(clockAt(4.6)).toBe("0:04");
    expect(clockAt(65)).toBe("1:05");
    expect(clockAt(3725)).toBe("1:02:05");
  });

  it("cleans typed keywords and adds them without repeats", () => {
    expect(cleanKeyword("  air-fryer   <b>potatoes</b> ")).toBe("air-fryer b potatoes b");
    expect(cleanKeyword("x".repeat(50))).toHaveLength(40);
    expect(addKeywords(["Stew"], "stew, miso butter,, dinner", 3)).toEqual(["Stew", "miso butter", "dinner"]);
    expect(addKeywords(["a", "b"], "c, d", 3)).toEqual(["a", "b", "c"]); // never more than the limit
    expect(addKeywords([], "  ,  ", 5)).toEqual([]);
  });
});
