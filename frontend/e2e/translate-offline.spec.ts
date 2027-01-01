// The real offline translation of brief section 5.5, end to end: download Argos's English to French model from the
// captions panel (about 90 MB from argos-net.com), translate offline, and see the model's license named. It needs
// the internet, so it runs only when asked: CLIPMAKER_REAL_DOWNLOADS=1 npx playwright test e2e/translate-offline.spec.ts
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });
test.skip(!process.env.CLIPMAKER_REAL_DOWNLOADS, "downloads a translation model; set CLIPMAKER_REAL_DOWNLOADS=1");

test("download the French model, translate offline, and see its license", async ({ page, request }) => {
  test.setTimeout(600_000);
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const href = await page.getByRole("link", { name: "Edit" }).first().getAttribute("href");
  const clipId = Number(href!.split("/").pop());
  await page.goto(`/clip/${clipId}`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.getByRole("button", { name: "Captions", exact: true }).click();
  const section = page.locator("section").filter({ has: page.getByRole("heading", { name: "Second language" }) });
  await section.scrollIntoViewIfNeeded();
  await section.getByLabel("Translate into").selectOption("fr");
  await expect(section.getByRole("button", { name: "Translate offline" })).toHaveCount(0);

  await section.getByRole("button", { name: "Download the French model" }).click();
  await expect(section.getByRole("progressbar", { name: "Downloading the French model" })).toBeVisible();
  await page.screenshot({ path: "test-results/translate-offline/downloading.png" });
  await expect(page.getByText("The French model is ready.")).toBeVisible({ timeout: 480_000 });
  await expect(section.getByText(/The French model is under CC BY 4\.0/)).toBeVisible();
  await section.getByText("Read what the model says about itself").click();
  await expect(section.getByText(/OPUS-MT/).first()).toBeVisible();

  await section.getByRole("button", { name: "Translate offline" }).click();
  await expect(section.getByText("French · Translated offline")).toBeVisible({ timeout: 60_000 });
  const lines = await section.getByRole("list", { name: "Translated lines" }).getByRole("textbox").evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
  expect(lines.length).toBeGreaterThan(2);
  expect(lines.every((l) => l.trim().length > 0)).toBe(true);
  const doc = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
  await expect.poll(async () => (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document.tracks.find((t: { kind: string }) => t.kind === "captions").translation?.source, { timeout: 20_000 }).toBe("offline");
  expect(doc).toBeTruthy();
  await expectAccessible(page, "Editor, offline translation");
  await page.screenshot({ path: "test-results/translate-offline/translated.png" });
  console.log(JSON.stringify(lines.slice(0, 6)));
  expect(errors).toEqual([]);
});
