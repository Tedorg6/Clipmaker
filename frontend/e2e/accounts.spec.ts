// Section 7 of the third brief: the Accounts screen. Everything talks to the fake platforms on this computer
// (tests/fake_platforms.py, started with the test server): a real platform is never contacted.
import { expect, test, type APIRequestContext } from "@playwright/test";
import { FAKE_PLATFORMS_PORT } from "./ports";
import { expectAccessible, expectFitsWidth, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 1000 } });

const FAKE = `http://127.0.0.1:${FAKE_PLATFORMS_PORT}`;
const CLIENT_ID = "1234-fake.apps.googleusercontent.com";
const CLIENT_SECRET = "GOCSPX-fake-secret-value";
const IG_TOKEN = "IGAAfakeLongLivedInstagramToken0001";

async function startClean(request: APIRequestContext) {
  expect((await request.post(`${FAKE}/_control`, { data: { reset: true } })).ok()).toBe(true);
  for (const p of ["youtube", "instagram", "facebook", "tiktok"]) {
    expect((await request.post(`/api/accounts/${p}/disconnect`)).ok()).toBe(true);
    expect((await request.delete(`/api/accounts/${p}/app`)).ok()).toBe(true);
  }
}

test("connect YouTube by signing in, Instagram with a token, test, disconnect and reconnect", async ({ page, request }) => {
  const errors = watchForErrors(page);
  await startClean(request);
  await page.goto("/accounts");
  await expect(page.getByRole("heading", { name: "Accounts", level: 1 })).toBeVisible();
  for (const name of ["YouTube", "Instagram", "Facebook Page", "TikTok"]) {
    await expect(page.getByRole("region", { name })).toContainText("Not connected");
  }
  await expect(page.getByRole("region", { name: "TikTok" })).toContainText("Posting stays manual");
  await expectAccessible(page, "accounts");
  await page.screenshot({ path: "test-results/accounts/accounts-empty.png", fullPage: true });

  // YouTube: the guide, the app's details, then signing in through the browser.
  const youtube = page.getByRole("region", { name: "YouTube" });
  await youtube.getByRole("button", { name: "Connect" }).click();
  const guide = page.getByRole("dialog", { name: "Connect YouTube" });
  await expect(guide).toBeVisible();
  await guide.getByRole("checkbox", { name: /create a project for ClipMaker/ }).check();
  await guide.getByRole("checkbox", { name: /Turn on the YouTube Data API/ }).check();
  for (const link of await guide.getByRole("link").all()) {
    expect(await link.getAttribute("href")).toMatch(/^https:\/\/console\.cloud\.google\.com\//);
    expect(await link.getAttribute("rel")).toContain("noopener");
  }
  await guide.getByLabel("Client ID", { exact: true }).fill(CLIENT_ID);
  await guide.getByLabel("Client secret", { exact: true }).fill(CLIENT_SECRET);
  await expectAccessible(page, "connect guide");
  await page.screenshot({ path: "test-results/accounts/connect-youtube-guide.png" });

  const consentPage = page.context().waitForEvent("page");
  await guide.getByRole("button", { name: "Sign in with YouTube" }).click();
  const consent = await consentPage;
  await expect(guide.getByRole("status")).toContainText("Waiting for you to finish signing in");
  await consent.getByRole("link", { name: "Allow" }).click();
  await expect(consent.getByRole("heading", { name: "Connected" })).toBeVisible();
  await expect(consent.locator("body")).toContainText("Connected as Maker Studio");
  await consent.close();

  await expect(guide).toBeHidden({ timeout: 10_000 });
  await expect(youtube).toContainText("Maker Studio");
  await expect(youtube).toContainText("Connected");
  await youtube.getByRole("button", { name: "Test connection" }).click();
  await expect(youtube.getByText("Allowed to upload videos, read your channel and read your channel's statistics.")).toBeVisible();
  await expect(youtube.getByText('Found "Maker Studio".')).toBeVisible();

  // The ticks were saved, and the secret never comes back to the page.
  await youtube.getByRole("button", { name: "Disconnect" }).waitFor();
  const card = await (await request.get("/api/accounts/youtube")).json();
  expect(card.steps.filter((s: { done: boolean }) => s.done).map((s: { id: string }) => s.id)).toEqual(["project", "apis"]);
  expect(JSON.stringify(await (await request.get("/api/accounts")).json())).not.toContain(CLIENT_SECRET);
  expect(await page.content()).not.toContain(CLIENT_SECRET);

  // Instagram: a token made in the App Dashboard, pasted once.
  const instagram = page.getByRole("region", { name: "Instagram" });
  await instagram.getByRole("button", { name: "Connect" }).click();
  const igGuide = page.getByRole("dialog", { name: "Connect Instagram" });
  await expect(igGuide).toContainText("Instagram sends sign-ins only to https web addresses");
  await igGuide.getByLabel("Access token", { exact: true }).fill(IG_TOKEN);
  await igGuide.getByRole("button", { name: "Connect" }).click();
  await expect(igGuide).toBeHidden();
  await expect(instagram).toContainText("@maker.studio");
  await expect(instagram).toContainText("Creator account");
  await instagram.getByRole("button", { name: "Test connection" }).click();
  await expect(instagram.getByText("97 of 100 posts left in the last 24 hours.")).toBeVisible();
  expect(await page.content()).not.toContain(IG_TOKEN);
  await page.screenshot({ path: "test-results/accounts/accounts-connected.png", fullPage: true });

  // Disconnect YouTube: Google is asked to cancel the access, and it's deleted here.
  await youtube.getByRole("button", { name: "Disconnect" }).click();
  const confirm = page.getByRole("dialog", { name: "Disconnect YouTube?" });
  await confirm.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByText("Google has cancelled ClipMaker's access to your channel.")).toBeVisible();
  await expect(youtube).toContainText("Not connected");

  // The sign-in stops working at the platform: the card says Reconnect and the top bar shows a dot.
  await request.post(`${FAKE}/_control`, { data: { revoke_all: true } });
  await instagram.getByRole("button", { name: "Test connection" }).click();
  await expect(instagram).toContainText("Reconnect");
  await expect(instagram.getByRole("button", { name: "Reconnect" })).toBeVisible();
  await expect(instagram).toContainText("Autopilot is paused for Instagram");
  await page.goto("/accounts");
  await expect(page.getByRole("link", { name: "Accounts (needs you)" })).toBeVisible();
  await expectAccessible(page, "accounts with a problem");
  await page.screenshot({ path: "test-results/accounts/accounts-reconnect.png", fullPage: true });

  // Reconnect Instagram with a fresh token: the dot goes away.
  await request.post(`${FAKE}/_control`, { data: { ig_tokens: [IG_TOKEN] } });
  await instagram.getByRole("button", { name: "Reconnect" }).click();
  const again = page.getByRole("dialog", { name: "Reconnect Instagram" });
  await again.getByLabel("Access token", { exact: true }).fill(IG_TOKEN);
  await again.getByRole("button", { name: "Connect" }).click();
  await expect(instagram).toContainText("@maker.studio");
  await expect(page.getByRole("link", { name: "Accounts", exact: true })).toBeVisible();

  // A narrow window: the cards stack and nothing runs off the side, the guide included.
  await page.setViewportSize({ width: 400, height: 860 });
  await expectFitsWidth(page, "accounts at 400px");
  await page.screenshot({ path: "test-results/accounts/accounts-narrow.png" });
  await page.getByRole("region", { name: "Facebook Page" }).getByRole("button", { name: "Connect" }).click();
  await expectFitsWidth(page, "connect guide at 400px");
  await page.screenshot({ path: "test-results/accounts/connect-guide-narrow.png" });
  await page.getByRole("dialog", { name: "Connect Facebook Page" }).getByRole("button", { name: "Close" }).click();
  expect(errors).toEqual([]);
});

