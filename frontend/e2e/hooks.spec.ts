// Section 5.2 of the third brief: hook titles. A setting starts every new clip with one, taken from the clip's
// own words; in the editor, three ideas (free here, made from the clip's strongest lines) go on the video in a click.
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

type Item = { type: string; text?: string; start: number; duration: number };
type Saved = { tracks: { kind: string; items: Item[] }[] };
const texts = (d: Saved) => d.tracks.filter((t) => t.kind === "overlay").flatMap((t) => t.items).filter((i) => i.type === "text");

test("new clips start with a hook from their own words, and the editor suggests three more", async ({ page, request }) => {
  test.setTimeout(300_000);
  const errors = watchForErrors(page);
  await page.goto("/settings");
  const setting = page.getByRole("switch", { name: "Start every new clip with a hook title" });
  await expect(setting).not.toBeChecked();
  await setting.click();
  await expect(page.getByText("Saved. New clips will start with a hook title.")).toBeVisible();
  try {
    await page.goto("/");
    await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
    await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
    await waitForClips(page);
    await waitForAllClips(page);
    const href = await page.getByRole("link", { name: "Edit" }).first().getAttribute("href");
    const clipId = Number(href!.split("/").pop());
    const projectId = Number(page.url().split("/").pop());

    // The hook is already there: an ordinary text layer over the first 3 seconds, in the clip's own words.
    const doc = async (): Promise<Saved> => (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
    const transcript = (await (await request.get(`/api/projects/${projectId}/transcript`)).json()) as { words: { text: string }[] };
    const said = new Set(transcript.words.map((w) => w.text.toLowerCase().replace(/[^\p{L}\p{N}']/gu, "")));
    const [hook] = texts(await doc());
    expect(hook.start).toBe(0);
    expect(hook.duration).toBeLessThanOrEqual(3);
    for (const w of hook.text!.split(/\s+/)) expect(said.has(w.toLowerCase().replace(/[^\p{L}\p{N}']/gu, "")) || w === "…").toBe(true);

    await page.goto(`/clip/${clipId}`);
    await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
    await expect(page.getByRole("button", { name: new RegExp(`^Text “${hook.text!.slice(0, 12)}`) })).toBeVisible();

    // Three more ideas, free: made from the clip's strongest lines.
    const drawer = page.locator("#studio-drawer");
    await page.getByRole("button", { name: "Smart", exact: true }).click();
    await drawer.getByRole("button", { name: "Suggest 3 hook titles" }).click();
    const ideas = drawer.getByRole("list", { name: "Hook title ideas" }).getByRole("listitem");
    await expect(ideas).toHaveCount(3);
    await expect(drawer.getByText("Made from this clip's own words.")).toBeVisible();
    await expectAccessible(page, "Editor, hook title ideas");
    // Picking another idea changes the hook's words; it doesn't stack a second hook on top.
    const idea = (await ideas.nth(1).locator("p").textContent())!;
    await ideas.nth(1).getByRole("button", { name: "Use this instead" }).click();
    await expect(ideas.nth(1).getByRole("button", { name: "On the video" })).toBeDisabled();
    await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
    await expect.poll(async () => texts(await doc()).map((t) => t.text)).toEqual([idea]);
    await page.screenshot({ path: "test-results/hooks/editor-hook-ideas.png" });
    expect(errors).toEqual([]);
  } finally {
    await request.put("/api/settings", { data: { hook_new_clips: false } });
  }
});
