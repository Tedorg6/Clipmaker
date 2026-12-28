// The length wheel: every way of turning it, range mode, reduced motion, and finding clips again at a new
// length on the Results screen.
import { expect, test, type Locator, type Page } from "@playwright/test";
import { join } from "node:path";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

const valueOf = (wheel: Locator) => wheel.getAttribute("aria-valuetext");

// Each test starts from Auto, whatever an earlier test left as the remembered choice.
test.beforeEach(async ({ request }) => {
  const r = await request.put("/api/settings", { data: { default_options: { clip_length: { mode: "auto" }, count: "auto", shape: "9:16", caption_style: "bold" } } });
  expect(r.ok()).toBe(true);
});

async function centre(page: Page, wheel: Locator) {
  const box = (await wheel.boundingBox())!;
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

test("turn the wheel with keys, mouse wheel, trackpad, a drag and a click", async ({ page }) => {
  const errors = watchForErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });
  const wheel = page.getByRole("slider", { name: "Clip length" });
  const sentence = page.getByText(/^Clips (about|\d)/);

  await wheel.focus();
  await page.keyboard.press("Home");
  await expect(wheel).toHaveAttribute("aria-valuetext", "Auto");
  await expect(sentence).toHaveText(/^Clips 20 to 60 seconds/);
  await page.keyboard.press("ArrowUp");
  await expect(wheel).toHaveAttribute("aria-valuetext", "10 seconds");
  await page.keyboard.press("PageUp");
  await expect(wheel).toHaveAttribute("aria-valuetext", "30 seconds");
  await expect(sentence).toHaveText("Clips about 30 seconds (24 to 36)");
  await page.keyboard.press("End");
  await expect(wheel).toHaveAttribute("aria-valuetext", "3 minutes");
  await page.keyboard.type("45");
  await expect(wheel).toHaveAttribute("aria-valuetext", "45 seconds");

  // A mouse wheel notch is one value, and the page doesn't scroll.
  const c = await centre(page, wheel);
  await page.mouse.move(c.x, c.y);
  await page.mouse.wheel(0, 100);
  await expect(wheel).toHaveAttribute("aria-valuetext", "50 seconds");
  await page.mouse.wheel(0, -100);
  await expect(wheel).toHaveAttribute("aria-valuetext", "45 seconds");
  // A trackpad: small amounts add up, one value per 40 px.
  for (let i = 0; i < 8; i++) await page.mouse.wheel(0, 10);
  await expect(wheel).toHaveAttribute("aria-valuetext", "55 seconds");
  expect(await page.evaluate(() => window.scrollY)).toBe(0);

  // Click the value one row below the band (longer values are below).
  await page.waitForTimeout(400);
  await page.mouse.click(c.x, c.y + 44);
  await expect(wheel).toHaveAttribute("aria-valuetext", "60 seconds");

  // Drag down two rows, slowly: shorter values come into the band.
  await page.waitForTimeout(400);
  await page.mouse.move(c.x, c.y);
  await page.mouse.down();
  for (let i = 1; i <= 20; i++) {
    await page.mouse.move(c.x, c.y + i * 4.4);
    await page.waitForTimeout(20);
  }
  await page.waitForTimeout(200);
  await page.mouse.up();
  await expect(wheel).toHaveAttribute("aria-valuetext", "50 seconds");

  // A quick flick carries on further than the finger went.
  await page.waitForTimeout(400);
  await page.mouse.move(c.x, c.y);
  await page.mouse.down();
  for (let i = 1; i <= 5; i++) await page.mouse.move(c.x, c.y - i * 18);
  await page.mouse.up();
  await expect.poll(async () => ["90 seconds", "2 minutes", "2.5 minutes", "3 minutes"].includes((await valueOf(wheel)) ?? "")).toBe(true);

  // The choice is remembered for next time.
  await wheel.focus();
  await page.keyboard.type("30");
  await expect
    .poll(async () => (await (await page.request.get("/api/settings")).json()).default_options.clip_length)
    .toEqual({ mode: "target", seconds: 30 });
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.getByRole("slider", { name: "Clip length" })).toHaveAttribute("aria-valuetext", "30 seconds");
  expect(errors).toEqual([]);
});

test("a range: the longest is pushed along and never below the shortest", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await page.getByRole("slider", { name: "Clip length" }).focus();
  await page.keyboard.type("30");
  await page.getByRole("button", { name: "Set a range" }).click();
  const lo = page.getByRole("slider", { name: "Shortest clip" });
  const hi = page.getByRole("slider", { name: "Longest clip" });
  await expect(lo).toHaveAttribute("aria-valuetext", "25 seconds");
  await expect(hi).toHaveAttribute("aria-valuetext", "35 seconds");
  await lo.focus();
  for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowUp");
  await expect(lo).toHaveAttribute("aria-valuetext", "45 seconds");
  await expect(hi).toHaveAttribute("aria-valuetext", "45 seconds");
  await hi.focus();
  await page.keyboard.press("Home");
  await expect(hi).toHaveAttribute("aria-valuetext", "45 seconds");
  await page.keyboard.press("ArrowUp");
  await expect(page.getByText("Clips 45 to 50 seconds")).toBeVisible();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.waitForTimeout(400);
    await expectAccessible(page, `Home with a range (${scheme})`);
  }
  await page.getByRole("button", { name: "Use one length" }).click();
  await expect(page.getByRole("slider", { name: "Clip length" })).toBeVisible();
});

