// The main path: paste a link (or upload a file), get clips, download one, edit it and save.
import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { MEDIA, serveMedia, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test("paste a link, get clips and download one", async ({ page, request }) => {
  const errors = watchForErrors(page);
  const site = await serveMedia();
  try {
    await page.goto("/");
    await expect(page.getByText("Use videos you own or have permission to use.")).toBeVisible();
    await page.getByPlaceholder("Paste a video link").fill(site.url("talk.mp4"));
    await page.getByRole("button", { name: "Make clips" }).click();
    await expect(page).toHaveURL(/\/project\/\d+$/);
    await waitForClips(page);

    const download = page.getByRole("link", { name: "Download", exact: true }).first();
    const href = await download.getAttribute("href");
    const file = await request.get(href!);
    expect(file.status()).toBe(200);
    expect(file.headers()["content-type"]).toBe("video/mp4");
    expect((await file.body()).length).toBeGreaterThan(50_000);
    expect(errors).toEqual([]);
  } finally {
    await site.close();
  }
});

test("upload a file, edit a clip and save it", async ({ page, request }) => {
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);

  await page.getByRole("link", { name: "Edit" }).first().click();
  await expect(page).toHaveURL(/\/clip\/\d+$/);
  const clipId = Number(page.url().split("/").pop());
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  const before = await (await request.get(`/api/clips/${clipId}`)).json();

  // Trim: click the third word of the clip, which moves the start there.
  const start = page.getByRole("slider", { name: "Start of the clip" });
  const startBefore = Number(await start.getAttribute("aria-valuenow"));
  await page.locator("[role=tabpanel] p button.bg-accent\\/30").nth(2).click();
  await expect(start).not.toHaveAttribute("aria-valuenow", String(startBefore));
  // Undo puts it back, redo applies it again.
  await page.keyboard.press("Control+z");
  await expect(start).toHaveAttribute("aria-valuenow", String(startBefore));
  await page.keyboard.press("Control+Shift+z");
  await expect(start).not.toHaveAttribute("aria-valuenow", String(startBefore));
  // Nudge the end by a tenth of a second.
  const end = page.getByRole("slider", { name: "End of the clip" });
  const endBefore = Number(await end.getAttribute("aria-valuenow"));
  await page.getByRole("button", { name: "End 0.1 seconds later" }).click();
  await expect(end).toHaveAttribute("aria-valuenow", String(Math.round((endBefore + 0.1) * 10) / 10));

  // Captions: another style, and fix the spelling of the first word.
  await page.getByRole("tab", { name: "Captions" }).click();
  await page.getByRole("radio", { name: "Box" }).click();
  const firstWord = page.locator("[role=tabpanel] .leading-9 button").first();
  await firstWord.click();
  const field = page.getByRole("textbox", { name: /New spelling/ });
  await field.fill("Hello");
  await field.press("Enter");
  await expect(page.locator("[role=tabpanel] .leading-9 button").first()).toHaveText("Hello");

  // Framing: square, whole picture.
  await page.getByRole("tab", { name: "Framing" }).click();
  await page.getByRole("radio", { name: "Square (1:1)" }).click();
  await page.getByRole("radio", { name: /Whole picture/ }).click();

  // Changes are kept as a draft right away...
  await expect(page.getByText("Changes kept.", { exact: false })).toBeVisible();
  // ...and survive a reload.
  await page.reload();
  await expect(page.getByText("Your unsaved changes from last time are back.")).toBeVisible();
  await page.getByRole("button", { name: "Keep them" }).click();

  await page.getByRole("button", { name: "Save clip" }).click();
  await expect(page.getByText("Saved. The new version is ready.")).toBeVisible({ timeout: 120_000 });

  const after = await (await request.get(`/api/clips/${clipId}`)).json();
  expect(after.version).toBe(before.version + 1);
  expect(after.shape).toBe("1:1");
  expect(after.framing_mode).toBe("fit");
  expect(after.caption_style.preset).toBe("box");
  expect(Object.values(after.caption_words)).toContain("Hello");
  expect(after.start).toBeGreaterThan(before.start);
  expect(after.draft).toBeNull();
  const srt = await (await request.get(after.srt_url)).text();
  expect(srt).toContain("Hello");
  const video = await request.get(after.download_url);
  expect(video.status()).toBe(200);
  expect(errors).toEqual([]);
});
