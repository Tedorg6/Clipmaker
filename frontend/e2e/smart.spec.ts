// Milestone 11, the smart tools. In the editor: filler words, pauses shortened (and Undo bringing them back),
// fit to length with the wheel, the jump-cut zoom, and key words picked in the captions panel or marked in
// Words. Then preview against export: key words in their own colour (in a plain style and in karaoke, where
// they wait in it) and the jump-cut zoom, each exported for real and compared frame by frame
// (tests/parity_compare.py), with a wrong picture that must fail, so the check can tell.
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { exportClip, frameOf, save, shoot, type Check, type Doc, type Fixture } from "./compare";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors, wordyStretch } from "./helpers";

type Track = { kind: string; main?: boolean; items: { sourceIn: number; sourceOut: number }[]; keywords?: number[] };
type Saved = { duration: number; jumpZoom: boolean; tracks: Track[] };

/** Arrow keys and Undo act on the editor, not on whatever control was last clicked. */
const unfocus = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

async function openClip(page: Page): Promise<number> {
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const href = await page.getByRole("link", { name: "Edit" }).first().getAttribute("href");
  return Number(href!.split("/").pop());
}

test.describe("in the editor", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("filler words, pauses, fit to length, jump-cut zoom and key words", async ({ page, request }) => {
    test.setTimeout(300_000);
    const errors = watchForErrors(page);
    const clipId = await openClip(page);
    await page.goto(`/clip/${clipId}`);
    await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
    const saved = async (): Promise<Saved> => {
      await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
      return (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
    };
    const keywords = (d: Saved) => d.tracks.find((t) => t.kind === "captions")!.keywords ?? [];
    const start = await saved();
    const drawer = page.locator("#studio-drawer");
    await page.getByRole("button", { name: "Smart", exact: true }).click();
    await expect(drawer.getByRole("heading", { name: "Smart tools" })).toBeVisible();

    // Filler words: the test voice may or may not stumble; either way the answer is shown, and taking out
    // what was found makes the clip shorter.
    await drawer.getByRole("button", { name: "Find filler words" }).click();
    const fillers = drawer.getByRole("list", { name: "Filler words found" });
    await expect(fillers.or(page.getByText("No filler words or stumbles found."))).toBeVisible({ timeout: 20_000 });
    if (await fillers.isVisible()) {
      await drawer.getByRole("button", { name: /^Remove \d+$/ }).click();
      expect((await saved()).duration).toBeLessThan(start.duration);
      await unfocus(page);
      await page.keyboard.press("Control+z");
      await expect.poll(async () => (await saved()).duration).toBeCloseTo(start.duration, 2);
    }

    // Pauses: measured on the sound, every one over 0.3 s; shortening them makes the clip shorter by what was
    // said, and one Undo puts them all back.
    await drawer.getByRole("slider", { name: "Pauses longer than" }).focus();
    await page.keyboard.press("Home");
    await drawer.getByRole("button", { name: "Find pauses" }).click();
    const pauses = drawer.getByRole("list", { name: "Pauses found" });
    await expect(pauses).toBeVisible({ timeout: 30_000 });
    expect(await pauses.getByRole("checkbox").count()).toBeGreaterThan(0);
    await expectAccessible(page, "Editor, Smart tools with pauses found");
    await drawer.getByRole("button", { name: /^Shorten \d+ pauses?$/ }).click();
    const shorter = await saved();
    expect(shorter.duration).toBeLessThan(start.duration - 0.1);
    await unfocus(page);
    await page.keyboard.press("Control+z");
    await expect.poll(async () => (await saved()).duration).toBeCloseTo(start.duration, 2);

    // Fit to length: 10 seconds on the wheel; the sentences come back marked, the opening and the ending kept,
    // and dropping them makes the clip shorter, starting where it started.
    const wheel = drawer.getByRole("slider", { name: "Fit this clip to" });
    await wheel.focus();
    await page.keyboard.press("Home");
    await page.keyboard.press("ArrowUp");
    await expect(wheel).toHaveAttribute("aria-valuetext", /10 seconds/);
    await drawer.getByRole("button", { name: "Suggest what to drop" }).click();
    const sentences = drawer.getByRole("list", { name: "Sentences in this clip" });
    await expect(sentences).toBeVisible({ timeout: 20_000 });
    await expect(sentences.getByRole("button", { name: /the hook, always kept$/ })).toBeDisabled();
    await expect(sentences.getByRole("button", { name: /the payoff, always kept$/ })).toBeDisabled();
    await expect(sentences.getByRole("button", { name: /, dropped$/ }).first()).toBeVisible();
    await drawer.getByRole("button", { name: /^Drop \d+ sentences?$/ }).click();
    const fitted = await saved();
    expect(fitted.duration).toBeLessThan(start.duration - 1);
    const main = (d: Saved) => d.tracks.find((t) => t.kind === "video" && t.main)!.items;
    expect(main(fitted)[0].sourceIn).toBeCloseTo(main(start)[0].sourceIn, 2);
    expect(main(fitted).length).toBeGreaterThan(1);

    // Jump-cut zoom: on for the document.
    await drawer.getByRole("switch", { name: /Zoom in at every other cut/ }).click();
    expect((await saved()).jumpZoom).toBe(true);

    // Key words, picked for you in the captions panel, checked first...
    await page.getByRole("button", { name: "Captions", exact: true }).click();
    await page.getByRole("button", { name: "Pick key words" }).click();
    const offer = page.getByRole("list", { name: "Suggested key words" });
    // A busy CI machine can take a while the first time. If the list doesn't come, say what came in its place.
    const instead = page.getByRole("alert").or(page.getByText(/key words are already marked|No words stand out/));
    await expect(offer.or(instead).first()).toBeVisible({ timeout: 60_000 });
    if (!(await offer.isVisible())) throw new Error(`No key words offered. The page said: ${await instead.first().innerText()}`);
    const picked = await offer.getByRole("checkbox").count();
    expect(picked).toBeGreaterThan(0);
    if (picked > 1) await offer.getByRole("checkbox").first().uncheck(); // the one left unticked isn't used
    await page.getByRole("button", { name: "Use the ones chosen" }).click();
    const withKeys = keywords(await saved());
    expect(withKeys.length).toBe(picked > 1 ? picked - 1 : picked);
    await expect(page.getByRole("list", { name: "Key words" })).toBeVisible();
    // ...and the preview's captions know them.
    const lay = await (await request.post(`/api/clips/${clipId}/timeline-captions`, { data: { document: await saved() } })).json();
    expect(lay.keywords.length).toBeGreaterThan(0);

    // ...or marked by hand in Words.
    await page.getByRole("button", { name: "Words", exact: true }).click();
    const list = page.getByRole("listbox", { name: "Words in this clip" });
    const labels = await list.getByRole("option").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label") ?? ""));
    const k = labels.findIndex((l) => !l.endsWith(", cut") && !l.endsWith(", key word"));
    const label = labels[k];
    await list.getByRole("option").nth(k).click();
    await page.getByRole("button", { name: "Key word", exact: true }).click();
    await expect(list.getByRole("option", { name: `${label}, key word` }).first()).toBeVisible();
    expect(keywords(await saved()).length).toBe(withKeys.length + 1);
    await expect(page.getByRole("button", { name: "Not a key word", exact: true })).toBeVisible();

    expect(errors).toEqual([]);
  });
});

