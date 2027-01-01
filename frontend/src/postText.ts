// Pure helpers for the post text panel (components/PostText.tsx): counting like the platforms, hashtags, the text
// as it's pasted. Kept apart from the panel so they can be tested without a browser.
import type { PlatformOut, PostTag, PostTextOut } from "./api/client";

/** Length the way the platforms count: UTF-16 code units for characters, or UTF-8 bytes. */
export function measure(text: string, count: "chars" | "bytes" = "chars"): number {
  return count === "bytes" ? new TextEncoder().encode(text).length : text.length;
}

/** A hashtag from what was typed: # and each word capitalised (#SourdoughStarter). Null when nothing usable. */
export function asTag(text: string): string | null {
  const parts = text.replace(/_/g, " ").match(/[\p{L}\p{N}]+/gu);
  if (!parts) return null;
  const tag = "#" + parts.map((p) => p.charAt(0).toUpperCase() + p.slice(1)).join("").slice(0, 29);
  return /^#[\p{L}\p{N}_]{1,29}$/u.test(tag) ? tag : null;
}

/** What was typed in the add box as separate tags: commas, new lines or a # start a new one, so "home baking"
 * is one tag (#HomeBaking) and "#bread #sourdough" is two. */
export const splitTags = (text: string) => text.split(/[,#\n]+/).map((t) => t.trim()).filter(Boolean);

export const hashtagLine = (tags: PostTag[]) => tags.map((t) => t.tag).join(" ");
/** The caption as it is posted: the words, then the hashtags. */
export const postCaption = (caption: string, tags: PostTag[]) => [caption.trim(), hashtagLine(tags)].filter(Boolean).join("\n\n");

/** Everything to paste in one go: the title (YouTube), then the caption with its hashtags. */
export function everything(p: PlatformOut, t: Pick<PostTextOut, "title" | "caption" | "hashtags">): string {
  return [p.text.title ? t.title.trim() : "", postCaption(t.caption, t.hashtags)].filter(Boolean).join("\n\n");
}
