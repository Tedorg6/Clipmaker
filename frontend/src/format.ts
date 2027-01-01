export function formatDuration(seconds: number | null | undefined): string {
  if (!seconds || seconds < 0 || !isFinite(seconds)) return "0:00";
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
  return `${m}:${String(sec).padStart(2, "0")}`;
}

export function formatLongDuration(seconds: number): string {
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  if (h > 0) return `${h} h ${m} min`;
  if (m > 0) return `${m} min`;
  return `${s} s`;
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${Math.round(bytes / 1024 ** 2)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} bytes`;
}

export function formatEta(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "Working out how long this will take";
  if (seconds < 20) return "Almost done";
  if (seconds < 90) return "About a minute left";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `About ${minutes} minutes left`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return `About ${h} h ${m} min left`;
}

export function formatDate(epochSeconds: number): string {
  const d = new Date(epochSeconds * 1000);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** Parse "1:23", "01:02:03" or "83" into seconds. Returns null if it doesn't parse. */
export function parseTime(text: string): number | null {
  const t = text.trim();
  if (!t) return null;
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null;
  const parts = t.split(":").map(Number);
  let total = 0;
  for (const p of parts) total = total * 60 + p;
  return total;
}

/** The links in what was typed or pasted: one per line (spaces and commas between them work too). */
export function linksIn(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .map((t) => t.trim())
    .filter(Boolean);
}

/** A link, short enough to stand in for a title: the site and the page, without https:// or www. */
export function shortLink(link: string, max = 60): string {
  let text = link;
  try {
    const u = new URL(link);
    text = `${u.host.replace(/^www\./, "")}${u.pathname === "/" ? "" : u.pathname}${u.search}`;
  } catch {
    /* not a full link: show it as it is */
  }
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

export function looksLikeLink(text: string): boolean {
  return /^(https?:\/\/|www\.)\S+\.\S+/i.test(text.trim()) || /^[a-z0-9-]+(\.[a-z0-9-]+)+\/\S*/i.test(text.trim());
}

export const SHAPE_LABELS: Record<string, string> = {
  "9:16": "Tall (9:16)",
  "1:1": "Square (1:1)",
  "4:5": "Portrait (4:5)",
  "16:9": "Wide (16:9)",
};

export const CAPTION_LABELS: Record<string, string> = {
  bold: "Bold",
  clean: "Clean",
  box: "Box",
  pop: "Pop",
  karaoke: "Karaoke",
  typewriter: "Typewriter",
  minimal: "Minimal",
  none: "No captions",
};

export const CATEGORY_LABELS: Record<string, string> = {
  funny: "Funny",
  insightful: "Insightful",
  emotional: "Emotional",
  surprising: "Surprising",
  "how-to": "How-to",
  story: "Story",
  debate: "Debate",
  highlight: "Highlight",
};

/** A small amount of money in US dollars, as people say it. */
export function formatMoney(dollars: number): string {
  if (dollars < 0.01) return "less than 1 cent";
  return `about $${dollars.toFixed(2)}`;
}

/** Estimated AI picking cost for a video, from the 10-minute and one-hour figures in Settings. */
export function aiEstimate(model: { per_hour: number; per_10_min: number }, seconds: number): number {
  const perSecond = (model.per_hour - model.per_10_min) / 3000;
  const fixed = model.per_10_min - perSecond * 600;
  return fixed + perSecond * seconds;
}