// --- preview against export --------------------------------------------------------------------------------------

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const OUT = fileURLToPath(new URL("../test-results/smart", import.meta.url));
const BG = "#2A2A2A";
const PICTURE_THRESHOLD = 0.92; // backend/timeline/registry.py
const COLOUR_LIMIT = 20;
const KEY = "#22D3EE"; // far from the styles' own colours, so a key word drawn in the wrong one shows

type Entry = { id: string; kind: string; parity_threshold?: number | null };

/** The clip's document fitted into a plain background, made of `pieces` (source seconds). */
function base(doc: Doc, pieces: { from: number; to: number }[]): Doc {
  const d = structuredClone(doc);
  const first = d.tracks[0].items[0];
  let at = 0;
  d.tracks[0].items = pieces.map((p, k) => {
    const it = { ...structuredClone(first), id: `v${k + 1}`, start: at, sourceIn: p.from, sourceOut: p.to, speed: 1, transitionOut: null,
      layout: { ...first.layout, mode: "fit" }, look: null, adjust: {}, effects: [], freeze: false, reverse: false, keyframes: {} };
    at += p.to - p.from;
    return it;
  });
  d.duration = Math.round(at * 1000) / 1000;
  d.jumpZoom = false;
  d.canvas.background = { type: "color", color: BG, color2: BG, assetId: null };
  d.tracks = d.tracks.filter((t: { kind: string }) => t.kind !== "overlay" && t.kind !== "audio");
  for (const t of d.tracks) if (t.kind === "captions") Object.assign(t, { hidden: true, emoji: {}, keywords: [] });
  return d;
}

