// Milestone 14: each section 5.6 tool that no other test uses through the editor's own controls is used here once,
// and what it saved is checked: the Slow zoom effect, the Hook title, a font of your own on it, a saved caption
// look used again, the progress bar, the Adjust sliders, a transition put at every cut, a piece's volume, and the
// sound meter moving while the clip plays.
import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

type Item = { id: string; type?: string; text?: string; effects?: { id: string }[]; transitionOut?: { id: string } | null;
  volumeDb?: number; adjust?: Record<string, number>; style?: { font?: string } };
type Doc = { tracks: { kind: string; main?: boolean; items: Item[]; style?: { preset?: string; highlight?: string } }[]; assets: Record<string, unknown> };

const FONT = fileURLToPath(new URL("../../backend/assets/fonts/Anton-Regular.ttf", import.meta.url));
const unfocus = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

test.use({ viewport: { width: 1440, height: 900 } });

test("every other tool does what it says and is saved", async ({ page, request }) => {
  test.setTimeout(480_000);
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const clipId = Number((await page.getByRole("link", { name: "Edit" }).first().getAttribute("href"))!.split("/").pop());
  await page.goto(`/clip/${clipId}?test-hooks`);
  await page.waitForFunction(() => (window as unknown as { __studio?: { ready: boolean } }).__studio?.ready, null, { timeout: 30_000 });
  const saved = async (): Promise<Doc> => {
    await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
    return (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
  };
  const main = (d: Doc) => d.tracks.find((t) => t.main)!.items;
  const layers = (d: Doc) => d.tracks.filter((t) => t.kind === "overlay").flatMap((t) => t.items);
  const tool = (name: string) => page.getByRole("button", { name, exact: true }).first().click();
  const drawer = page.locator("#studio-drawer");

  // Three pieces, so there are cuts to put a transition at.
  for (const at of [3, 6]) {
    await page.evaluate((t) => (window as unknown as { __studio: { seek(t: number): void } }).__studio.seek(t), at);
    await unfocus(page);
    await page.keyboard.press("s");
  }
  await expect.poll(async () => main(await saved()).length).toBe(3);

  // Slow zoom on the first piece.
  await page.getByRole("button", { name: /^Piece 1,/ }).click();
  await tool("Effects");
  await drawer.getByRole("button", { name: /^Slow zoom/ }).click();
  await expect.poll(async () => main(await saved())[0].effects?.map((e) => e.id)).toContain("slow-zoom");

  // A crossfade at the first cut, then at every cut.
  await page.getByRole("radio", { name: "Crossfade" }).click();
  await page.getByRole("button", { name: "Apply to all cuts" }).click();
  await expect.poll(async () => main(await saved()).map((p) => p.transitionOut?.id ?? null)).toEqual(["crossfade", "crossfade", null]);

  // The piece's volume, typed into its slider.
  await page.getByRole("textbox", { name: "Volume, typed value" }).fill("-6");
  await page.getByRole("textbox", { name: "Volume, typed value" }).press("Enter");
  await expect.poll(async () => main(await saved())[0].volumeDb).toBe(-6);

  // Adjust: warmer and brighter.
  await tool("Look");
  await drawer.getByRole("textbox", { name: "Temperature, typed value" }).fill("30");
  await drawer.getByRole("textbox", { name: "Temperature, typed value" }).press("Enter");
  await drawer.getByRole("textbox", { name: "Brightness, typed value" }).fill("15");
  await drawer.getByRole("textbox", { name: "Brightness, typed value" }).press("Enter");
  await expect.poll(async () => { const a = main(await saved())[0].adjust ?? {}; return [a.temperature, a.brightness]; }).toEqual([0.3, 0.15]); // shown as -100 to 100, kept as -1 to 1

  // The Hook title, in a font of my own.
  await tool("Text");
  await drawer.getByRole("button", { name: /Hook$/ }).click();
  await expect.poll(async () => layers(await saved()).filter((l) => l.type === "text").length).toBe(1);
  await drawer.locator('input[type="file"][accept*=".ttf"]').setInputFiles(FONT);
  await expect(drawer.getByRole("button", { name: "Remove Anton" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: /^Text “/ }).click();
  const font = page.getByLabel("Font", { exact: true });
  const mine = await font.locator('optgroup[label="My fonts"] option').first().getAttribute("value");
  await font.selectOption(mine!);
  await expect.poll(async () => Object.keys((await saved()).assets).length).toBeGreaterThan(0);
  await page.reload();
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.getByRole("button", { name: /^Text “/ }).click();
  await expect(page.getByLabel("Font", { exact: true })).toHaveValue(mine!);

  // A progress bar.
  await tool("Stickers");
  await drawer.getByRole("button", { name: "Add a progress bar" }).click();
  await expect.poll(async () => layers(await saved()).some((l) => l.type === "progress")).toBe(true);

  // A caption look saved, changed, and used again.
  await tool("Captions");
  await page.getByRole("radio", { name: "Box", exact: true }).click();
  await page.getByPlaceholder("My style").fill("Boxed talk");
  await page.getByRole("button", { name: "Save the look" }).click();
  await expect(page.getByRole("button", { name: "Boxed talk", exact: true })).toBeVisible();
  await page.getByRole("radio", { name: "Karaoke" }).click();
  await expect.poll(async () => (await saved()).tracks.find((t) => t.kind === "captions")!.style!.preset).toBe("karaoke");
  await page.getByRole("button", { name: "Boxed talk", exact: true }).click();
  await expect.poll(async () => (await saved()).tracks.find((t) => t.kind === "captions")!.style!.preset).toBe("box");
  await expectAccessible(page, "Captions with a saved look");

  // The sound meter moves while the clip plays.
  await page.evaluate(() => (window as unknown as { __studio: { seek(t: number): void } }).__studio.seek(0.5));
  await unfocus(page);
  await page.keyboard.press("Space");
  const bar = page.locator('[title="Sound level"] > div').first();
  await expect.poll(async () => bar.evaluate((el) => (el as HTMLElement).style.transform), { timeout: 10_000 }).not.toBe("scaleX(0)");
  await page.keyboard.press("Space");

  expect(errors).toEqual([]);
});
