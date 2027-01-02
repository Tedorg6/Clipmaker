// Section 8 of the third brief: the Post panel. Pre-flight checks, Post now, status, duplicate protection, the
// TikTok post helper and export packs. Everything talks to the fake platforms on this computer
// (tests/fake_platforms.py, started with the test server): a real platform is never contacted.
import { join } from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { FAKE_PLATFORMS_PORT } from "./ports";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 1000 }, permissions: ["clipboard-read", "clipboard-write"] });

const FAKE = `http://127.0.0.1:${FAKE_PLATFORMS_PORT}`;
const IG_TOKEN = "IGAAfakeLongLivedInstagramToken0001";

type Control = { published: [string, string][]; yt_videos: { privacy: string; title: string }[]; ig_media: unknown[] };
const control = async (request: APIRequestContext): Promise<Control> => (await request.post(`${FAKE}/_control`, { data: {} })).json();

/** YouTube through its sign-in (the fake consent page), Instagram with a pasted token. */
async function connect(request: APIRequestContext) {
  expect((await request.post(`${FAKE}/_control`, { data: { reset: true } })).ok()).toBe(true);
  for (const p of ["youtube", "instagram", "facebook", "tiktok"]) expect((await request.post(`/api/accounts/${p}/disconnect`)).ok()).toBe(true);
  await request.put("/api/accounts/youtube/app", { data: { client_id: "1234-fake.apps.googleusercontent.com", client_secret: "GOCSPX-fake-secret-value" } });
  const started = await (await request.post("/api/accounts/youtube/sign-in")).json();
  const consent = await (await request.get(started.auth_url)).text();
  const allow = /id="allow" href="([^"]+)"/.exec(consent)![1].replace(/&amp;/g, "&");
  await request.get(allow);
  await expect.poll(async () => (await (await request.get("/api/accounts/youtube/sign-in")).json()).status, { timeout: 20_000 }).toBe("done");
  expect((await request.post("/api/accounts/instagram/token", { data: { token: IG_TOKEN } })).ok()).toBe(true);
}

/** The checks have run on the finished file (nothing is still being made or measured). */
async function checked(page: Page) {
  const list = page.getByRole("tabpanel").getByRole("list").last();
  await expect(page.getByLabel("The file that will be posted")).toBeVisible({ timeout: 180_000 });
  await expect(page.getByRole("tabpanel").getByText("Checking…")).toBeHidden({ timeout: 120_000 });
  return list;
}

