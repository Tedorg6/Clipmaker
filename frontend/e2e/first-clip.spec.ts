// Section 2 of the brief, done the way someone new would do it: Simple mode, no tour, only what is on the
// screen. Paste a link, turn the wheel to 30 seconds and make clips. Then, in the editor: cut out a boring part,
// add a title, change the caption style, put an emoji above someone's head, add music that gets quieter when
// people talk, a warm look and a zoom on a funny moment, and export. The export must look like the preview, and
// every change must undo back to the clip as it was, and redo forward again.
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { FPS, frameOf, shoot, type Doc } from "./compare";
import { expectAccessible, MEDIA, serveMedia, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const OUT = fileURLToPath(new URL("../test-results/first-clip", import.meta.url));
const TEXT_THRESHOLD = 0.88; // backend/timeline/registry.py: text drawn by libass and by the browser
const COLOUR_LIMIT = 20;

test.use({ viewport: { width: 1440, height: 900 } });

async function unfocus(page: Page) {
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

test("section 2: a link, 30-second clips, every editing task in Simple mode, and an export like the preview", async ({ page, request, browser }) => {
  test.setTimeout(900_000);
  const errors = watchForErrors(page);
  expect((await request.put("/api/settings", { data: { default_options: { clip_length: { mode: "auto" }, count: "auto", shape: "9:16", caption_style: "bold" } } })).ok()).toBe(true);
  const site = await serveMedia();
  try {
    // Home: paste a link, spin the wheel to 30 seconds, Make clips.
    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByPlaceholder("Paste a video link").fill(site.url("talk.mp4"));
    const wheel = page.getByRole("slider", { name: "Clip length" });
    const box = (await wheel.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    for (let i = 0; i < 12 && (await wheel.getAttribute("aria-valuetext")) !== "30 seconds"; i++) {
      await page.mouse.wheel(0, 100);
      await page.waitForTimeout(150);
    }
    await expect(wheel).toHaveAttribute("aria-valuetext", "30 seconds");
    await expect(page.getByText("Clips about 30 seconds (24 to 36)")).toBeVisible();
    await page.getByRole("button", { name: "Make clips" }).click();
    await expect(page).toHaveURL(/\/project\/\d+$/);
    const projectId = Number(page.url().split("/").pop());
    await waitForClips(page);
    await waitForAllClips(page);
    const project = await (await request.get(`/api/projects/${projectId}`)).json();
    const lengths = project.clips.map((c: { start: number; end: number }) => c.end - c.start);
    expect(lengths.length).toBeGreaterThan(0);
    for (const l of lengths) expect(l, `clip lengths ${lengths.join(", ")}`).toBeGreaterThanOrEqual(24 - 0.5);
    for (const l of lengths) expect(l, `clip lengths ${lengths.join(", ")}`).toBeLessThanOrEqual(36 + 0.5);

    // Edit: the editor opens in Simple mode, with no tour (it was seen before; help.spec.ts tries it).
    await page.getByRole("link", { name: "Edit" }).first().click();
    await expect(page).toHaveURL(/\/clip\/\d+$/);
    const clipId = Number(page.url().split("/").pop());
    await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible({ timeout: 60_000 });
    await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 60_000 });
    await expect(page.getByRole("radio", { name: "Simple" })).toBeChecked();
    const original = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document as Doc;
    const pieces = page.getByRole("button", { name: /^Piece \d+,/ });
    await expect(pieces).toHaveCount(1);
    const saved = page.getByText("Saved", { exact: true });

    // Cut out a boring part: select words in Words and press Delete.
    await page.getByRole("button", { name: "Words", exact: true }).click();
    const words = page.getByRole("listbox", { name: "Words in this clip" }).getByRole("option");
    await words.nth(20).click();
    await words.nth(32).click({ modifiers: ["Shift"] });
    await page.keyboard.press("Delete");
    await expect(pieces).toHaveCount(2);
    await expect(page.getByRole("button", { name: "Bring back" })).toBeVisible();

    // Add a title, at the start, and say something in it. It shows on the preview straight away.
    await unfocus(page);
    await page.keyboard.press("Home");
    await page.getByRole("button", { name: "Text", exact: true }).click();
    await page.getByRole("button", { name: "Title", exact: true }).click();
    const wordsField = page.getByRole("textbox", { name: "Words" });
    await expect(wordsField).toHaveValue("Your title");
    await wordsField.fill("Wait for the end");
    await wordsField.press("Tab");
    await expect(saved).toBeVisible({ timeout: 20_000 });

    // Another caption style.
    await page.getByRole("button", { name: "Captions", exact: true }).click();
    await page.getByRole("radio", { name: "Karaoke" }).click();
    await expect(page.getByRole("radio", { name: "Karaoke" })).toBeChecked();

    // An emoji, dragged up on the preview to where a head would be.
    await page.getByRole("button", { name: "Stickers", exact: true }).click();
    await page.getByRole("searchbox", { name: "Search emoji" }).fill("joy");
    await page.getByRole("button", { name: "face with tears of joy" }).click();
    const down = page.getByRole("slider", { name: "Down" });
    await expect(down).toHaveValue("30");
    // Grab it where its selection box is, once the box holds still (the emoji pops in and the panels settle).
    const outline = page.locator("[data-preview-frame] div.border-amber").first(); // solid only while it shows at the playhead
    await expect(outline).toBeVisible();
    let held = "";
    await expect.poll(async () => { const b = JSON.stringify(await outline.boundingBox()); const same = b === held; held = b; return same; }, { intervals: [150] }).toBe(true);
    const frame = (await page.locator("[data-preview-frame]").boundingBox())!;
    const grab = (await outline.boundingBox())!;
    const [x0, y0] = [grab.x + grab.width / 2, grab.y + grab.height / 2];
    await page.mouse.move(x0, y0);
    await page.mouse.down();
    for (let i = 1; i <= 10; i++) await page.mouse.move(x0 - frame.width * 0.024 * i, y0 - frame.height * 0.015 * i);
    await page.mouse.up();
    await expect.poll(async () => Number(await down.inputValue())).toBeLessThan(20);
    const across = Number(await page.getByRole("slider", { name: "Across" }).inputValue());
    expect(across).toBeGreaterThan(40);
    expect(across).toBeLessThan(60);

    // My own music, quieter when people talk.
    await page.getByRole("button", { name: "Audio", exact: true }).click();
    await page.locator('#studio-drawer input[type="file"]').setInputFiles(join(MEDIA, "Drum Loop.mp3"));
    await expect(page.getByRole("switch", { name: "Make it quieter when people talk" })).toBeChecked({ timeout: 30_000 });

    // A warm look, on the whole clip.
    await page.getByRole("button", { name: "Look", exact: true }).click();
    await page.getByRole("radio", { name: "Warm" }).click();
    await page.getByRole("button", { name: "Use on every piece" }).click();
    await expect(saved).toBeVisible({ timeout: 20_000 });

    // A zoom on a funny moment: the second piece, a second in.
    await page.keyboard.press("Escape");
    await pieces.nth(1).click();
    await unfocus(page);
    await page.keyboard.press("ArrowDown"); // the next cut: the start of piece 2
    await page.keyboard.press("Shift+ArrowRight");
    await page.getByRole("button", { name: "Punch in at the playhead" }).click();
    await expect(page.getByText("A quick zoom in and back out.", { exact: false })).toBeVisible();
    await expect(saved).toBeVisible({ timeout: 20_000 });
    await expectAccessible(page, "Editor after the section 2 tasks");

    // Export.
    await page.getByRole("button", { name: "Export clip" }).click();
    const panel = page.getByRole("dialog", { name: "Export clip" });
    await panel.getByRole("button", { name: "Export clip" }).click();
    await expect(panel).toBeHidden();
    await expect(page.getByText("Exported", { exact: true }).first()).toBeVisible({ timeout: 400_000 });

    // What was made, as saved.
    const final = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document as Doc;
    const main = final.tracks.find((t: { main?: boolean }) => t.main);
    expect(main.items).toHaveLength(2);
    expect(main.items.every((p: { look?: { id: string } }) => p.look?.id === "warm")).toBe(true);
    const layers = final.tracks.filter((t: { kind: string }) => t.kind === "overlay").flatMap((t: { items: unknown[] }) => t.items);
    const title = layers.find((l: { type: string }) => l.type === "text");
    const emoji = layers.find((l: { type: string }) => l.type === "sticker");
    expect(title.text).toBe("Wait for the end");
    expect(final.tracks.find((t: { kind: string }) => t.kind === "captions").style.preset).toBe("karaoke");
    const music = final.tracks.filter((t: { kind: string }) => t.kind === "audio").flatMap((t: { items: unknown[] }) => t.items);
    expect(music).toHaveLength(1);
    const piece = main.items[1];
    const punch = (piece.effects ?? []).find((e: { id: string }) => e.id === "punch-in");
    expect(punch).toBeTruthy();
    expect(final.duration).toBeLessThan(original.duration - 1);

    // The export looks like the preview: with the title, the emoji, the captions and the look, and at the top of
    // the zoom.
    mkdirSync(OUT, { recursive: true });
    const versions = await (await request.get(`/api/clips/${clipId}/exports`)).json();
    const video = join(OUT, "export.mp4");
    writeFileSync(video, await (await request.get(versions[0].file_url)).body());
    const both = Math.max(title.start + 1, emoji.start + 0.6);
    const checks = [
      { name: "title-emoji", entry: "all", frame: frameOf(Math.min(both, title.start + title.duration - 0.3)), region: "full" as const },
      { name: "zoom", entry: "all", frame: frameOf(piece.start + punch.start + punch.params.length / 2), region: "full" as const },
    ];
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 2 });
    await ctx.addInitScript(() => localStorage.setItem("clipmaker-tour-done", "1"));
    const look = await ctx.newPage();
    const shots = await shoot(look, clipId, { name: "first-clip", doc: final, checks }, OUT);
    await ctx.close();
    const job = join(OUT, "job.json");
    writeFileSync(job, JSON.stringify({
      video, bg: "#2A2A2A", out_dir: join(OUT, "pairs"),
      checks: checks.map((c) => ({ name: c.name, frame: c.frame, region: c.region, preview: shots[c.name] })),
    }));
    const got: { ssim: number[]; colour: number[] } = JSON.parse(execFileSync("uv", ["run", "python", "-m", "tests.parity_compare", job], { cwd: ROOT, encoding: "utf-8" }));
    console.log(`Preview against export: ${checks.map((c, i) => `${c.name} ssim ${got.ssim[i].toFixed(4)} colour ${got.colour[i].toFixed(2)}`).join("; ")} (at ${FPS} fps)`);
    for (let i = 0; i < checks.length; i++) {
      expect(got.ssim[i], checks[i].name).toBeGreaterThanOrEqual(TEXT_THRESHOLD);
      expect(got.colour[i], checks[i].name).toBeLessThanOrEqual(COLOUR_LIMIT);
    }

    // Every change undoes, back to the clip as it was; and redoes, forward to what was exported.
    await page.bringToFront();
    const undo = page.getByRole("button", { name: "Undo", exact: true });
    const redo = page.getByRole("button", { name: "Redo", exact: true });
    for (let i = 0; i < 100 && (await undo.isEnabled()); i++) await undo.click();
    await expect(undo).toBeDisabled();
    await expect(saved).toBeVisible({ timeout: 20_000 });
    await expect.poll(async () => (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document).toEqual(original);
    for (let i = 0; i < 100 && (await redo.isEnabled()); i++) await redo.click();
    await expect(redo).toBeDisabled();
    await expect(saved).toBeVisible({ timeout: 20_000 });
    await expect.poll(async () => (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document).toEqual(final);
    expect(errors.filter((e) => !/status of 409|ERR_FAILED|net::/.test(e))).toEqual([]);
  } finally {
    await site.close();
  }
});
