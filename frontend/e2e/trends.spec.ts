// Section 13 of the third brief: Trends. The empty state, the niche profile in Settings (keywords, suggestions from
// the user's own video, a watched channel), Refresh with its cost shown first, trend cards with evidence from the
// fake YouTube on this computer (tests/fake_platforms.py: a made-up cooking niche where "stew" is rising), the
// library match in the talk video ("stew for dinner") and "Make clips from this", formats, ideas, the briefing
// offered only with a key, in both themes and on a narrow screen. No real platform is ever contacted.
import { join } from "node:path";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { FAKE_PLATFORMS_PORT } from "./ports";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 1000 } });

const FAKE = `http://127.0.0.1:${FAKE_PLATFORMS_PORT}`;

async function connectYouTube(request: APIRequestContext) {
  expect((await request.post(`${FAKE}/_control`, { data: { reset: true } })).ok()).toBe(true);
  for (const p of ["youtube", "instagram", "facebook", "tiktok"]) expect((await request.post(`/api/accounts/${p}/disconnect`)).ok()).toBe(true);
  await request.put("/api/accounts/youtube/app", { data: { client_id: "1234-fake.apps.googleusercontent.com", client_secret: "GOCSPX-fake-secret-value" } });
  const started = await (await request.post("/api/accounts/youtube/sign-in")).json();
  const consent = await (await request.get(started.auth_url)).text();
  const allow = /id="allow" href="([^"]+)"/.exec(consent)![1].replace(/&amp;/g, "&");
  await request.get(allow);
  await expect.poll(async () => (await (await request.get("/api/accounts/youtube/sign-in")).json()).status, { timeout: 20_000 }).toBe("done");
}

async function clearNiche(request: APIRequestContext) {
  const p = await (await request.get("/api/trends/profile")).json();
  for (const c of p.channels) await request.delete(`/api/trends/channels/${c.id}`);
  expect((await request.put("/api/trends/profile", { data: { keywords: [], language: "", region: "", alerts: false, briefing_weekly: false } })).ok()).toBe(true);
}

