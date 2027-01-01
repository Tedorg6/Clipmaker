import { describe, expect, it } from "vitest";
import type { PlatformOut } from "./api/client";
import { asTag, everything, measure, postCaption, splitTags } from "./postText";

const limit = (value: number | null) => ({ value, checked: "2027-01-01", source: "https://example.com", note: "", suggest: null, label: null, count: null });
const youtube = { id: "youtube", name: "YouTube Shorts", manual: false, needs: "", text: { title: limit(100), caption: limit(5000), hashtags: limit(60) }, video: {}, posts_per_day: limit(100) } as PlatformOut;
const instagram = { ...youtube, id: "instagram", name: "Instagram Reels", text: { caption: limit(2200), hashtags: limit(5) } } as PlatformOut;

describe("post text", () => {
  it("counts the way the platforms do", () => {
    expect(measure("Café")).toBe(4);
    expect(measure("Café", "bytes")).toBe(5);
    expect(measure("🍞")).toBe(2); // one emoji is two UTF-16 units
    expect(measure("🍞", "bytes")).toBe(4);
  });

  it("turns what was typed into a hashtag", () => {
    expect(asTag("home baking")).toBe("#HomeBaking");
    expect(asTag("#sourdough")).toBe("#Sourdough");
    expect(asTag("café_life")).toBe("#CaféLife");
    expect(asTag("!!!")).toBeNull();
    expect(asTag("a".repeat(40))!.length).toBe(30);
    expect(splitTags("home baking")).toEqual(["home baking"]);
    expect(splitTags("#bread #sourdough, rye")).toEqual(["bread", "sourdough", "rye"]);
  });

  it("puts the hashtags after the caption, and the title first for YouTube", () => {
    const tags = [{ tag: "#Bread", kind: "broad" as const }, { tag: "#Sourdough", kind: "niche" as const }];
    expect(postCaption("  Why it rises.  ", tags)).toBe("Why it rises.\n\n#Bread #Sourdough");
    expect(postCaption("", tags)).toBe("#Bread #Sourdough");
    const t = { title: "Why sourdough rises", caption: "Why it rises.", hashtags: tags };
    expect(everything(youtube, t)).toBe("Why sourdough rises\n\nWhy it rises.\n\n#Bread #Sourdough");
    expect(everything(instagram, t)).toBe("Why it rises.\n\n#Bread #Sourdough");
  });
});
