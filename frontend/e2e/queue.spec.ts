// Section 5.1 and 4.3 of the third brief: several links at once, several files at once, a queue you can reorder,
// pause and clear, that is still there after a reload, and a watch folder that feeds it.
import { copyFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { expectAccessible, expectFitsWidth, MEDIA, serveMedia, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1280, height: 900 } });

async function order(items: Locator): Promise<string[]> {
  const out: string[] = [];
  for (let i = 0; i < (await items.count()); i++) out.push((await items.nth(i).getByRole("link").first().getAttribute("href")) ?? "");
  return out;
}

async function clearQueue(page: Page) {
  const q = (await (await page.request.get("/api/queue")).json()) as { items: { project_id: number }[] };
  for (const it of q.items) await page.request.delete(`/api/queue/${it.project_id}`);
}

test("several links and files go into a queue you can reorder, pause and clear; a watch folder adds to it", async ({ page }) => {
  test.setTimeout(600_000);
  const errors = watchForErrors(page);
  const site = await serveMedia();
  const watched = mkdtempSync(join(tmpdir(), "clipmaker-watch-"));
  try {
    await page.goto("/");
    const box = page.getByPlaceholder("Paste a video link");
    await box.fill([`${site.url("talk.mp4")}?n=1`, `${site.url("talk.mp4")}?n=2`, "", `${site.url("talk.mp4")}?n=3`, "ftp://example.com/video.mp4"].join("\n"));
    await expect(page.getByText("4 links. They go into the queue")).toBeVisible();
    await page.getByRole("button", { name: "Add 4 videos" }).click();
    await expect(page.getByText("Added 3 videos to the queue.")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByText("One link wasn't added. It's still in the box, to fix or remove.")).toBeVisible();
    await expect(box).toHaveValue("ftp://example.com/video.mp4");
    await expect(page.getByRole("button", { name: "Make clips" })).toBeVisible();

    // One at a time: the first is being made, the others wait their turn.
    const queue = page.getByRole("region", { name: "Queue" });
    const items = queue.getByRole("listitem");
    await expect(items).toHaveCount(3);
    await expect(items.nth(1)).toContainText("Waiting · 1st in line");
    await expect(items.nth(2)).toContainText("Waiting · 2nd in line");
    await expect(items.nth(0)).toContainText(/\d+%/, { timeout: 60_000 });
    await expect(items.nth(0).getByRole("progressbar")).toBeVisible();
    await expectAccessible(page, "Home with a queue");
    await page.screenshot({ path: "test-results/queue/home-queue.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectFitsWidth(page, "Home with a queue, on a phone");
    await queue.scrollIntoViewIfNeeded();
    await page.screenshot({ path: "test-results/queue/home-queue-phone.png" });
    await page.setViewportSize({ width: 1280, height: 900 });

    // Move the last one up, pause the one now second, and the order and the pause survive a reload.
    const [working, second, third] = await order(items);
    await items.nth(2).getByRole("button", { name: /^Move .* up$/ }).click();
    await expect.poll(() => order(items)).toEqual([working, third, second]);
    await items.nth(2).getByRole("button", { name: /^Pause / }).click();
    await expect(items.nth(2)).toContainText("Paused");
    await page.reload();
    await expect.poll(() => order(items)).toEqual([working, third, second]);
    await expect(items.nth(2)).toContainText("Paused");

    // A paused video's own page says so and can resume it.
    await items.nth(2).getByRole("link").first().click();
    await expect(page.getByText("Paused.", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Resume" }).click();
    await expect(page.getByText("Waiting for the video before this one")).toBeVisible();
    await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
    await page.goto("/");

    // Remove one that hasn't started: it's gone, project and all.
    await expect(items).toHaveCount(3);
    await items.nth(1).getByRole("button", { name: /from the queue$/ }).click();
    await expect(page.getByText("Removed from the queue.")).toBeVisible();
    await expect(items).toHaveCount(2);
    expect((await page.request.get(third.replace("/project/", "/api/projects/"))).status()).toBe(404);

    // Several files at once: the videos upload one after another and join the queue; anything else is left out.
    await page.getByLabel("Choose video files").setInputFiles([join(MEDIA, "talk.mp4"), join(MEDIA, "page.html"), join(MEDIA, "long.mp4")]);
    await expect(page.getByText("One file isn't a video I can read, so I left it out.")).toBeVisible();
    await expect(items).toHaveCount(4, { timeout: 60_000 });
    await expect(queue.getByText(/Uploading|Waiting to upload/)).toHaveCount(0, { timeout: 60_000 });

    // The watch folder: choose it in Settings, put a video in it, and it joins the queue once it has stopped changing.
    await page.goto("/settings#watch-folder");
    await expect(page.getByRole("heading", { name: "Watch folder" })).toBeInViewport();
    await page.getByLabel("Folder to watch").fill(join(MEDIA, "..")); // inside ClipMaker's own data: refused
    await page.getByRole("button", { name: "Save", exact: true }).first().click();
    await expect(page.getByText(/ClipMaker's own/)).toBeVisible();
    await page.getByLabel("Folder to watch").fill(watched);
    await page.getByRole("button", { name: "Save", exact: true }).first().click();
    await expect(page.getByText("Watching the folder. Videos already in it are left alone.")).toBeVisible();
    await expect(page.getByText(/^Watching\. A video you put in this folder/)).toBeVisible();
    copyFileSync(join(MEDIA, "talk.mp4"), join(watched, "From my camera.mp4"));
    const found = page.getByRole("listitem").filter({ hasText: "From my camera.mp4" });
    await expect(found).toContainText("Added to the queue", { timeout: 90_000 });
    await expectAccessible(page, "Settings, watch folder");
    await page.getByRole("heading", { name: "Watch folder" }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: "test-results/queue/settings-watch-folder.png" });
    await page.goto("/");
    await expect(queue.getByText("From the watch folder")).toBeVisible();
    await expect(items).toHaveCount(5);

    await page.goto("/settings#watch-folder");
    await page.getByRole("button", { name: "Stop watching" }).click();
    await expect(page.getByText("Stopped watching the folder.")).toBeVisible();
    // The one refused folder above is the only request that may fail.
    expect(errors).toEqual([expect.stringMatching(/^Failed to load resource: the server responded with a status of 400 \(Bad Request\) \(http:\/\/[^)]+\/api\/watch-folder\)$/)]);
  } finally {
    await clearQueue(page);
    await site.close();
    rmSync(watched, { recursive: true, force: true });
  }
});
