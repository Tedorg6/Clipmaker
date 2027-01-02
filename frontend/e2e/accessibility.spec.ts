// Runs first, on an empty library: every screen in light and dark passes an accessibility check,
// fits a phone screen, can be used with the keyboard, and respects "reduce motion".
import { expect, test } from "@playwright/test";
import { expectAccessible, expectFitsWidth } from "./helpers";

const SCREENS: [string, string][] = [
  ["Home", "/"],
  ["Library (empty)", "/library"],
  ["Settings", "/settings"],
  ["Accounts", "/accounts"],
  ["Check my setup", "/settings/check"],
  ["A video that isn't there", "/project/999999"],
  ["A clip that isn't there", "/clip/999999"],
  ["Posting a clip that isn't there", "/clip/999999/post"],
  ["A page that doesn't exist", "/no-such-page"],
];

for (const scheme of ["light", "dark"] as const) {
  test(`every screen passes an accessibility check (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    for (const [name, path] of SCREENS) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      if (path === "/settings/check") await expect(page.getByRole("button", { name: "Check again" })).toBeVisible({ timeout: 30_000 });
      await expectAccessible(page, name);
    }
  });
}

test("every screen fits a phone, also with a wide font", async ({ page }) => {
  // Each computer shows ClipMaker in its own system font; a wide one must not push anything off screen.
  for (const [width, font] of [[375, ""], [320, "monospace"]] as const) {
    await page.setViewportSize({ width, height: 740 });
    for (const [name, path] of SCREENS) {
      await page.goto(path);
      if (font) await page.addStyleTag({ content: `* { font-family: ${font} !important; }` });
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expectFitsWidth(page, `${name} at ${width}px${font ? ` in ${font}` : ""}`);
    }
  }
});

test("empty library and home show what to do first", async ({ page }) => {
  await page.goto("/library");
  await expect(page.getByRole("heading", { name: "No videos yet" })).toBeVisible();
  await page.getByRole("link", { name: "Make your first clips" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByPlaceholder("Paste a video link")).toBeFocused();
});

test("the keyboard reaches everything and focus is always visible", async ({ page }) => {
  for (const path of ["/", "/settings"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    let reached = 0;
    for (let i = 0; i < 120; i++) {
      await page.keyboard.press("Tab");
      const focus = await page.evaluate(() => {
        const el = document.activeElement as (HTMLElement & { __seen?: boolean }) | null;
        if (!el || el === document.body) return null;
        const again = el.__seen === true;
        el.__seen = true;
        const cs = getComputedStyle(el);
        const ring = (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || cs.boxShadow !== "none";
        // The link box shows focus as a ring around the whole box (the field and its button).
        let boxRing = false;
        for (let up = el.parentElement, i = 0; up && i < 3; up = up.parentElement, i++) {
          if (getComputedStyle(up).boxShadow !== "none") boxRing = true;
        }
        return { again, visible: ring || boxRing, what: el.outerHTML.slice(0, 80) };
      });
      if (!focus) continue;
      if (focus.again) break;
      reached++;
      expect(focus.visible, `no visible focus on ${focus.what}`).toBe(true);
    }
    expect(reached).toBeGreaterThan(5);
  }
});

test("reduce motion turns animations off", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  const duration = await page.evaluate(() => {
    const el = document.createElement("div");
    el.className = "cm-spin";
    document.body.append(el);
    return parseFloat(getComputedStyle(el).animationDuration);
  });
  expect(duration).toBeLessThan(0.01);
});