async function keyWords(request: APIRequestContext, clipId: number, doc: Doc, preset: string): Promise<Fixture> {
  const d = base(doc, [await wordyStretch(request, clipId)]);
  const track = d.tracks.find((t: { kind: string }) => t.kind === "captions");
  Object.assign(track, { hidden: false, style: { ...track.style, preset, y: null, font: null, keywordColor: KEY } });
  const plain = await (await request.post(`/api/clips/${clipId}/timeline-captions`, { data: { document: d } })).json();
  expect(plain?.groups?.length, "captions for the stretch with words").toBeGreaterThan(0);
  // Every other word is a key word, so each caption has both kinds side by side.
  const sources: Record<string, number> = plain.sources;
  track.keywords = Object.entries(sources).filter(([n]) => Number(n) % 2 === 0).map(([, i]) => i);
  const lay = await (await request.post(`/api/clips/${clipId}/timeline-captions`, { data: { document: d } })).json();
  expect(lay.keywords.length).toBeGreaterThan(2);
  const words: [number, number, number][] = lay.groups.flatMap((g: { word_times: [number, number, number][] }) => g.word_times);
  const picks = [0.15, 0.35, 0.55, 0.75, 0.9].map((f) => words[Math.min(words.length - 1, Math.floor(f * words.length))]);
  const name = `keywords-${preset}`;
  return { name, doc: d, checks: picks.map(([, s, t], i): Check => ({ name: `${name}-${i}`, entry: `caption:${preset}`, frame: frameOf((s + t) / 2), region: "bottom" })) };
}

const PIECE = 1.2;

function jumpZoom(doc: Doc): Fixture {
  // Four pieces filling a small frame (as the effects' fixture: what is measured is the zoom, not how two
  // programs enlarge a picture); pieces 2 and 4 are 8% closer. The wrong picture is the next piece's frame,
  // so a fifth piece follows the last one checked.
  const d = base(doc, [0, 1, 2, 3, 4].map((k) => ({ from: 30 + k * 1.5, to: 30 + k * 1.5 + PIECE })));
  d.canvas = { ...d.canvas, width: 360, height: 640 };
  for (const it of d.tracks[0].items) it.layout = { ...it.layout, mode: "full", crop: { track: "manual", x: 0.42, y: 0.5 } };
  d.jumpZoom = true;
  const checks: Check[] = [];
  d.tracks[0].items.slice(0, 4).forEach((it: Doc, k: number) =>
    [0.3, 0.8].forEach((f, i) => checks.push({ name: `jump-zoom-${k}-${i}`, entry: "jump-zoom", frame: frameOf(it.start + PIECE * f), region: "full" })));
  return { name: "jump-zoom", doc: d, checks, controlFrames: frameOf(PIECE) };
}

test.describe("preview against export", () => {
  // A tall window at twice the pixels, as parity.spec.ts: the preview comes out about as big as the export.
  test.use({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 2 });

  test("the preview matches the export for key words and the jump-cut zoom", async ({ page, request }) => {
    test.setTimeout(1_200_000);
    mkdirSync(OUT, { recursive: true });
    const clipId = Number(process.env.PARITY_CLIP ?? 0) || (await openClip(page));
    const original = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
    const entries: Entry[] = await (await request.get("/api/registry")).json();
    const threshold = (entry: string) => entries.find((e) => `${e.kind}:${e.id}` === entry)?.parity_threshold ?? PICTURE_THRESHOLD;
    const fixtures = [await keyWords(request, clipId, original, "bold"), await keyWords(request, clipId, original, "karaoke"), jumpZoom(original)];

    const lines: string[] = [];
    const low: string[] = [];
    for (const fx of fixtures) {
      await save(request, clipId, fx.doc);
      const video = join(OUT, `${fx.name}.mp4`);
      await exportClip(request, clipId, video);
      const shots = await shoot(page, clipId, fx, OUT);
      const job = join(OUT, `${fx.name}.json`);
      writeFileSync(job, JSON.stringify({
        video, bg: BG, out_dir: join(OUT, "pairs"), ...(fx.controlFrames ? { control_frames: fx.controlFrames } : {}),
        checks: fx.checks.map((c) => ({ name: c.name, frame: c.frame, region: c.region, preview: shots[c.name] })),
      }));
      const got: { ssim: number[]; colour: number[]; control: number | null; control_colour: number | null; control_kind: string } = JSON.parse(
        execFileSync("uv", ["run", "python", "-m", "tests.parity_compare", job], { cwd: ROOT, encoding: "utf-8" }));
      const needs = threshold(fx.checks[0].entry);
      fx.checks.forEach((c, i) => {
        const ok = got.ssim[i] >= needs && got.colour[i] <= COLOUR_LIMIT;
        lines.push(`${ok ? "ok  " : "LOW "} ${c.name}  ssim ${got.ssim[i].toFixed(4)} (needs ${needs})  colour ${got.colour[i].toFixed(2)}`);
        if (!ok) low.push(c.name);
      });
      console.log(lines.splice(0).join("\n") + `\n     control (${got.control_kind}): ssim ${got.control}, colour ${got.control_colour}`);
      const caught = got.control! < needs || (got.control_colour ?? 0) > COLOUR_LIMIT;
      expect(caught, `${fx.name}: ${got.control_kind} off scores ${got.control}, colour ${got.control_colour}`).toBe(true);
    }
    await save(request, clipId, original);
    expect(low, "every check reaches its threshold").toEqual([]);
  });
});
