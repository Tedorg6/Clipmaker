// Section 5.6 of the third brief: use ClipMaker from a phone on the home network. Off by default; turned on in Settings
// it shows a QR code and a 6-digit PIN; the phone pairs, makes clips, sees results and edits in Simple mode, without
// Settings or deleting; the computer lists the phone and can sign it out; turning it off stops the server at once.
// The tests bind the phone server to 127.0.0.2 (CLIPMAKER_PHONE_ADDRESS in playwright.config.ts): a second address
// on this computer, standing in for the home network address a real phone would use.
import { join } from "node:path";
import { devices, expect, test } from "@playwright/test";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.skip(process.platform !== "linux", "needs a second loopback address (127.0.0.2), which Linux has by default");

const { defaultBrowserType: _, ...pixel } = devices["Pixel 7"];

test("pair a phone, make and edit clips from it, sign it out, and turn phone access off", async ({ page, browser }) => {
  test.setTimeout(900_000); // it makes clips from the phone, which takes minutes on a slow machine
  const errors = watchForErrors(page);

  // Off by default.
  await page.goto("/settings#phone");
  const group = page.locator("section#phone");
  await expect(group.getByRole("heading", { name: "Use it from your phone" })).toBeVisible();
  const toggle = group.getByRole("switch", { name: "Use ClipMaker from my phone" });
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await expect(group.getByText(/never makes itself reachable from outside your home/)).toBeVisible();
  await expect(page.getByText(/ClipMaker is never made reachable from outside your home/)).toBeVisible(); // Privacy

  // On: a QR code with the address, and a PIN.
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  const qr = group.getByRole("img", { name: /^QR code for http:\/\/127\.0\.0\.2:\d+\/pair$/ });
  await expect(qr).toBeVisible();
  expect(await qr.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 100)).toBe(true);
  const url = (await group.locator("span.break-all").textContent())!.trim();
  expect(url).toMatch(/^http:\/\/127\.0\.0\.2:\d+$/);
  const pinText = group.getByLabel(/^PIN \d( \d){5}$/);
  const pin = (await pinText.textContent())!.trim();
  expect(pin).toMatch(/^\d{6}$/);
  await group.scrollIntoViewIfNeeded();
  await group.screenshot({ path: "test-results/phone/settings.png" });

  // The phone: a browser with no session sees only the pairing page.
  const phoneContext = await browser.newContext({ ...pixel, baseURL: url, storageState: { cookies: [], origins: [{ origin: url, localStorage: [{ name: "clipmaker-tour-done", value: "1" }] }] } });
  const phone = await phoneContext.newPage();
  const phoneErrors = watchForErrors(phone);
  // Every request the phone server refuses while phone access is on (the checks after sign-out are made on purpose).
  const refused: string[] = [];
  let counting = true;
  phone.on("response", (r) => {
    if (counting && r.status() >= 400) refused.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
  });
  await phone.goto("/pair");
  await expect(phone.getByRole("heading", { name: "Pair this phone" })).toBeVisible();
  expect((await phoneContext.request.get("/api/projects")).status()).toBe(401);
  const pinInput = phone.getByLabel("PIN");
  await pinInput.fill(pin === "000000" ? "111111" : "000000");
  await phone.getByRole("button", { name: "Pair" }).click();
  await expect(phone.getByRole("alert")).toHaveText("That PIN isn't right. 4 tries left.");
  await expectAccessible(phone, "pairing page");
  await phone.screenshot({ path: "test-results/phone/pair.png" });
  await pinInput.fill(pin);
  await phone.getByRole("button", { name: "Pair" }).click();

  // Paired: New and Library, no Settings; a sign-out button.
  const nav = phone.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "New" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Library" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Settings" })).toHaveCount(0);
  await expect(nav.getByRole("button", { name: "Sign out" })).toBeVisible();
  // The computer shows a new PIN (one PIN pairs one phone) and lists the phone.
  await expect(pinText).not.toHaveText(pin);
  const device = group.getByRole("listitem").filter({ hasText: "Pixel 7" });
  await expect(device).toBeVisible({ timeout: 10_000 });

  // Make clips from the phone.
  await phone.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(phone).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(phone);
  await waitForAllClips(phone);
  await expectFitsWidth(phone, "results on a phone");
  await expect(phone.getByRole("button", { name: /^Delete/ })).toHaveCount(0);
  await phone.screenshot({ path: "test-results/phone/results.png" });

  // What a phone can't do: change settings, delete. The page says so; the server refuses anyway.
  await phone.goto("/settings");
  await expect(phone.getByRole("heading", { name: "Settings are on your computer." })).toBeVisible();
  const projectId = Number((await phoneContext.request.get("/api/projects").then((r) => r.json()))[0].id);
  for (const [method, path] of [["PUT", "/api/settings"], ["DELETE", `/api/projects/${projectId}`], ["GET", "/api/phone"], ["PUT", "/api/settings/api-key"]]) {
    const r = await phoneContext.request.fetch(path, { method, data: {} });
    expect(r.status(), `${method} ${path}`).toBe(403);
  }

  // Simple mode editing: the editor opens without the Simple/Advanced switch, and an edit saves.
  const clips = await (await phoneContext.request.get(`/api/projects/${projectId}`)).json();
  const clipId = clips.clips[0].id;
  await phone.goto(`/clip/${clipId}`);
  await expect(phone.getByRole("button", { name: "Play", exact: true })).toBeEnabled({ timeout: 60_000 });
  await expect(phone.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await expect(phone.getByRole("radiogroup", { name: "Editor mode" })).toHaveCount(0);
  const before = (await (await phoneContext.request.get(`/api/clips/${clipId}/timeline`)).json()).version;
  // A title, typed on the phone; it's saved on the computer.
  await phone.getByRole("button", { name: "Text", exact: true }).click();
  await phone.getByRole("button", { name: "Title", exact: true }).click();
  await phone.getByRole("button", { name: "Layer", exact: true }).click(); // the new title is selected: its settings
  const wordsField = phone.getByRole("textbox", { name: "Words" });
  await expect(wordsField).toHaveValue("Your title");
  await wordsField.fill("Made on my phone");
  await wordsField.press("Tab");
  await expect
    .poll(async () => {
      const t = await (await phoneContext.request.get(`/api/clips/${clipId}/timeline`)).json();
      return t.version > before && JSON.stringify(t.document).includes("Made on my phone");
    }, { timeout: 20_000 })
    .toBe(true);
  await expectFitsWidth(phone, "editor on a phone");
  await phone.screenshot({ path: "test-results/phone/editor.png" });

  // The computer signs the phone out: its next request brings back the pairing page.
  counting = false;
  await page.reload();
  await group.getByRole("button", { name: "Sign out Pixel 7" }).click();
  await expect(group.getByRole("listitem").filter({ hasText: "Pixel 7" })).toHaveCount(0);
  await phone.goto("/library");
  await expect(phone.getByRole("heading", { name: "Pair this phone" })).toBeVisible();
  expect((await phoneContext.request.get("/api/projects")).status()).toBe(401);

  // Pair again, then turn phone access off: the server stops at once, open page included.
  const pin2 = (await pinText.textContent())!.trim();
  await phone.getByLabel("PIN").fill(pin2);
  await phone.getByRole("button", { name: "Pair" }).click();
  await expect(nav.getByRole("link", { name: "Library" })).toBeVisible();
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await expect(qr).toHaveCount(0);
  const reach = await phone.evaluate(() => fetch("/api/ping", { cache: "no-store" }).then(() => "reached", () => "unreachable"));
  expect(reach).toBe("unreachable");
  await expect(phone.getByText("Can't reach ClipMaker.")).toBeVisible({ timeout: 15_000 });
  await phone.screenshot({ path: "test-results/phone/off.png" });

  await phoneContext.close();
  expect(errors).toEqual([]);
  expect(refused).toEqual(["403 POST /api/phone/pair"]); // only the wrong PIN
  expect(phoneErrors.filter((e) => !/Failed to load resource|ERR_CONNECTION_REFUSED|ERR_INCOMPLETE_CHUNKED_ENCODING|Failed to fetch/.test(e))).toEqual([]);
});
