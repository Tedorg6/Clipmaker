// Numbers and words for the Insights screen and its charts (no DOM, so they can be tested alone).

const COMPACT = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const FULL = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });

/** 1,284 under ten thousand, then 12.9K, 1.2M. */
export function count(n: number): string {
  return Math.abs(n) < 10000 ? FULL.format(n) : COMPACT.format(n);
}

export function signed(n: number): string {
  if (n === 0) return "no change";
  return `${n > 0 ? "+" : "−"}${count(Math.abs(n))}`;
}

/** Where a ratio to your usual sits across the bar cell, in percent, on a doubling scale: ½× near the left edge,
 * 2× near the right, your usual in the middle (further out is drawn at the edge; its label still says how far). The
 * outer eighth on each side is left for the label at the bar's end. */
export function ratioPos(ratio: number): number {
  const half = Math.max(-1, Math.min(1, Math.log2(Math.max(ratio, 1e-6))));
  return 50 + half * 38;
}

export function effectLabel(effect: number): string {
  const pct = Math.round(effect * 100);
  if (Math.abs(pct) < 5) return "about usual";
  return `${pct > 0 ? "+" : "−"}${Math.abs(pct)}%`;
}

const SURE: Record<"low" | "medium" | "high", string> = { low: "Low", medium: "Medium", high: "High" };

export function sureWords(o: { confidence: "low" | "medium" | "high"; posts: number }): string {
  return o.posts < 8 ? "Early signal" : SURE[o.confidence];
}

