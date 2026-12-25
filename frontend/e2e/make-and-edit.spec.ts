// The main path: paste a link (or upload a file), get clips, download one, edit it and save.
import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { expectAccessible, expectFitsWidth, MEDIA, serveMedia, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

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
    await waitForAllClips(page);
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await page.waitForTimeout(500); // let the colors finish fading to the new theme
      await expectAccessible(page, `Results (${scheme})`);
    }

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

test("upload a file and edit a clip in the editor", async ({ page, request }) => {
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
  const pieces = page.getByRole("button", { name: /^Piece \d+,/ });
  await expect(pieces).toHaveCount(1);
  const saved = page.getByText("Saved", { exact: true });
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.waitForTimeout(400);
    await expectAccessible(page, `Editor (${scheme})`);
  }

  // Split three seconds in. Undo joins the pieces again, redo splits again.
  for (let i = 0; i < 3; i++) await page.keyboard.press("Shift+ArrowRight");
  await page.keyboard.press("s");
  await expect(pieces).toHaveCount(2);
  await page.keyboard.press("Control+z");
  await expect(pieces).toHaveCount(1);
  await page.keyboard.press("Control+Shift+z");
  await expect(pieces).toHaveCount(2);
  await expect(page.getByRole("heading", { name: "Piece 2 of 2" })).toBeVisible();

  // The keyboard alone: focus the first piece and trim its end by one frame.
  await pieces.first().focus();
  const end = page.getByRole("slider", { name: "End of the piece" }).first();
  const endBefore = Number(await end.getAttribute("aria-valuenow"));
  await page.keyboard.press("Alt+ArrowLeft");
  await expect(end).toHaveAttribute("aria-valuenow", String(Math.round((endBefore - 1 / 30) * 30) / 30));
  await expect(page.getByText(/^Piece 1 of 2 selected, from /)).toBeAttached();
  await expectAccessible(page, "Editor, a piece selected");

  // A crossfade between the pieces.
  await page.getByRole("button", { name: "Add a transition between pieces 1 and 2" }).click();
  await page.getByRole("menuitemradio", { name: "Crossfade" }).click();
  await expect(page.getByRole("button", { name: "Crossfade between pieces 1 and 2. Change it" })).toBeVisible();

  // Captions: another style, and fix the spelling of the first word.
  await page.getByRole("button", { name: "Captions", exact: true }).click();
  await page.getByRole("radio", { name: "Box" }).click();
  const words = page.getByRole("group", { name: "Words in this clip" });
  await words.getByRole("button").first().click();
  const field = page.getByRole("textbox", { name: /New spelling/ });
  await field.fill("Hello");
  await field.press("Enter");
  await expect(words.getByRole("button").first()).toHaveText("Hello");
  await expectAccessible(page, "Editor, captions");

  // Layout: square, and the first piece shows the whole picture.
  await page.getByRole("button", { name: "Layout", exact: true }).click();
  await page.getByRole("radio", { name: "Square 1:1" }).click();
  await pieces.first().click();
  await page.getByRole("radio", { name: "Whole picture" }).click();
  await expect(saved).toBeVisible();

  // The list of changes goes back to any step.
  await page.getByRole("button", { name: "History", exact: true }).click();
  await expect(page.getByText("Framing: Whole picture", { exact: false })).toBeVisible();
  await expectAccessible(page, "Editor, history");

  // Changes that couldn't be saved (the computer lost its power, say) come back next time.
  const context = page.context();
  await context.setOffline(true);
  await page.getByRole("button", { name: "Captions", exact: true }).click();
  await page.getByRole("radio", { name: "Box" }).click(); // already chosen: no change, no step
  await page.getByRole("switch", { name: "Capital letters" }).click();
  await expect(page.getByText("Trying again", { exact: false })).toBeVisible({ timeout: 10_000 });
  await page.close();
  await context.setOffline(false);
  const next = await context.newPage();
  const errorsNext = watchForErrors(next);
  await next.goto(`/clip/${clipId}`);
  await expect(next.getByText("Changes that weren't saved last time are back.")).toBeVisible();
  await expect(next.getByRole("switch", { name: "Capital letters" })).toBeHidden(); // the clip's settings show, not the captions
  await next.getByRole("button", { name: "Keep them" }).click();
  const savedNext = next.getByText("Saved", { exact: true });
  await expect(savedNext).toBeVisible({ timeout: 20_000 });

  // Another window saves first: the editor asks which version to keep.
  const now = await (await request.get(`/api/clips/${clipId}/timeline`)).json();
  expect(now.document.tracks.find((t: { kind: string }) => t.kind === "captions").style.uppercase).toBe(true);
  expect((await request.put(`/api/clips/${clipId}/timeline`, { data: { version: now.version, document: now.document } })).status()).toBe(200);
  await next.getByRole("button", { name: "Captions", exact: true }).click();
  await next.getByRole("switch", { name: "Capital letters" }).click();
  const dialog = next.getByRole("dialog", { name: "This clip changed in another window." });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Keep my version" }).click();
  await expect(savedNext).toBeVisible();

  await next.getByRole("button", { name: "Export clip" }).click();
  await expect(next.getByText("Exported. The clip is ready to download.")).toBeVisible({ timeout: 180_000 });

  const after = await (await request.get(`/api/clips/${clipId}`)).json();
  expect(after.version).toBe(before.version + 1);
  expect(after.shape).toBe("1:1");
  expect(after.caption_style.preset).toBe("box");
  expect(after.caption_style.uppercase).toBe(false);
  expect(Object.values(after.caption_words)).toContain("Hello");
  const timeline = await (await request.get(`/api/clips/${clipId}/timeline`)).json();
  const items = timeline.document.tracks[0].items;
  expect(items).toHaveLength(2);
  expect(items[0].layout.mode).toBe("fit");
  expect(items[0].transitionOut.id).toBe("crossfade");
  const srt = await (await request.get(after.srt_url)).text();
  expect(srt).toContain("Hello");
  const video = await request.get(after.download_url);
  expect(video.status()).toBe(200);
  expect(errors.filter((e) => !/status of 409|ERR_FAILED|net::/.test(e))).toEqual([]);
  expect(errorsNext.filter((e) => !/status of 409|ERR_FAILED|net::/.test(e))).toEqual([]);
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test("the editor fits and keeps the title whole", async ({ page, request }) => {
    const projects = await (await request.get("/api/projects")).json();
    const done = projects.find((p: { status: string }) => p.status === "done");
    test.skip(!done, "Uses the clips made by the tests above: run the whole file.");
    const detail = await (await request.get(`/api/projects/${done.id}`)).json();
    await page.goto(`/clip/${detail.clips[0].id}`);
    await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
    await expectFitsWidth(page, "Editor on a phone");
    await expectAccessible(page, "Editor on a phone");
    await page.getByRole("button", { name: /Change the title$/ }).click();
    const title = page.getByRole("textbox", { name: "Title" });
    await title.fill("A long clip title that would never fit on one line of a phone screen");
    const box = await title.boundingBox();
    expect(box!.height, "a long title wraps instead of being cut off").toBeGreaterThan(50);
    await page.goto(`/project/${done.id}`);
    await expectFitsWidth(page, "Results on a phone");
  });
});

test("freeing up space keeps the clips, and the editor says why it can't export them", async ({ page, request }) => {
  await page.goto("/library");
  await page.getByRole("button", { name: "Free up space" }).click();
  const dialog = page.getByRole("dialog", { name: "Free up space?" });
  await expect(dialog).toContainText("Your clips stay");
  await dialog.getByRole("button", { name: /^Free up/ }).click();
  await expect(page.getByText(/Freed .+\./)).toBeVisible();
  await expect(page.getByRole("button", { name: "Free up space" })).toBeDisabled();

  const projects = await (await request.get("/api/projects")).json();
  const done = projects.find((p: { status: string }) => p.status === "done");
  test.skip(!done, "Uses the clips made by the tests above: run the whole file.");
  const detail = await (await request.get(`/api/projects/${done.id}`)).json();
  expect(detail.has_source).toBe(false);
  const clip = detail.clips[0];
  expect((await request.get(clip.download_url)).status()).toBe(200);
  await page.goto(`/clip/${clip.id}`);
  await expect(page.getByText("The original video was deleted to save space")).toBeVisible();
  await expect(page.getByRole("button", { name: "Export clip" })).toBeDisabled();
});