test("signing in can be denied or cancelled, and a Facebook Page is chosen", async ({ page, request }) => {
  await startClean(request);
  await request.put("/api/accounts/tiktok/app", { data: { client_id: "awfakeclientkey", client_secret: "fake-tiktok-secret" } });
  await page.goto("/accounts");
  const tiktok = page.getByRole("region", { name: "TikTok" });
  await tiktok.getByRole("button", { name: "Connect" }).click();
  const guide = page.getByRole("dialog", { name: "Connect TikTok" });
  await expect(guide.getByText("http://127.0.0.1:*/callback", { exact: true })).toBeVisible();

  const consentPage = page.context().waitForEvent("page");
  await guide.getByRole("button", { name: "Sign in with TikTok" }).click();
  const consent = await consentPage;
  await consent.getByRole("link", { name: "Deny" }).click();
  await expect(consent.locator("body")).toContainText("You didn't allow access");
  await consent.close();
  await expect(guide.getByRole("alert")).toContainText("You didn't allow access, so nothing was connected.");

  // Cancel while waiting: the listener stops.
  const second = page.context().waitForEvent("page");
  await guide.getByRole("button", { name: "Sign in with TikTok" }).click();
  await (await second).close();
  await guide.getByRole("button", { name: "Cancel" }).click();
  await expect(guide).toBeHidden();
  await expect.poll(async () => (await (await request.get("/api/accounts/tiktok/sign-in")).json()).status).toBe("none");
  await expect(tiktok).toContainText("Not connected");

  // Facebook: app details, then a user token; with two Pages, the user picks one.
  await request.post(`${FAKE}/_control`, { data: { fb_pages: [{ id: "5550001", name: "Maker's Page" }, { id: "5550002", name: "Side Project" }] } });
  const facebook = page.getByRole("region", { name: "Facebook Page" });
  await facebook.getByRole("button", { name: "Connect" }).click();
  const fb = page.getByRole("dialog", { name: "Connect Facebook Page" });
  await fb.getByLabel("App ID", { exact: true }).fill("1122334455");
  await fb.getByLabel("App secret", { exact: true }).fill("fake-meta-app-secret");
  await fb.getByLabel("User access token", { exact: true }).fill("EAAfakeShortLivedFacebookUserToken01");
  await fb.getByRole("button", { name: "Connect" }).click();
  await expect(fb.getByRole("group", { name: "Which Page should ClipMaker post to?" })).toBeVisible();
  await fb.getByRole("radio", { name: "Side Project" }).check();
  await page.screenshot({ path: "test-results/accounts/facebook-choose-page.png" });
  await fb.getByRole("button", { name: "Use this Page" }).click();
  await expect(fb).toBeHidden();
  await expect(facebook).toContainText("Side Project");
  await expect(facebook).toContainText("The Page token doesn't run out");
});
