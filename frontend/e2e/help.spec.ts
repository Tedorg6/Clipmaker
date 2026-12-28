// Getting around the editor: the first-time tour, the shortcuts sheet, the command palette, an item's menu
// (right click, Shift+F10, a long press on a phone), drawers that say what to do when they're empty, files
// that can't be used, the About and licenses page, the speed section in Settings, and a 300-item timeline
// that still drags smoothly.
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { join } from "node:path";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

const NO_TOUR_YET = { cookies: [], origins: [] };
const pieces = (page: Page) => page.getByRole("button", { name: /^Piece \d+,/ });

/** One clip for this file: from the sample talk this file uploaded (found again after a worker restart). */
let clipId = 0;
const TITLE = "help-spec-talk";
async function openClip(page: Page, request: APIRequestContext, query = ""): Promise<number> {
  if (!clipId) {
    const projects: { id: number; title: string; status: string }[] = await (await request.get("/api/projects")).json();
    const mine = projects.find((p) => p.title === TITLE && p.status === "done");
    if (mine) clipId = (await (await request.get(`/api/projects/${mine.id}`)).json()).clips[0].id;
  }
  if (!clipId) {
    await page.goto("/");
    await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "talk.mp4"));
    await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
    await waitForClips(page);
    await waitForAllClips(page);
    const project = Number(page.url().split("/").pop());
    await request.patch(`/api/projects/${project}`, { data: { title: TITLE } });
    clipId = (await (await request.get(`/api/projects/${project}`)).json()).clips[0].id;
  }
  await page.goto(`/clip/${clipId}${query}`);
  // The timeline first (before it, "Loading the preview" isn't there yet to be gone), then the preview.
  await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  return clipId;
}

/** Keys go to the editor, not to the last control clicked. */
const unfocus = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

test.describe("the first time", () => {
  test.use({ storageState: NO_TOUR_YET });

  test("a four-step tour, and help stays one key away", async ({ page, request }) => {
    const errors = watchForErrors(page);
    await openClip(page, request);
    const tour = page.getByRole("dialog");
    await expect(tour.getByText("1 of 4")).toBeVisible();
    await expect(tour.getByRole("heading", { name: "The preview" })).toBeVisible();
    await expect(tour.getByRole("button", { name: "Next" })).toBeFocused();
    await expectAccessible(page, "Tour");
    for (const [n, title] of [[2, "The timeline"], [3, "Tools"], [4, "Export"]] as const) {
      await tour.getByRole("button", { name: "Next" }).click();
      await expect(tour.getByText(`${n} of 4`)).toBeVisible();
      await expect(tour.getByRole("heading", { name: title })).toBeVisible();
    }
    await tour.getByRole("button", { name: "Start editing" }).click();
    await expect(page.getByRole("dialog")).toBeHidden();

    // Seen once: not again, until it's asked for from the Help menu.
    await page.reload();
    await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("1 of 4")).toBeHidden();
    await page.getByRole("button", { name: "Help", exact: true }).click();
    await page.getByRole("menuitem", { name: "Show the tour" }).click();
    await expect(page.getByText("1 of 4")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByText("1 of 4")).toBeHidden();

    // ? shows every shortcut.
    await unfocus(page);
    await page.keyboard.press("?");
    const sheet = page.getByRole("dialog", { name: "Keyboard shortcuts" });
    await expect(sheet).toBeVisible();
    await expect(sheet.getByText("Split at the playhead")).toBeVisible();
    await expectAccessible(page, "Keyboard shortcuts");
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
    expect(errors).toEqual([]);
  });
});

test("the command palette finds any action by name", async ({ page, request }) => {
  const id = await openClip(page, request);
  await unfocus(page);
  await page.keyboard.press("Control+k");
  const search = page.getByRole("combobox", { name: "Search all commands" });
  await expect(search).toBeFocused();
  await search.fill("qqqq");
  await expect(page.getByText("Nothing matches “qqqq”.", { exact: false })).toBeVisible();
  // Typed into the search, M drops no marker and S splits nothing: keys in a text field are just letters.
  const markers = async () => ((await (await request.get(`/api/clips/${id}/timeline`)).json()).document.markers ?? []).length;
  const markersBefore = await markers();
  const piecesBefore = await pieces(page).count();
  await search.fill("");
  await search.pressSequentially("warm look");
  await expect(page.getByRole("option").first()).toHaveText(/Warm look/);
  expect(await pieces(page).count()).toBe(piecesBefore);
  await expectAccessible(page, "Command palette");
  await page.keyboard.press("Enter");
  await expect(search).toBeHidden();
  const looks = async () => {
    const doc = (await (await request.get(`/api/clips/${id}/timeline`)).json()).document;
    return doc.tracks.find((t: { main?: boolean }) => t.main).items.map((it: { look: { id: string } | null }) => it.look?.id ?? "none").join(",");
  };
  await expect.poll(looks, { timeout: 20_000 }).toMatch(/^warm(,warm)*$/);
  expect(await markers()).toBe(markersBefore);
  await page.keyboard.press("Control+z");
  await expect.poll(looks, { timeout: 20_000 }).not.toMatch(/warm/);
});

