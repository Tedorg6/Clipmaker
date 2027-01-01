// Milestone 12 in the browser: Ctrl+E opens the export panel; an export runs in the background while editing
// goes on, the top bar shows it, it lands with "Exported", and it's kept as a version. The quick preview plays
// five seconds made by the real export. A template is saved and Apply to all shows three clips first. The brand
// kit's colors come first in a color picker, and Export all queues every clip.
import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test("export panel, queue, versions, quick preview, templates, Apply to all and Export all", async ({ page, request }) => {
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  const projectId = Number(page.url().split("/").pop());
  await waitForClips(page);
  await waitForAllClips(page);
  await page.getByRole("link", { name: "Edit" }).first().click();
  await expect(page).toHaveURL(/\/clip\/\d+$/);
  const clipId = Number(page.url().split("/").pop());
  // Ready: the preview can play (checking only that "Loading the preview" is gone can pass before it first shows).
  await expect(page.getByRole("button", { name: "Play", exact: true })).toBeEnabled({ timeout: 60_000 });
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  const before = await (await request.get(`/api/clips/${clipId}`)).json();

  // Ctrl+E: the panel, with the size, frame rate and quality, and a guess at the time and size.
  await expect(page.getByRole("button", { name: "Export clip" })).toBeEnabled();
  await page.keyboard.press("Control+e");
  const panel = page.getByRole("dialog", { name: "Export clip" });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("radio", { name: /^TikTok, Reels and Shorts/ })).toBeChecked(); // the clip's own shape
  await panel.getByRole("radio", { name: /^Square 1080/ }).click();
  await expect(panel.getByText("The clip is a different shape.", { exact: false })).toBeVisible();
  await panel.getByRole("radio", { name: "Draft" }).click();
  await expect(panel.getByText(/to export, about [\d.]+ (KB|MB)/)).toBeVisible();
  await expect(panel.getByText("720 × 720 at", { exact: false })).toBeVisible();
  await expectAccessible(page, "Export panel");
  await panel.getByRole("button", { name: "Export clip" }).click();
  await expect(panel).toBeHidden();

  // Editing goes on while it exports; the top bar shows it, and it lands with "Exported".
  await expect(page.getByRole("button", { name: /^Exporting/ })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Captions", exact: true }).click();
  await page.getByRole("switch", { name: "Capital letters" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Exported", { exact: true }).first()).toBeVisible({ timeout: 180_000 });
  const versions = await (await request.get(`/api/clips/${clipId}/exports`)).json();
  expect(versions).toHaveLength(1);
  expect([versions[0].width, versions[0].height, versions[0].quality, versions[0].current]).toEqual([720, 720, "draft", true]);
  const after = await (await request.get(`/api/clips/${clipId}`)).json();
  expect(after.version).toBe(before.version + 1);

  // The version is in the panel, to download.
  await page.keyboard.press("Control+e");
  await panel.getByRole("tab", { name: "Versions (1)" }).click();
  await expect(panel.getByText(/^Version 1\b/)).toBeVisible();
  await expect(panel.getByText("On the clips page")).toBeVisible();
  await expect(panel.getByRole("link", { name: /Download/ }).first()).toHaveAttribute("href", /\/api\/exports\/\d+\/download/);
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();

  // Quick preview: five seconds from the playhead, made by the export.
  await page.getByRole("button", { name: /^Quick preview/ }).click();
  const quick = page.getByRole("dialog", { name: "Quick preview" });
  await expect(quick).toBeVisible();
  await expect(quick.locator("video")).toHaveAttribute("src", /preview-\d+\.mp4/, { timeout: 120_000 });
  await expectAccessible(page, "Quick preview");
  await quick.getByRole("button", { name: /Close/ }).click();

  // A template from this clip's style, then Apply to all with a look at the other clips first.
  await page.getByRole("button", { name: "Templates", exact: true }).click();
  await page.getByRole("button", { name: "Save this clip as a template" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("My talk style");
  await page.getByRole("button", { name: "Save template" }).click();
  await expect(page.getByText("My talk style", { exact: true })).toBeVisible();
  const templates = await (await request.get("/api/templates")).json();
  expect(templates.map((t: { name: string }) => t.name)).toEqual(["My talk style"]);

  await page.getByRole("button", { name: "Apply to all clips…" }).click();
  const apply = page.getByRole("dialog", { name: "Apply to all clips" });
  await expect(apply.getByRole("checkbox", { name: "Caption style" })).toBeChecked();
  await apply.getByRole("button", { name: "Show three clips first" }).click();
  await expect(apply.getByRole("img", { name: /with the change$/ }).first()).toBeVisible({ timeout: 120_000 });
  await expectAccessible(page, "Apply to all");
  await apply.getByRole("button", { name: /^Apply to \d+ clips?$/ }).click();
  await expect(apply).toBeHidden();
  const others = (await (await request.get(`/api/projects/${projectId}`)).json()).clips.filter((c: { id: number }) => c.id !== clipId);
  const upper = async (id: number) =>
    (await (await request.get(`/api/clips/${id}/timeline`)).json()).document.tracks.find((tr: { kind: string }) => tr.kind === "captions").style.uppercase;
  for (const c of others) expect(await upper(c.id)).toBe(false);
  // One Undo puts every clip back.
  await page.getByRole("button", { name: "Undo", exact: true }).last().click();
  await expect(page.getByText("The clips are back the way they were.")).toBeVisible({ timeout: 20_000 });
  for (const c of others) expect(await upper(c.id)).toBe(true);

  // The brand kit: a color added in Settings comes first in the editor's color pickers.
  await page.goto("/settings");
  await page.getByRole("textbox", { name: "New color, as a hex code" }).fill("#FF5A1F");
  await page.getByRole("button", { name: "Add color" }).click();
  await expect(page.getByText("#FF5A1F", { exact: true }).first()).toBeVisible();
  await page.goto(`/clip/${clipId}`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.getByRole("button", { name: "Captions", exact: true }).click();
  await expect(page.getByRole("radio", { name: /^My color 1/ }).first()).toBeVisible();

  // Export all, from the clips page: every clip goes in the queue.
  await page.goto(`/project/${projectId}`);
  await page.getByRole("button", { name: "Export all" }).click();
  const all = page.getByRole("dialog", { name: /^Export all \d+ clips$/ });
  await all.getByRole("radio", { name: "Draft" }).click();
  await all.getByRole("button", { name: "Export all clips" }).click();
  await expect(all).toBeHidden();
  const queue = await (await request.get("/api/exports")).json();
  expect(queue.filter((e: { status: string }) => e.status === "queued" || e.status === "running").length).toBeGreaterThanOrEqual(2);
  for (const e of queue) if (e.status === "queued" || e.status === "running") await request.post(`/api/exports/${e.id}/cancel`);
  await request.put("/api/brand-kit", { data: { colors: [], fonts: [] } });
  expect(errors.filter((e) => !/ERR_FAILED|net::|status of 409/.test(e))).toEqual([]);
});
