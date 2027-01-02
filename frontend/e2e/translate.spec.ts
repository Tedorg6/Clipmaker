// Section 5.5 of the third brief: a second caption language. In the editor's captions panel: choose a language,
// type it yourself (the AI and offline models are covered by the Python tests; neither needs the network here),
// edit a line, see it on the preview where the export draws it, move it, hide it (still in the .srt), and Undo.
// Settings shows the monthly AI budget (section 17).
import { join } from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

type Tr = { lang: string; onScreen: boolean; position: string; source: string; lines: { first: number; last: number; source: string; text: string }[] };

async function saved(request: APIRequestContext, clipId: number): Promise<Tr | null> {
  const doc = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
  return doc.tracks.find((t: { kind: string }) => t.kind === "captions")?.translation ?? null;
}

/** How much is drawn on the preview's layers canvas (mean alpha) in its top or bottom band. */
async function band(page: Page, where: "top" | "bottom"): Promise<number[]> {
  return page.evaluate((where) => {
    const c = document.querySelector('canvas[data-layer="overlays"]') as HTMLCanvasElement;
    const g = c.getContext("2d")!;
    const y0 = Math.round(c.height * (where === "top" ? 0.18 : 0.68));
    const d = g.getImageData(0, y0, c.width, Math.round(c.height * 0.14)).data;
    let alpha = 0;
    for (let i = 3; i < d.length; i += 4) alpha += d[i];
    return [alpha / (d.length / 4)];
  }, where);
}

test("a second caption language: typed, edited, on the preview, moved, hidden, in the .srt, and undone", async ({ page, request }) => {
  test.setTimeout(420_000);
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const href = await page.getByRole("link", { name: "Edit" }).first().getAttribute("href");
  const clipId = Number(href!.split("/").pop());
  await page.goto(`/clip/${clipId}?test-hooks`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.getByRole("button", { name: "Captions", exact: true }).click();

  const section = page.locator("section").filter({ has: page.getByRole("heading", { name: "Second language" }) });
  await section.scrollIntoViewIfNeeded();
  await expect(section.getByText(/spoken in English now/)).toBeVisible();
  // Free mode: no AI button; the offline route says what it needs (a model to download, or none).
  await expect(section.getByRole("button", { name: "Translate with AI" })).toHaveCount(0);
  await expect(section.getByText("AI mode is off in Settings")).toBeVisible();
  await section.getByLabel("Translate into").selectOption("fr");
  await section.getByRole("button", { name: "Type it myself" }).click();

  const lines = section.getByRole("list", { name: "Translated lines" });
  await expect(lines).toBeVisible();
  const inputs = lines.getByRole("textbox");
  const n = await inputs.count();
  expect(n).toBeGreaterThan(2);
  await expect(section.getByText("French · Typed by you")).toBeVisible();
  await expect(section.getByText(/ask someone who speaks the language/i)).toBeVisible();
  for (let i = 0; i < n; i++) await inputs.nth(i).fill(`Ligne ${i + 1} en français`);
  await inputs.nth(n - 1).blur();
  await expect.poll(async () => (await saved(request, clipId))?.lines.filter((l) => l.text).length, { timeout: 20_000 }).toBe(n);
  const tr = (await saved(request, clipId))!;
  expect(tr.lang).toBe("fr");
  expect(tr.onScreen).toBe(true);
  expect(tr.position).toBe("top");
  expect(tr.lines[0].source.length).toBeGreaterThan(0);
  await expectAccessible(page, "Editor, captions panel with a second language");

  // On the preview, at the first line's time: something is drawn in the top band.
  const layers = (await (await request.post(`/api/clips/${clipId}/timeline-translation`, { data: { document: (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document } })).json()).items;
  expect(layers.length).toBe(n);
  const at = layers[1].start + layers[1].duration / 2;
  await page.evaluate((t) => (window as unknown as { __studio: { seek(t: number): void } }).__studio.seek(t), at);
  await expect.poll(async () => (await band(page, "top"))[0], { timeout: 10_000 }).toBeGreaterThan(8);
  await page.screenshot({ path: "test-results/translate/editor.png" });

  // Moved to the bottom: the top band empties.
  await section.getByRole("radio", { name: "Bottom" }).click();
  await expect.poll(async () => (await saved(request, clipId))?.position, { timeout: 20_000 }).toBe("bottom");
  await expect.poll(async () => (await band(page, "bottom"))[0], { timeout: 10_000 }).toBeGreaterThan(8);

  // Hidden from the video: nothing drawn, but the .srt still has every line.
  await section.getByRole("switch", { name: "Show it on the video" }).click();
  await expect.poll(async () => (await saved(request, clipId))?.onScreen, { timeout: 20_000 }).toBe(false);
  await expect.poll(async () => (await band(page, "bottom"))[0], { timeout: 10_000 }).toBeLessThan(2);
  const srt = await request.get(`/api/clips/${clipId}/translation.srt`);
  expect(srt.status()).toBe(200);
  const text = await srt.text();
  expect(text).toContain("Ligne 1 en français");
  expect(text).toMatch(/^1\n00:00:\d\d,\d{3} --> /);
  const link = section.getByRole("link", { name: "Download the fr .srt" });
  await expect(link).toHaveAttribute("href", `/api/clips/${clipId}/translation.srt`);

  // Removed, then Undo brings it all back.
  await section.getByRole("button", { name: "Remove the translation" }).click();
  await expect.poll(async () => await saved(request, clipId), { timeout: 20_000 }).toBeNull();
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press("Control+z");
  await expect.poll(async () => (await saved(request, clipId))?.lines.length, { timeout: 20_000 }).toBe(n);

  // On a phone the panel fits.
  await page.setViewportSize({ width: 390, height: 844 });
  await expectFitsWidth(page, "The editor on a phone");
  expect(errors).toEqual([]);
});

test("Settings shows the monthly AI budget in AI mode", async ({ page, request }) => {
  await request.put("/api/settings", { data: { picking_mode: "ai", ai_cost_confirmed: true } });
  try {
    await page.goto("/settings");
    const input = page.getByLabel("Monthly AI budget");
    await expect(input).toHaveValue("5");
    await expect(page.getByText(/\$0\.00 of \$5\.00 used in/)).toBeVisible();
    await expect(page.getByRole("progressbar", { name: "AI spending this month" })).toBeVisible();
    await input.fill("7.5");
    await page.getByRole("button", { name: "Save budget" }).click();
    await expect(page.getByText("Saved. The AI budget is $7.50 a month.")).toBeVisible();
    expect((await (await request.get("/api/budget")).json()).cap).toBe(7.5);
    await expectAccessible(page, "Settings, AI budget");
    await page.getByLabel("Monthly AI budget").scrollIntoViewIfNeeded();
    await page.screenshot({ path: "test-results/translate/budget.png" });
  } finally {
    await request.put("/api/settings", { data: { picking_mode: "free", ai_budget: 5 } });
  }
});
