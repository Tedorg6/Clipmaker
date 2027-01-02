import { describe, expect, test } from "vitest";
import tokensCss from "./tokens.css?raw";

// Every source file, as text (Vite reads them; no Node file APIs needed).
const globbed = import.meta.glob("../**/*.{ts,tsx,css}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
// Keys are relative to this folder ("./tokens.css", "../ui/Button.tsx"); make them relative to src/.
const sources = Object.fromEntries(Object.entries(globbed).map(([k, v]) => [k.startsWith("./") ? `styles/${k.slice(2)}` : k.slice(3), v]));

// The tokens file holds interface colors; content/colors.ts holds colors that are part of the video.
const ALLOWED = ["styles/tokens.css", "content/colors.ts", "api/schema.ts"];

describe("colors come from the tokens", () => {
  test("no hex colors outside the tokens file", () => {
    const found: string[] = [];
    for (const [path, text] of Object.entries(sources)) {
      if (ALLOWED.includes(path) || path.endsWith(".test.ts")) continue;
      text.split("\n").forEach((line, i) => {
        // #abc, #aabbcc, #aabbccdd as a value (not an id like "#root" or a URL fragment)
        for (const m of line.matchAll(/(?<![\w&/])#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b/g)) {
          found.push(`${path}:${i + 1}  ${m[0]}`);
        }
      });
    }
    expect(found, "Use a token (bg-panel, text-muted, token('--amber')...) or content/colors.ts for video colors").toEqual([]);
  });

  test("the scan finds the files it should", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(30);
    expect(Object.keys(sources)).toContain("ui/Button.tsx");
    expect(Object.keys(sources)).toContain("styles/tokens.css");
  });
});

// --- Contrast (WCAG 2) -------------------------------------------------------------------------

function themeTokens(selector: string): Record<string, string> {
  const block = tokensCss.split(selector)[1].split("}")[0];
  const out: Record<string, string> = {};
  for (const m of block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) out[m[1]] = m[2];
  return out;
}

function luminance(hex: string): number {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const THEMES = { dark: themeTokens('[data-theme="dark"] {'), light: themeTokens('[data-theme="light"] {') };
const SURFACES = ["bay", "panel", "raised"];
const PLATFORM_COLORS = ["platform-youtube", "platform-instagram", "platform-facebook", "platform-tiktok"];
const TRACKS = ["track-video", "track-text", "track-captions", "track-stickers", "track-audio", "track-effects", "track-music", "track-sfx"];

describe.each(Object.entries(THEMES))("%s theme is readable", (_name, t) => {
  test("both themes define the same tokens", () => {
    expect(Object.keys(t).sort()).toEqual(Object.keys(THEMES.dark).sort());
  });

  test.each(["paper", "muted", "amber-text", "danger", "ok"])("text color %s reaches 4.5 : 1 on every surface", (name) => {
    for (const s of SURFACES) expect(contrast(t[name], t[s]), `${name} on ${s}`).toBeGreaterThanOrEqual(4.5);
  });

  test.each(["control-edge", "amber", ...TRACKS, ...PLATFORM_COLORS])("control or track color %s reaches 3 : 1 on every surface", (name) => {
    for (const s of SURFACES) expect(contrast(t[name], t[s]), `${name} on ${s}`).toBeGreaterThanOrEqual(3);
  });

  test("button labels reach 4.5 : 1 on their fills", () => {
    for (const fill of ["amber-fill", "amber-fill-hover", "amber-fill-pressed"]) {
      expect(contrast(t["amber-ink"], t[fill]), `amber-ink on ${fill}`).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast("#ffffff", t["danger-fill"]), "white on danger-fill").toBeGreaterThanOrEqual(4.5);
  });
});