test("an item's menu, from a right click or Shift+F10", async ({ page, request }) => {
  await openClip(page, request);
  const before = await pieces(page).count();
  await pieces(page).first().click({ button: "right" });
  const menu = page.getByRole("menu", { name: "Piece actions" });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: /^Split at the playhead/ })).toBeFocused();
  await expectAccessible(page, "Item menu");
  await menu.getByRole("menuitem", { name: /^Duplicate/ }).click();
  await expect(pieces(page)).toHaveCount(before + 1);

  await pieces(page).nth(1).focus();
  await page.keyboard.press("Shift+F10");
  await expect(menu).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(pieces(page).nth(1)).toBeFocused();
  await page.keyboard.press("Shift+F10");
  await menu.getByRole("menuitem", { name: /^Delete and close the gap/ }).click();
  await expect(pieces(page)).toHaveCount(before);
});

test("drawers say what to do while they're empty, and files that can't be used are explained", async ({ page, request }) => {
  await openClip(page, request);
  const drawer = page.locator("[data-drawer]");
  await page.getByRole("button", { name: "Effects", exact: true }).click();
  await expect(drawer.getByText("No effects yet.")).toBeVisible();
  await drawer.locator("div:has(> p:has-text('No effects yet.'))").getByRole("button").click();
  await expect(drawer.getByText("No effects yet.")).toBeHidden();
  await unfocus(page);
  await page.keyboard.press("Control+z");
  await expect(drawer.getByText("No effects yet.")).toBeVisible();

  // Callouts: generic Follow, Like and Comment buttons, placed like stickers and named on the timeline.
  await page.getByRole("button", { name: "Stickers", exact: true }).click();
  await drawer.getByRole("region", { name: "Callouts" }).getByRole("button", { name: "Like", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Sticker “Like”, from / })).toBeVisible();
  await unfocus(page);
  await page.keyboard.press("Control+z");
  await expect(page.getByRole("button", { name: /^Sticker “Like”/ })).toHaveCount(0);

  const junk = (name: string, mimeType: string) => ({ name, mimeType, buffer: Buffer.from("this is not what its name says ".repeat(40)) });
  await page.getByRole("button", { name: "Text", exact: true }).click();
  await drawer.locator('input[type="file"][accept*=".ttf"]').setInputFiles(junk("broken.ttf", "font/ttf"));
  await expect(page.getByText("That file can't be used. This isn't a font file.")).toBeVisible();

  await page.getByRole("button", { name: "Media", exact: true }).click();
  await drawer.locator('input[type="file"][accept*="image/"]').setInputFiles(junk("photo.png", "image/png"));
  await expect(page.getByText("That file can't be used. That isn't a PNG, JPEG or WebP picture.")).toBeVisible();

  await page.getByRole("button", { name: "Audio", exact: true }).click();
  await drawer.getByRole("tab", { name: "Music" }).click();
  await drawer.locator('input[type="file"][accept*=".mp3"]').setInputFiles(junk("song.mp3", "audio/mpeg"));
  await expect(page.getByText("That file can't be used. That isn't an MP3, WAV, M4A or AAC file.")).toBeVisible();
});

test("About and licenses lists what's included, and Settings shows the speed measured here", async ({ page, request }) => {
  // Opening the editor once gives the speed section something measured.
  await openClip(page, request);
  await page.waitForTimeout(500); // the first frame is drawn, and timed
  await page.goto("/settings");
  const speed = page.getByRole("list", { name: "Speed targets and what was measured here" });
  await expect(speed.getByRole("listitem").filter({ hasText: "Opening a clip in the editor" }).getByText(/^(Met|Slower)$/)).toBeVisible();

  await page.getByRole("link", { name: "See what's included" }).click();
  await expect(page).toHaveURL(/\/settings\/about$/);
  await expect(page.getByRole("heading", { level: 1, name: "About and licenses" })).toBeVisible();
  for (const group of ["Fonts in the app", "Fonts for your videos", "Pictures and models", "Made for ClipMaker"])
    await expect(page.getByRole("heading", { name: group })).toBeVisible();
  await page.getByRole("button", { name: "Read the license of Anton" }).click();
  const license = page.getByRole("dialog");
  await expect(license.getByText(/SIL Open Font License/).first()).toBeVisible();
  await expectAccessible(page, "A license");
  await page.keyboard.press("Escape");
  await expect(license).toBeHidden();
  const more = page.getByRole("button", { name: /^Show all \d+$/ }).last();
  const list = await more.getAttribute("aria-controls");
  await more.click();
  await expect(page.locator(`button[aria-controls="${list}"]`)).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator(`button[aria-controls="${list}"]`)).toHaveText("Hide them");
  await expectAccessible(page, "About and licenses");
});

