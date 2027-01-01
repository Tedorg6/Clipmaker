// Sound in the editor: import a song, add a sound effect, the music gets quieter under speech, fades, Clean up
// voice with its sample, Detach audio, and an export that keeps all of it.
import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { expectAccessible, exportClip, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test("music, sound effects, fades, quieter under speech, clean voice and detach", async ({ page, request }) => {
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  await page.getByRole("link", { name: "Edit" }).first().click();
  await expect(page).toHaveURL(/\/clip\/\d+$/);
  const clipId = Number(page.url().split("/").pop());
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await expect(page.getByText("Music and sounds you add show here.")).toBeVisible();

  // Music: the rights line, then import a song; it lands at the playhead, quieter under speech.
  await page.getByRole("button", { name: "Audio", exact: true }).click();
  await expect(page.getByText("You need the rights to the music you use.")).toBeVisible();
  await page.locator('#studio-drawer input[type="file"]').setInputFiles(join(MEDIA, "Drum Loop.mp3"));
  const song = page.getByRole("button", { name: /^Music “Drum Loop”, from 0:00\.0/ });
  await expect(song).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/beats a minute/)).toBeVisible();
  await expect(page.getByRole("switch", { name: "Make it quieter when people talk" })).toBeChecked();
  await expect(page.getByText("Cuts and edges snap to its beats.")).toBeVisible();

  // Fade the song in from its knob, with the keyboard: two seconds.
  await song.click();
  const fadeKnob = page.locator(".group", { has: song }).getByRole("slider", { name: "Fade in" });
  await fadeKnob.focus();
  for (let i = 0; i < 2; i++) await page.keyboard.press("Shift+ArrowRight");
  await expect(fadeKnob).toHaveAttribute("aria-valuenow", "2.5");
  await expectAccessible(page, "Editor, music selected");

  // A sound effect at the playhead (one second in); Delete takes it away, undo brings it back.
  await fadeKnob.blur(); // the arrows now move the playhead, not the fade
  await page.keyboard.press("Shift+ArrowRight");
  await page.getByRole("tab", { name: "Sound effects" }).click();
  await page.getByRole("button", { name: /^Pop .*add it at the playhead/ }).click();
  const pop = page.getByRole("button", { name: /^Sound “Pop”/ });
  await expect(pop).toBeVisible();
  await pop.click();
  await page.keyboard.press("Delete");
  await expect(pop).toHaveCount(0);
  await page.keyboard.press("Control+z");
  await expect(pop).toBeVisible();
  await expectAccessible(page, "Editor, sound effects");

  // The piece: Clean up voice, and a sample to hear before and after.
  await page.getByRole("button", { name: /^Piece 1,/ }).click();
  await page.getByRole("switch", { name: "Clean up voice" }).click();
  // Read the sample on its way to the page: a browser doesn't always keep a body the page has already taken.
  let sampleBody: Buffer | null = null;
  await page.route(`**/api/clips/${clipId}/voice-sample`, async (route) => {
    const response = await route.fetch();
    sampleBody = await response.body();
    await route.fulfill({ response, body: sampleBody });
  });
  const [sample] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/clips/${clipId}/voice-sample`)),
    page.getByRole("button", { name: "Hear a sample" }).click(),
  ]);
  expect(sample.status()).toBe(200);
  expect(sample.headers()["content-type"]).toBe("audio/wav");
  await expect.poll(() => sampleBody?.length ?? 0).toBeGreaterThan(48_000 * 2 * 8); // two stretches of four seconds
  await page.unroute(`**/api/clips/${clipId}/voice-sample`);

  // Detach audio: the sound gets its own item, the piece goes quiet; undo puts it back.
  await page.getByRole("button", { name: "Detach audio" }).click();
  await expect(page.getByRole("button", { name: /^Detached sound/ })).toBeVisible();
  await page.keyboard.press("Control+z");
  await expect(page.getByRole("button", { name: /^Detached sound/ })).toHaveCount(0);

  // Advanced: a lane for each kind of sound, each with its own mute.
  await page.getByRole("radio", { name: "Advanced" }).click();
  await expect(page.getByRole("button", { name: "Mute Music" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Mute Sounds" })).toBeVisible();
  await page.getByRole("radio", { name: "Simple" }).click();

  const saved = page.getByText("Saved", { exact: true });
  await expect(saved).toBeVisible({ timeout: 20_000 });
  const doc = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
  const music = doc.tracks.find((t: { role?: string }) => t.role === "music");
  expect(music.items[0]).toMatchObject({ start: 0, fadeIn: 2.5, duck: { enabled: true, amountDb: -12 } });
  expect(doc.tracks.find((t: { role?: string }) => t.role === "effects").items).toHaveLength(1);
  expect(doc.voice.clean).toBe(0.6);

  await exportClip(page);
  expect(errors).toEqual([]);
});