test("trends: niche, refresh with its cost, evidence, a library match made into a clip", async ({ page, request }) => {
  test.setTimeout(600_000);
  const errors = watchForErrors(page);
  await page.emulateMedia({ colorScheme: "dark" });
  await clearNiche(request);
  for (const p of ["youtube", "instagram", "facebook", "tiktok"]) expect((await request.post(`/api/accounts/${p}/disconnect`)).ok()).toBe(true);

  // Nothing set up yet: the designed empty state, pointing to Settings.
  await page.goto("/trends");
  await expect(page.getByRole("heading", { name: "Tell ClipMaker what your videos are about to see trends." })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Trends" })).toHaveAttribute("aria-current", "page");
  await page.screenshot({ path: "test-results/trends/trends-empty.png", fullPage: true });
  await expectAccessible(page, "Trends, empty");

  // A video of the user's own that talks about stew.
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  const projectId = Number(page.url().split("/").pop());
  await waitForClips(page);
  await waitForAllClips(page);

  await connectYouTube(request);
  expect((await request.post(`${FAKE}/_control`, { data: { trends_world: true } })).ok()).toBe(true);

  // Settings > Your niche: keywords typed, one suggested from the video, a channel to watch.
  await page.goto("/settings#niche");
  const niche = page.getByRole("region", { name: "Your niche" });
  await expect(niche).toBeVisible();
  const keywords = niche.getByRole("textbox", { name: "Keywords" });
  await keywords.fill("cooking");
  await keywords.press("Enter");
  await keywords.fill("dinner, ");
  const chips = niche.getByRole("list", { name: "Your keywords" });
  await expect(chips.getByRole("listitem")).toHaveText(["cooking", "dinner"]);
  await niche.getByRole("button", { name: "Suggest keywords from my videos" }).click();
  const suggested = niche.getByRole("list", { name: "Suggested keywords" });
  await expect(suggested.getByRole("button").first()).toBeVisible();
  const channel = niche.getByRole("textbox", { name: "Channels to watch" });
  await channel.fill("@stewstreet");
  await niche.getByRole("button", { name: "Add", exact: true }).last().click();
  await expect(niche.getByRole("list", { name: "Channels you watch" })).toContainText("Stew Street Kitchen");
  await expect(niche).toContainText("Add your Anthropic key in Settings to get a weekly Trend briefing.");
  await niche.screenshot({ path: "test-results/trends/settings-niche.png" });
  await expectAccessible(page, "Settings, Your niche");

  // Refresh shows what it uses before anything is spent.
  await page.goto("/trends");
  await page.getByRole("button", { name: "Refresh" }).click();
  const ask = page.getByRole("dialog", { name: "Refresh trends" });
  await expect(ask).toContainText(/Uses 2 of today's \d+ remaining YouTube searches \(“cooking”, “dinner”\) and a look at the 1 channel you watch\./);
  await expect(ask).toContainText("Nothing is sent to AI.");
  await expectAccessible(page, "Refresh dialog");
  await ask.getByRole("button", { name: "Refresh" }).click();
  await expect(ask).toBeHidden();

  // The rising topics, each with its evidence and when it was fetched.
  const week = page.getByRole("region", { name: "This week in your niche" });
  const cards = week.getByRole("listitem").filter({ has: page.getByRole("heading", { level: 3 }) });
  await expect(cards.getByRole("heading", { level: 3 })).toHaveText(["Stew", "Air fryer potatoes", "Miso butter"], { timeout: 60_000 });
  const stew = cards.first();
  await expect(stew).toContainText("Strong fit");
  await expect(stew).toContainText(/5 videos from 4 channels in the last 7 days, typically \d\.\d× their channel's/);
  await expect(stew).toContainText(/You talk about it in \d+ of your videos\./);
  await expect(stew.getByRole("link").first()).toHaveAttribute("href", /^https:\/\/www\.youtube\.com\/watch\?v=pub/);
  await expect(stew.getByRole("link").first()).toHaveAttribute("target", "_blank");
  await expect(stew).toContainText("Fetched just now");
  await expect(page.getByRole("region", { name: "Formats that are working" })).toContainText("Length");
  await expect(page.getByRole("region", { name: "Ideas to film next" }).getByRole("listitem").first()).toContainText("Is stew really worth it?");
  // No key: the briefing says what it needs, and nothing is sent.
  const brief = page.getByRole("region", { name: "Trend briefing" });
  await expect(brief.getByRole("button", { name: "Get a briefing" })).toBeDisabled();
  await expect(brief).toContainText("Add your Anthropic key in Settings to get a weekly Trend briefing.");
  await expect(page.getByText("Where this comes from")).toBeVisible();
  await page.screenshot({ path: "test-results/trends/trends-dark.png", fullPage: true });
  await expectAccessible(page, "Trends, dark");

  await page.emulateMedia({ colorScheme: "light" });
  await page.reload();
  await expect(cards.first()).toBeVisible();
  await page.screenshot({ path: "test-results/trends/trends-light.png", fullPage: true });
  await expectAccessible(page, "Trends, light");
  await page.emulateMedia({ colorScheme: "dark" });

  // A narrow screen: nothing wider than the window.
  await page.setViewportSize({ width: 390, height: 900 });
  await page.reload();
  await expect(cards.first()).toBeVisible();
  await expectFitsWidth(page, "Trends at 390px");
  await page.screenshot({ path: "test-results/trends/trends-390.png", fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.reload();

  // The match in the user's own video becomes a clip that starts there.
  const before = (await (await request.get(`/api/projects/${projectId}`)).json()).clips.length;
  const matches = page.getByRole("region", { name: "Matches in your library" });
  const match = matches.getByRole("listitem").first();
  await expect(match).toContainText(/stew/i);
  await match.getByRole("button", { name: "Make clips from this" }).click();
  await expect(page).toHaveURL(new RegExp(`/project/${projectId}$`));
  await expect
    .poll(async () => (await (await request.get(`/api/projects/${projectId}`)).json()).clips.length, { timeout: 180_000, intervals: [1000] })
    .toBe(before + 1);
  const made = (await (await request.get(`/api/projects/${projectId}`)).json()).clips.find((c: { reason: string }) => c.reason.includes("stew"));
  expect(made.reason).toBe("Talks about “stew”, rising in your niche this week.");
  await waitForAllClips(page);

  // Back on Trends, the match now points to the clip that was made.
  await page.goto("/trends");
  await expect(page.getByRole("region", { name: "Matches in your library" }).getByRole("link", { name: "There's a clip of this already" }).first()).toBeVisible();

  await clearNiche(request);
  expect(errors).toEqual([]);
});