test("check, post once to YouTube and Instagram, hand TikTok over, and never post twice", async ({ page, request }) => {
  test.setTimeout(600_000);
  const errors = watchForErrors(page);
  await connect(request);

  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const projectUrl = page.url();

  // Nobody has said who owns the video yet: posting warns about it.
  const owner = page.getByRole("radiogroup", { name: "Who owns this video?" });
  await expect(owner).toBeVisible();
  await expect(owner.getByRole("radio", { checked: true })).toHaveCount(0);

  // The best clip has its own Post button.
  await page.getByRole("link", { name: "Post", exact: true }).click();
  await expect(page).toHaveURL(/\/clip\/\d+\/post$/);
  const clipId = Number(page.url().split("/")[4]);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Post");
  const tabs = page.getByRole("tablist", { name: "Where to post" });
  await tabs.getByRole("tab", { name: "YouTube" }).click();
  await expect(page.getByText("Posting other people's content without permission can get your account penalized or removed.")).toBeVisible();
  await expect(page.getByText("You haven't said who owns this video yet.")).toBeVisible();

  let checks = await checked(page);
  await expect(checks.getByText("Rights.", { exact: false })).toBeVisible();
  // The disclosures start at No and have to be confirmed the first time.
  const panel = page.getByRole("tabpanel");
  await expect(panel.getByRole("switch", { name: "Made for kids" })).toHaveAttribute("aria-checked", "false");
  const postNow = panel.getByRole("button", { name: "Post now" });
  await expect(postNow).toBeDisabled();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "test-results/posting/post-youtube-checks.png", fullPage: true });
  await expectAccessible(page, "Post panel, YouTube");

  await panel.getByRole("checkbox", { name: /These answers are right/ }).check();
  await panel.getByRole("radiogroup", { name: "Who can watch" }).getByRole("radio", { name: "People with the link" }).click();
  await expect(postNow).toBeEnabled({ timeout: 30_000 });
  await postNow.click();
  const confirm = page.getByRole("dialog", { name: "Post to YouTube now?" });
  await expect(confirm).toContainText("It goes up as unlisted on Maker Studio");
  await confirm.getByRole("button", { name: "Post now" }).click();
  const status = panel.getByRole("status").filter({ hasText: /Posted|Sending|Waiting|Checking|Processing/ }).first();
  await expect(panel.getByRole("link", { name: "Open on YouTube" })).toBeVisible({ timeout: 60_000 });
  await expect(status).toContainText("Posted");
  await expect(panel.getByRole("button", { name: "Post now" })).toHaveCount(0);
  await expect(tabs.getByRole("tab", { name: /YouTube · Posted/ })).toBeVisible();
  let sent = await control(request);
  expect(sent.yt_videos.map((v) => v.privacy)).toEqual(["unlisted"]);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "test-results/posting/post-youtube-posted.png", fullPage: true });

  // Asking again through the API is refused: one post per clip per place.
  const yt = await (await request.get(`/api/clips/${clipId}/post/youtube`)).json();
  const again = await request.post(`/api/posts/${yt.post.id}/publish`);
  expect(again.status()).toBe(409);
  expect((await again.json()).detail.code).toBe("already_posted");

  // Instagram: its own settings, then posted once.
  await tabs.getByRole("tab", { name: "Instagram" }).click();
  checks = await checked(page);
  await expect(panel.getByText("Instagram covers come from a frame of the video")).toBeVisible();
  await panel.getByRole("switch", { name: "Allow comments" }).click();
  await expect(panel.getByRole("switch", { name: "Allow comments" })).toHaveAttribute("aria-checked", "false");
  await panel.getByRole("checkbox", { name: /These answers are right/ }).check();
  await expect(panel.getByRole("button", { name: "Post now" })).toBeEnabled({ timeout: 30_000 });
  await panel.getByRole("button", { name: "Post now" }).click();
  await page.getByRole("dialog", { name: "Post to Instagram now?" }).getByRole("button", { name: "Post now" }).click();
  await expect(panel.getByRole("link", { name: "Open on Instagram" })).toBeVisible({ timeout: 90_000 });
  sent = await control(request);
  expect(sent.published.filter(([p]) => p === "instagram")).toHaveLength(1);

  // TikTok: ClipMaker never uploads there. An export pack, TikTok's own page, then "I posted it".
  await tabs.getByRole("tab", { name: "TikTok" }).click();
  await checked(page);
  await expect(panel.getByText("TikTok only lets audited apps post, so you finish this one", { exact: false })).toBeVisible();
  await expect(panel.getByRole("link", { name: "Open TikTok's upload page" })).toHaveAttribute("href", "https://www.tiktok.com/tiktokstudio/upload");
  await panel.getByRole("button", { name: "Export pack" }).click();
  await expect(panel.getByRole("link", { name: "Download as .zip" })).toBeVisible({ timeout: 60_000 });
  const zip = await request.get((await panel.getByRole("link", { name: "Download as .zip" }).getAttribute("href"))!);
  expect(zip.ok()).toBe(true);
  expect((await zip.body()).subarray(0, 2).toString()).toBe("PK");
  await panel.getByRole("button", { name: "Copy caption and hashtags" }).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toContain("#");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "test-results/posting/post-tiktok-helper.png", fullPage: true });
  await panel.getByRole("checkbox", { name: /These answers are right/ }).check();
  await expect(panel.getByRole("button", { name: "I posted it" })).toBeEnabled({ timeout: 30_000 });
  await panel.getByRole("button", { name: "I posted it" }).click();
  const done = page.getByRole("dialog", { name: "Posted on TikTok?" });
  await done.getByLabel(/Link to the post/).fill("http://example.com");
  await expect(done.getByRole("button", { name: "Yes, I posted it" })).toBeDisabled();
  await done.getByLabel(/Link to the post/).fill("https://www.tiktok.com/@maker/video/7400000000000000001");
  await done.getByRole("button", { name: "Yes, I posted it" }).click();
  await expect(panel.getByRole("status").filter({ hasText: "Posted by you" })).toBeVisible();
  expect((await control(request)).published.filter(([p]) => p === "tiktok")).toHaveLength(0);

  // The clip card says where it went.
  await page.goto(projectUrl);
  await expect(page.getByText("Posted on YouTube, Instagram, TikTok")).toBeVisible();
  await owner.getByRole("radio", { name: "Mine", exact: true }).click();
  await expect(page.getByText("You said this video is yours.")).toBeVisible();
  const project = await (await request.get(`/api/projects/${projectUrl.split("/").pop()}`)).json();
  expect(project.rights).toBe("mine");
  await expectAccessible(page, "Project with posted clip");

  // A narrow window: nothing sticks out sideways.
  await page.setViewportSize({ width: 375, height: 800 });
  for (const where of ["youtube", "tiktok"]) {
    await page.goto(`/clip/${clipId}/post/${where}`);
    await expect(page.getByRole("tabpanel").getByRole("heading", { name: "How posting works here" })).toBeVisible();
    await expectFitsWidth(page, `Post panel (${where}) at 375px`);
  }

  expect(errors).toEqual([]);
});

test("a test upload is asked for first and is never public", async ({ page, request }) => {
  await connect(request);
  await page.goto("/accounts");
  const youtube = page.getByRole("region", { name: "YouTube" });
  await youtube.getByRole("button", { name: "Try a test upload" }).click();
  const ask = page.getByRole("dialog", { name: "Try a test upload to YouTube?" });
  await expect(ask).toContainText("uploads it to your channel as private");
  await expectAccessible(page, "Test upload dialog");
  await ask.getByRole("button", { name: "Upload the test video" }).click();
  await expect(youtube.getByRole("status")).toContainText("Uploaded a 3-second private test video", { timeout: 60_000 });
  expect((await control(request)).yt_videos.map((v) => v.privacy)).toEqual(["private"]);
  await expect(page.getByRole("region", { name: "TikTok" }).getByRole("button", { name: "Try a test upload" })).toHaveCount(0);
});
