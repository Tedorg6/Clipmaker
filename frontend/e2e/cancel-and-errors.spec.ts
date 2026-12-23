// Cancelling, carrying on, and the friendly messages people see when something is wrong.
import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { MEDIA, serveMedia, watchForErrors } from "./helpers";

test("cancel stops the work, and carrying on picks it up again", async ({ page, request }) => {
  await page.goto("/");
  await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "long.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 120_000 });
  const id = Number(page.url().split("/").pop());
  await expect(page.getByRole("button", { name: "Cancel" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("Stopped.", { exact: true })).toBeVisible({ timeout: 30_000 });
  let project = await (await request.get(`/api/projects/${id}`)).json();
  expect(project.status).toBe("cancelled");
  expect(project.job === null || ["cancelled", "done", "failed"].includes(project.job.status)).toBeTruthy();

  await page.getByRole("button", { name: "Carry on" }).click();
  await expect(page.getByRole("button", { name: "Cancel" })).toBeVisible({ timeout: 30_000 });
  project = await (await request.get(`/api/projects/${id}`)).json();
  expect(["queued", "working"]).toContain(project.status);
  // Leave nothing running for the next test.
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("Stopped.", { exact: true })).toBeVisible({ timeout: 30_000 });
});

test("friendly messages for links that don't work", async ({ page }) => {
  const errors = watchForErrors(page);
  const site = await serveMedia();
  try {
    await page.goto("/");
    const link = page.getByPlaceholder("Paste a video link");

    await link.fill("hello there");
    await page.getByRole("button", { name: "Make clips" }).click();
    await expect(page.getByText("That doesn't look like a video link.")).toBeVisible();

    await link.fill(site.url("page.html"));
    await page.getByRole("button", { name: "Make clips" }).click();
    await expect(page.getByText("I can't find a video at that link.")).toBeVisible({ timeout: 60_000 });

    await link.fill(site.url("missing.mp4"));
    await page.getByRole("button", { name: "Make clips" }).click();
    await expect(page.getByText("This video isn't public, so I can't open it.")).toBeVisible({ timeout: 60_000 });

    // Each message says what to do next.
    await expect(page.getByRole("alert").first()).toBeVisible();
    // Unexpected console errors would mean a broken screen (failed requests the app explains are fine).
    expect(errors.filter((e) => !/status of (4|5)\d\d/.test(e))).toEqual([]);
  } finally {
    await site.close();
  }
});

test("a file that isn't a video is turned away with a reason", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "not-a-video.mp4"));
  await expect(page.getByText("That file isn't a video I can read.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Try an mp4, mov, mkv or webm file.")).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
});

test("a clip that no longer exists shows a way back", async ({ page }) => {
  await page.goto("/clip/999999");
  await expect(page.getByText("This clip doesn't exist anymore.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to the library" })).toBeVisible();
});
