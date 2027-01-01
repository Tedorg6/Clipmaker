// The Library: search, rename, delete (which says how much space it frees), and the disk use panel.
// Uses a video an earlier test left behind, or makes one when it runs on its own.
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { expectAccessible, MEDIA, waitForAllClips } from "./helpers";

test("search, rename and delete a video", async ({ page, request }) => {
  test.setTimeout(300_000);
  let projects = await (await request.get("/api/projects")).json();
  if (projects.length === 0) {
    await page.goto("/");
    await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
    await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
    await waitForAllClips(page);
    projects = await (await request.get("/api/projects")).json();
  }
  expect(projects.length).toBeGreaterThan(0);
  const target = projects[0];

  await page.goto("/library");
  await expect(page.getByText(/ClipMaker uses .+ of disk space/)).toBeVisible();
  await expectAccessible(page, "Library");

  const search = page.getByRole("searchbox", { name: "Search your videos" });
  await search.fill("no video is called this");
  await expect(page.getByRole("heading", { name: "Nothing matches that search." })).toBeVisible();
  await search.fill(target.title.slice(0, 4));
  await expect(page.getByRole("link", { name: target.title }).first()).toBeVisible();
  await search.fill("");

  // Its own row (other videos can have the same title: several tests upload talk.mp4).
  const row = page.getByRole("listitem").filter({ has: page.locator(`a[href="/project/${target.id}"]`) });
  await row.getByRole("button", { name: `Rename “${target.title}”` }).click();
  const field = page.getByRole("textbox", { name: "New name" });
  await field.fill("Renamed in the browser test");
  await field.press("Enter");
  await expect(page.getByRole("link", { name: "Renamed in the browser test" })).toBeVisible();
  expect((await (await request.get(`/api/projects/${target.id}`)).json()).title).toBe("Renamed in the browser test");

  await page.getByRole("button", { name: "Delete “Renamed in the browser test”" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete this video and its clips?" });
  await expect(dialog).toContainText(/This frees \d+(\.\d+)? (KB|MB|GB)/);
  await expectAccessible(page, "Delete dialog");
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText(/Deleted\. Freed/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Renamed in the browser test" })).toHaveCount(0);
  expect((await request.get(`/api/projects/${target.id}`)).status()).toBe(404);
});