test("300 items on the timeline still drag smoothly", async ({ page, request }) => {
  await openClip(page, request, "?test-hooks");
  await page.waitForFunction(() => (window as unknown as { __studio?: { ready: boolean } }).__studio?.ready);
  type Store = { getState(): { doc: { tracks: { main?: boolean; items?: Record<string, unknown>[] }[] }; edit(label: string, fn: (d: unknown) => void): void } };
  const count = () => page.evaluate(() => (window as unknown as { __store: Store }).__store.getState().doc.tracks.reduce((n, t) => n + (t.items?.length ?? 0), 0));
  const start = await count();
  const saved = async () => (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document.tracks
    .reduce((n: number, t: { items?: unknown[] }) => n + (t.items?.length ?? 0), 0);
  // Cut the clip into 300 pieces, end to end.
  await page.evaluate((have) => {
    const store = (window as unknown as { __store: Store }).__store;
    store.getState().edit("Cut into pieces", (d) => {
      const m = (d as { tracks: { main?: boolean; items: { sourceIn: number; sourceOut: number; speed?: number }[] }[] }).tracks.find((t) => t.main)!;
      const first = m.items[0];
      const n = 300 - (have - m.items.length);
      const len = (first.sourceOut - first.sourceIn) / n;
      m.items = Array.from({ length: n }, (_, k) => ({
        ...JSON.parse(JSON.stringify(first)), id: `speed${k}`, start: Math.round(((k * len) / (first.speed || 1)) * 1e6) / 1e6,
        sourceIn: first.sourceIn + k * len, sourceOut: first.sourceIn + (k + 1) * len, transitionOut: null, effects: [],
      }));
    });
  }, start);
  expect(await count()).toBe(300);
  await page.waitForTimeout(1000);

  const ruler = (await page.getByRole("slider", { name: "Playhead" }).boundingBox())!;
  const y = ruler.y + ruler.height / 2;
  await page.mouse.move(ruler.x + 40, y);
  await page.mouse.down();
  await page.evaluate(() => {
    const w = window as unknown as { __frames: number[]; __raf: number };
    w.__frames = [];
    const tick = (t: number) => {
      w.__frames.push(t);
      w.__raf = requestAnimationFrame(tick);
    };
    w.__raf = requestAnimationFrame(tick);
  });
  for (let i = 1; i <= 90; i++) {
    await page.mouse.move(ruler.x + 40 + i * 6, y);
    await page.waitForTimeout(16);
  }
  const fps = await page.evaluate(() => {
    const w = window as unknown as { __frames: number[]; __raf: number };
    cancelAnimationFrame(w.__raf);
    const f = w.__frames;
    return ((f.length - 1) * 1000) / (f[f.length - 1] - f[0]);
  });
  await page.mouse.up();
  console.log(`Dragging the playhead over 300 items: ${fps.toFixed(1)} frames a second`);
  expect(fps, "near 60 frames a second while dragging").toBeGreaterThanOrEqual(50);

  await unfocus(page);
  await page.keyboard.press("Control+z");
  await expect.poll(count).toBe(start);
  await expect.poll(saved, { timeout: 20_000 }).toBe(start); // and saved that way, for the next test
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, storageState: NO_TOUR_YET });

  test("the tour fits, and a long press opens an item's menu", async ({ page, request }) => {
    await openClip(page, request);
    const tour = page.getByRole("dialog");
    await expect(tour.getByText("1 of 4")).toBeVisible();
    for (let i = 0; i < 3; i++) {
      const box = (await tour.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(390);
      expect(box.y + box.height).toBeLessThanOrEqual(844);
      await tour.getByRole("button", { name: "Next" }).tap();
    }
    // On a touch screen the tour talks about buttons, not keys.
    await expect(tour.getByText(/Ctrl|⌘/)).toHaveCount(0);
    await tour.getByRole("button", { name: "Start editing" }).tap();
    await expect(page.getByRole("dialog")).toBeHidden();

    const before = await pieces(page).count();
    const box = (await pieces(page).first().boundingBox())!;
    const cdp = await page.context().newCDPSession(page);
    const at = [{ x: box.x + Math.min(20, box.width / 2), y: box.y + box.height / 2 }];
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at });
    await page.waitForTimeout(800);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    const menu = page.getByRole("menu", { name: "Piece actions" });
    await expect(menu).toBeVisible();
    await expectAccessible(page, "Item menu on a phone");
    await menu.getByRole("menuitem", { name: "Duplicate" }).tap();
    await expect(pieces(page)).toHaveCount(before + 1);
    await page.getByRole("button", { name: "Undo" }).tap();
    await expect(pieces(page)).toHaveCount(before);
  });
});
