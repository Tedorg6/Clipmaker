// Section 5.4 of the third brief: the brand kit's logo as a watermark. Settings: position, size, opacity and safe
// margin with a live preview, a switch per platform (off for TikTok, with its rule). The export panel puts it on,
// or leaves it off, and the exported picture shows it where the preview did.
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { expectAccessible, expectFitsWidth, MEDIA, png, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

const LOGO: [number, number, number] = [20, 200, 90]; // a green not in the test video

/** The colour of the exported cover picture at (x, y), shares of its size. */
async function pixel(page: Page, url: string, x: number, y: number): Promise<number[]> {
  return page.evaluate(
    async ({ url, x, y }) => {
      const img = new Image();
      img.src = url;
      await img.decode();
      const c = document.createElement("canvas");
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      const g = c.getContext("2d")!;
      g.drawImage(img, 0, 0);
      return [...g.getImageData(Math.round(x * c.width), Math.round(y * c.height), 1, 1).data.slice(0, 3)];
    },
    { url, x, y },
  );
}
const distance = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

test("the logo watermark: set it up with a live preview, and it lands on the export where the preview showed it", async ({ page, request }) => {
  test.setTimeout(420_000);
  const errors = watchForErrors(page);
  await page.goto("/settings");
  const onSwitch = page.getByRole("switch", { name: "Put my logo on exported clips" });
  await expect(onSwitch).toBeDisabled();
  await expect(page.getByText("Add a logo to your brand kit above first.")).toBeVisible();

  await page.locator('input[type="file"][accept^="image/png"]').setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: png(120, 60, LOGO) });
  await expect(page.getByText("Logo saved.")).toBeVisible();
  await expect(onSwitch).toBeEnabled();
  await onSwitch.click();
  await expect(page.getByText("Saved. Your logo goes on exported clips.")).toBeVisible();
  try {
    const preview = page.getByRole("img", { name: /^Preview: your logo at/ });
    await expect(preview).toHaveAccessibleName(/^Preview: your logo at the top right/);
    await page.getByRole("radio", { name: "Bottom left" }).check();
    await expect(page.getByRole("img", { name: /^Preview: your logo at the bottom left of a tall clip, 16% of its width/ })).toBeVisible();
    const opacity = page.getByRole("slider", { name: "Opacity" });
    await opacity.focus();
    await page.keyboard.press("End");
    await expect(page.getByRole("img", { name: /100% opaque$/ })).toBeVisible();
    await expect
      .poll(async () => (await (await request.get("/api/watermark")).json()).settings)
      .toMatchObject({ enabled: true, position: "bottom-left", opacity: 1, size: 0.16, margin: 0.05 });

    // A switch per platform: TikTok off, with the reason.
    await expect(page.getByRole("switch", { name: "YouTube Shorts" })).toBeChecked();
    await expect(page.getByRole("switch", { name: "TikTok" })).not.toBeChecked();
    await expect(page.getByText("TikTok's Content Sharing Guidelines don't allow logos", { exact: false })).toBeVisible();
    await expectAccessible(page, "Settings, logo watermark");
    await page.getByRole("heading", { name: "Logo watermark" }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: "test-results/watermark/settings.png" });

    // Where the preview puts the logo's middle.
    const box = (await preview.boundingBox())!;
    const logoBox = (await preview.locator("img").boundingBox())!;
    const at = { x: (logoBox.x + logoBox.width / 2 - box.x) / box.width, y: (logoBox.y + logoBox.height / 2 - box.y) / box.height };
    expect(at.x).toBeLessThan(0.3);
    expect(at.y).toBeGreaterThan(0.85);

    // A clip, exported twice: with the logo (the panel's switch is on, as the settings say), then without.
    await page.goto("/");
    await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
    await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
    await waitForClips(page);
    await waitForAllClips(page);
    const clipId = Number((await page.getByRole("link", { name: "Edit" }).first().getAttribute("href"))!.split("/").pop());
    await page.goto(`/clip/${clipId}`);
    await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });

    const exportOnce = async (withLogo: boolean) => {
      await page.getByRole("button", { name: "Export clip" }).click();
      const panel = page.getByRole("dialog", { name: "Export clip" });
      await panel.getByRole("radio", { name: "Draft" }).click();
      const logoSwitch = panel.getByRole("switch", { name: "Put my logo on it" });
      await expect(logoSwitch).toBeChecked(); // the settings' choice for downloads
      if (!withLogo) await logoSwitch.click();
      await panel.getByRole("button", { name: "Export clip" }).click();
      await expect(panel).toBeHidden();
      await expect
        .poll(async () => {
          const list = (await (await request.get(`/api/clips/${clipId}/exports`)).json()) as { status: string }[];
          return list.filter((e) => e.status === "done").length;
        }, { timeout: 180_000 })
        .toBe(withLogo ? 1 : 2);
      const list = (await (await request.get(`/api/clips/${clipId}/exports`)).json()) as { poster_url: string }[];
      return list[0].poster_url; // newest first
    };
    const withUrl = await exportOnce(true);
    const withoutUrl = await exportOnce(false);
    const withLogo = await pixel(page, withUrl, at.x, at.y);
    const without = await pixel(page, withoutUrl, at.x, at.y);
    expect(distance(withLogo, LOGO), `logo colour where the preview put it, got ${withLogo}`).toBeLessThan(45);
    expect(distance(without, LOGO), `no logo without the switch, got ${without}`).toBeGreaterThan(80);
    // The saved edit never has the logo in it.
    const doc = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document as { tracks: { id: string }[] };
    expect(doc.tracks.map((t) => t.id)).not.toContain("watermark-track");

    // On a phone the settings fit the screen.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/settings");
    await page.getByRole("heading", { name: "Logo watermark" }).scrollIntoViewIfNeeded();
    await expectFitsWidth(page, "Settings on a phone, logo watermark");
    await page.screenshot({ path: "test-results/watermark/settings-phone.png" });
    expect(errors).toEqual([]);
  } finally {
    await request.put("/api/watermark", { data: {} });
    await request.delete("/api/brand-kit/logo");
  }
});
