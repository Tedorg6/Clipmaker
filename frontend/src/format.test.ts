import { describe, expect, it } from "vitest";
import { linksIn, looksLikeLink, shortLink } from "./format";

describe("several links at once", () => {
  it("finds one link per line, ignoring blank lines and spaces", () => {
    expect(linksIn("https://a.example/v/1\n\n  https://b.example/v/2  \r\nhttps://c.example/v/3\n")).toEqual([
      "https://a.example/v/1",
      "https://b.example/v/2",
      "https://c.example/v/3",
    ]);
  });
  it("also splits links pasted on one line with spaces or commas", () => {
    expect(linksIn("https://a.example/1, https://b.example/2 https://c.example/3")).toHaveLength(3);
  });
  it("sees one link as one", () => {
    expect(linksIn("  https://www.youtube.com/watch?v=abc  ")).toEqual(["https://www.youtube.com/watch?v=abc"]);
    expect(looksLikeLink("https://www.youtube.com/watch?v=abc")).toBe(true);
    expect(linksIn("")).toEqual([]);
  });
});

describe("a link in place of a title", () => {
  it("keeps the site and the page", () => {
    expect(shortLink("https://www.youtube.com/watch?v=hUYP14z7zOQ")).toBe("youtube.com/watch?v=hUYP14z7zOQ");
    expect(shortLink("https://example.com/")).toBe("example.com");
  });
  it("shortens long ones", () => {
    const s = shortLink(`https://example.com/${"a".repeat(100)}`);
    expect(s).toHaveLength(60);
    expect(s.endsWith("…")).toBe(true);
  });
});