test.describe("with reduced motion", () => {
  test.use({ reducedMotion: "reduce", viewport: { width: 390, height: 844 } });
  test("the wheel is a flat list that still works, and fits a phone", async ({ page }) => {
    await page.goto("/", { waitUntil: "networkidle" });
    const wheel = page.getByRole("slider", { name: "Clip length" });
    await wheel.focus();
    await page.keyboard.press("Home");
    await page.keyboard.press("ArrowUp");
    await expect(wheel).toHaveAttribute("aria-valuetext", "10 seconds");
    const transforms = await wheel.evaluate((el) => [...el.querySelectorAll<HTMLElement>("[style*=translate]")].map((r) => getComputedStyle(r).transform));
    expect(transforms.length).toBeGreaterThan(0);
    expect(transforms.some((t) => t.startsWith("matrix3d"))).toBe(false);
    // Rows are big enough to tap.
    const row = await wheel.evaluate((el) => el.querySelector<HTMLElement>("[style*=translate]")!.getBoundingClientRect().height);
    expect(row).toBeGreaterThanOrEqual(44);
    await expectFitsWidth(page, "Home");
  });
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  test("a finger drags the wheel and flicks it, and the page doesn't scroll", async ({ page }) => {
    const errors = watchForErrors(page);
    await page.goto("/", { waitUntil: "networkidle" });
    const wheel = page.getByRole("slider", { name: "Clip length" });
    await wheel.scrollIntoViewIfNeeded();
    await wheel.focus();
    await page.keyboard.type("30");
    await expect(wheel).toHaveAttribute("aria-valuetext", "30 seconds");
    await wheel.blur();
    await page.waitForTimeout(600); // the wheel finishes turning to 30 (a finger on a turning wheel stops it there)
    const scrolled = await page.evaluate(() => window.scrollY);
    const c = await centre(page, wheel);
    const cdp = await page.context().newCDPSession(page);
    const touch = (type: "touchStart" | "touchMove" | "touchEnd", y = c.y) =>
      cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x: c.x, y }] });

    // Slowly down by two rows: two shorter values come into the band.
    await touch("touchStart");
    for (let i = 1; i <= 22; i++) {
      await touch("touchMove", c.y + i * 4);
      await page.waitForTimeout(20);
    }
    await page.waitForTimeout(200);
    await touch("touchEnd");
    await expect(wheel).toHaveAttribute("aria-valuetext", "20 seconds");
    expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);

    // A quick flick up, two rows' worth (to 30 seconds), carries on past where the finger stopped.
    await page.waitForTimeout(400);
    await touch("touchStart");
    for (let i = 1; i <= 5; i++) await touch("touchMove", c.y - i * 18);
    await touch("touchEnd");
    const seconds = (v: string | null) => (v?.endsWith("minutes") ? parseFloat(v) * 60 : parseFloat(v ?? "0"));
    await expect.poll(async () => seconds(await valueOf(wheel))).toBeGreaterThan(35);
    expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);
    expect(errors).toEqual([]);
  });
});

test("find clips again at a new length from Results", async ({ page }) => {
  const errors = watchForErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });
  await page.getByRole("slider", { name: "Clip length" }).focus();
  await page.keyboard.type("45");
  await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  const id = Number(page.url().split("/").pop());
  await waitForClips(page);
  await waitForAllClips(page);
  const before = (await (await page.request.get(`/api/projects/${id}`)).json()) as { options: { clip_length: unknown }; clips: { id: number }[] };
  expect(before.options.clip_length).toEqual({ mode: "target", seconds: 45 });

  const panel = page.getByRole("group", { name: "Find clips at this length" });
  await expect(panel.getByText("Your clips are this length.")).toBeVisible();
  const wheel = panel.getByRole("slider", { name: "Clip length" });
  await wheel.focus();
  await page.keyboard.type("15");
  await expect(panel.getByText("Clips about 15 seconds (12 to 18)")).toBeVisible();
  await expect(panel.getByText(/^About \d+ good moments? at 15 sec$/)).toBeVisible();
  await expect(panel.getByText(/Replaces \d+ clips? you haven't edited/)).toBeVisible();
  await expectAccessible(page, "Results with an estimate");

  await panel.getByRole("button", { name: "Find clips" }).click();
  const dialog = page.getByRole("dialog", { name: "Find clips at this length?" });
  await expect(dialog).toContainText("you haven't edited");
  await dialog.getByRole("button", { name: "Keep my clips" }).click();
  await expect(dialog).toBeHidden();
  await panel.getByRole("button", { name: "Find clips" }).click();
  await dialog.getByRole("button", { name: "Find clips" }).click();
  await expect
    .poll(async () => (await (await page.request.get(`/api/projects/${id}`)).json()).options.clip_length, { timeout: 20_000 })
    .toEqual({ mode: "target", seconds: 15 });
  await waitForAllClips(page);
  const after = (await (await page.request.get(`/api/projects/${id}`)).json()) as { clips: { id: number; start: number; end: number }[] };
  expect(after.clips.length).toBeGreaterThan(0);
  for (const c of after.clips) {
    expect(before.clips.some((b) => b.id === c.id)).toBe(false);
    expect(c.end - c.start).toBeGreaterThanOrEqual(11);
    expect(c.end - c.start).toBeLessThanOrEqual(19);
  }
  await expect(panel.getByText("Your clips are this length.")).toBeVisible();
  expect(errors).toEqual([]);
});
