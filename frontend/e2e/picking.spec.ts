// Section 6 of the third brief: smarter picking. Who is speaking (real voice models, talk.mp4 has several
// voices), "Why this clip", thumbs up and down, the teaser opening, swear words and the settings for all of them.
import { join } from "node:path";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

type Saved = { clean: { audio: string; stars: boolean } | null; tracks: { kind: string; items: { id: string }[]; style?: { speakerNames?: boolean } }[] };
const docOf = async (request: APIRequestContext, clipId: number): Promise<Saved> => (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;

test("speakers, why this clip, thumbs, a teaser and swear words", async ({ page, request }) => {
  test.setTimeout(600_000);
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const projectId = Number(page.url().split("/").pop());

  // Who is speaking: a chip for each voice, with how many clips they talk in; a voice can be named.
  const bar = page.getByRole("group", { name: "Only clips where this person speaks" });
  await expect(bar).toBeVisible({ timeout: 30_000 });
  const speakers = (await (await request.get(`/api/projects/${projectId}`)).json()).speakers as { id: number }[];
  expect(speakers.length).toBeGreaterThanOrEqual(2);
  await bar.getByRole("button", { name: "Rename Speaker 1" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("Alex");
  await page.getByRole("button", { name: "Save" }).click();
  const alex = bar.getByRole("button", { name: /^Alex/ });
  await expect(alex).toBeVisible();
  await page.screenshot({ path: "test-results/picking/results-speakers.png" });
  await alex.click();
  await expect(alex).toHaveAttribute("aria-pressed", "true");
  const shown = await page.getByRole("link", { name: "Edit" }).count();
  if (shown === 0) await expect(page.getByText(/No clip has much of Alex talking/)).toBeVisible();
  await page.screenshot({ path: "test-results/picking/results-only-alex.png" });
  await bar.getByRole("button", { name: "Everyone" }).click();
  await expectAccessible(page, "Results with speakers");

  // Why this clip: the score's parts in plain words, adding up to the total, with the words that earned them.
  await page.getByRole("button", { name: /^Why this clip: / }).first().click();
  const why = page.getByRole("dialog", { name: "Why this clip" });
  await expect(why).toBeVisible();
  const parts = why.getByRole("list", { name: "What the score is made of" }).getByRole("listitem");
  expect(await parts.count()).toBeGreaterThanOrEqual(3);
  await expect(why.getByRole("region", { name: "The clip's words" })).toBeVisible();
  await expectAccessible(page, "Why this clip");
  await page.screenshot({ path: "test-results/picking/why-this-clip.png" });
  await why.getByRole("button", { name: "Close" }).click();

  // Thumbs up: remembered, and written down for learning. (Earlier specs share this database and download and
  // edit clips too, so start from nothing learned.)
  expect((await request.post("/api/learning/reset")).ok()).toBe(true);
  const up = page.getByRole("button", { name: /^More like this: / }).first();
  await up.click();
  await expect(up).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(page.getByRole("button", { name: /^More like this: / }).first()).toHaveAttribute("aria-pressed", "true");
  expect((await (await request.get("/api/learning")).json()).decisions).toBe(1);

  // The editor: speaker names in the Words drawer and in the captions.
  const href = await page.getByRole("link", { name: "Edit" }).first().getAttribute("href");
  const clipId = Number(href!.split("/").pop());
  await page.goto(`/clip/${clipId}`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  const drawer = page.locator("#studio-drawer");
  await page.getByRole("button", { name: "Captions", exact: true }).click();
  const names = drawer.getByRole("switch", { name: "Speaker names" });
  if (await names.count()) {
    await names.click();
    await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
    await expect.poll(async () => (await docOf(request, clipId)).tracks.find((t) => t.kind === "captions")?.style?.speakerNames).toBe(true);
    await page.screenshot({ path: "test-results/picking/editor-speaker-names.png" });
  }

  // Teaser opening: suggested, listened to, and only added when asked.
  await page.getByRole("button", { name: "Smart", exact: true }).click();
  await drawer.getByRole("button", { name: "Suggest a teaser" }).click();
  const open = drawer.getByRole("button", { name: "Open with this" });
  await expect(open.or(drawer.getByText(/No short, complete line/))).toBeVisible({ timeout: 20_000 });
  const before = (await docOf(request, clipId)).tracks[0].items.length;
  if (await open.count()) {
    await page.screenshot({ path: "test-results/picking/editor-teaser-suggested.png" });
    await open.click();
    await expect(drawer.getByRole("button", { name: "Remove teaser" })).toBeVisible();
    await expect.poll(async () => (await docOf(request, clipId)).tracks[0].items.map((i) => i.id.startsWith("teaser")), { timeout: 20_000 })
      .toEqual([true, ...Array(before).fill(false)]);
    await page.screenshot({ path: "test-results/picking/editor-teaser-added.png" });
    await drawer.getByRole("button", { name: "Remove teaser" }).click();
    await expect.poll(async () => (await docOf(request, clipId)).tracks[0].items.length, { timeout: 20_000 }).toBe(before);
  }

  // Swear words: a word said in this clip goes on the list, then this clip bleeps it and stars it.
  const words = (await (await request.get(`/api/clips/${clipId}/timeline`)).json());
  const swears = await request.post(`/api/clips/${clipId}/timeline-swears`, { data: { document: words.document } });
  expect((await swears.json()).words).toEqual([]);
  const clip = (await (await request.get(`/api/clips/${clipId}`)).json()) as { start: number; end: number };
  const transcript = (await (await request.get(`/api/projects/${projectId}/words?start=${clip.start}&end=${clip.end}`)).json()) as { words: { text: string; start: number }[] };
  const said = transcript.words.find((w) => w.start > clip.start + 2 && w.start < clip.end - 2 && /^[A-Za-z]{5,}[.,!?]?$/.test(w.text))!;
  const word = said.text.replace(/[^A-Za-z]/g, "").toLowerCase();
  const settings = (await (await request.get("/api/clean-language")).json()) as { words: string[] };
  await request.put("/api/clean-language", { data: { ...settings, words: [...settings.words, word] } });
  try {
    await page.reload();
    await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
    await page.getByRole("button", { name: "Smart", exact: true }).click();
    await expect(drawer.getByText(/swear words? in this clip/)).toBeVisible({ timeout: 20_000 });
    await drawer.getByRole("radio", { name: "Bleep" }).click();
    await drawer.getByRole("switch", { name: "Star them in the captions" }).click();
    await expect.poll(async () => (await docOf(request, clipId)).clean, { timeout: 20_000 }).toEqual({ audio: "bleep", stars: true });
    await expect(drawer.getByText("This clip's own choice.")).toBeVisible();
    await expectAccessible(page, "Editor, swear words");
    await page.screenshot({ path: "test-results/picking/editor-swear-words.png" });
  } finally {
    await request.post("/api/clean-language/reset-words");
  }

  // Settings: the switches, the clean language choices and what was learned.
  await page.goto("/settings");
  await expect(page.getByRole("switch", { name: "Tell the speakers apart" })).toBeChecked();
  await expect(page.getByRole("switch", { name: "Learn from the clips I keep" })).toBeChecked();
  await expect(page.getByText(/1 of about 30 choices so far/)).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Swear words" })).toBeVisible();
  await page.getByRole("heading", { name: "Clean language" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: "test-results/picking/settings-clean-and-learning.png" });
  await page.getByRole("button", { name: "Reset what ClipMaker learned" }).click();
  await page.getByRole("dialog", { name: "Forget what ClipMaker learned?" }).getByRole("button", { name: "Forget" }).click();
  await expect(page.getByText("Nothing learned yet.")).toBeVisible();
  await expectAccessible(page, "Settings with clean language and learning");
  expect(errors).toEqual([]);
});
