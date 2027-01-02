// Words for the Trends screen that are worked out in the browser (the server sends everything else in words).

/** "just now", "5 minutes ago", "3 hours ago", "yesterday", "on 2 Jan" — when data was fetched. */
export function fetchedWords(
  at: number,
  now: number = Date.now() / 1000,
): string {
  const s = Math.max(0, now - at);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 36 * 3600) {
    const h = Math.round(s / 3600);
    return h === 1 ? "an hour ago" : `${h} hours ago`;
  }
  if (s < 48 * 3600) return "yesterday";
  return `on ${new Date(at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
}

/** "0:42" or "1:05:10": where a moment starts in its video. */
export function clockAt(seconds: number): string {
  const t = Math.max(0, Math.floor(seconds));
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const sec = String(t % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

export const FIT_LABEL: Record<string, string> = {
  strong: "Strong fit",
  good: "Good fit",
  loose: "Loose fit",
};

/** A keyword as typed: trimmed, spaces collapsed, at most 40 characters; "" when nothing is left. */
export function cleanKeyword(text: string): string {
  return text
    .replace(/[^\p{L}\p{N}\s'&+-]/gu, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 40);
}

/** Add typed keywords (comma-separated) to a list, without repeats (ignoring case). */
export function addKeywords(
  list: string[],
  typed: string,
  max: number,
): string[] {
  const out = [...list];
  for (const part of typed.split(",")) {
    const k = cleanKeyword(part);
    if (
      k &&
      !out.some((o) => o.toLowerCase() === k.toLowerCase()) &&
      out.length < max
    )
      out.push(k);
  }
  return out;
}
