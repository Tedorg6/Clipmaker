// Section 11 of the third brief: Insights. The empty state, then a made-up history of posts (tests/seed_insights.py,
// test data only) and one Instagram post that went out an hour ago: the app's own worker reads that post's first
// numbers from the fake Instagram on this computer while the test watches, and the screen shows them, the top
// posts, what's working with how sure it is, and the best times, in both themes and on a narrow screen.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { FAKE_PLATFORMS_PORT } from "./ports";
import { expectAccessible, expectFitsWidth, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/New_York" });

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const DATA = process.env.CLIPMAKER_E2E_DATA ?? "";
const FAKE = `http://127.0.0.1:${FAKE_PLATFORMS_PORT}`;
const IG_TOKEN = "IGAAfakeLongLivedInstagramToken0001";

function seed(...args: string[]): { title: string; media_id: string } {
  const out = execFileSync("uv", ["run", "python", "-m", "tests.seed_insights", DATA, ...args], { cwd: ROOT, encoding: "utf-8" });
  return JSON.parse(out.trim().split("\n").pop()!);
}

async function disconnectAll(request: APIRequestContext) {
  for (const p of ["youtube", "instagram", "facebook", "tiktok"]) expect((await request.post(`/api/accounts/${p}/disconnect`)).ok()).toBe(true);
}

test("insights: empty, then real numbers read by the worker, findings and best times", async ({ page, request }) => {
  test.setTimeout(300_000);
  const errors = watchForErrors(page);
  await page.emulateMedia({ colorScheme: "dark" });
  expect((await request.post(`${FAKE}/_control`, { data: { reset: true } })).ok()).toBe(true);
  await disconnectAll(request);

  // Before anything has been posted (when this test runs first in a fresh data folder): the designed empty state.
  const before = await (await request.get("/api/insights/summary")).json();
  if (!before.anything_posted) {
    await page.goto("/insights");
    await expect(page.getByRole("heading", { name: "Stats appear about an hour after your first post." })).toBeVisible();
    await page.screenshot({ path: "test-results/insights/insights-empty.png", fullPage: true });
    await expectAccessible(page, "Insights, empty");
  }

  const live = seed();
  try {
    // The fake Instagram knows the live post and has numbers for it; Instagram is connected with a pasted token.
    expect((await request.post("/api/accounts/instagram/token", { data: { token: IG_TOKEN } })).ok()).toBe(true);
    const stats = { views: 160, reach: 120, likes: 14, comments: 2, shares: 3, saves: 1, avg_watch_s: 6.5, skip_rate: 38.5 };
    expect(
      (await request.post(`${FAKE}/_control`, { data: { ig_media: [{ id: live.media_id, caption: live.title, comments: true, at: 0 }], stats: { [live.media_id]: stats } } })).ok(),
    ).toBe(true);

    await page.goto("/insights");
    await expect(page.getByRole("heading", { name: "Insights", level: 1 })).toBeVisible();
    // The worker reads posts that are due by itself (an hour after posting): the live post's numbers arrive.
    const row = page.getByRole("row", { name: new RegExp(live.title) });
    await expect(async () => {
      await page.reload();
      await expect(row.getByRole("cell", { name: "160", exact: true })).toBeVisible({ timeout: 2_000 });
    }).toPass({ timeout: 60_000 });
    await expect(row).toContainText("your usual at 1 hour");
    const sent = (await (await request.post(`${FAKE}/_control`, { data: {} })).json()).calls as string[];
    expect(sent.some((c) => c.includes(`/${live.media_id}/insights`))).toBe(true);
    expect(sent.some((c) => c.includes(IG_TOKEN))).toBe(false); // the token never shows in an address the fake logged

    // Top posts: this week has the live post, with its numbers from Instagram and its score against the usual.
    const top = page.getByRole("region", { name: "Top posts" });
    const card = top.getByRole("listitem").filter({ hasText: live.title });
    await expect(card).toContainText("Instagram Reels");
    await expect(card).toContainText("Swiped past (estimate)");
    await expect(card).toContainText("39%");
    await top.getByRole("radio", { name: "This month" }).click();
    await expect(top.getByRole("listitem")).toHaveCount(5);

    // What's working: every finding says how sure it is, in words, beside its bars.
    const working = page.getByRole("region", { name: "What's working" });
    await expect(working).toContainText("From 37 posts");
    const timeOfDay = working.getByRole("table", { name: /Time of day/ });
    await expect(timeOfDay.getByRole("rowheader", { name: /evening/ })).toContainText(/High|Medium|Low|Early signal/);
    await expect(working.getByText("Early signal").first()).toBeVisible();

    // Best times: one grid per platform, with a key and a table for each.
    const times = page.getByRole("region", { name: "Best times" });
    await expect(times.getByRole("grid", { name: "Best times on YouTube Shorts" })).toBeVisible();
    await expect(times.getByRole("list", { name: "Colour key" })).toContainText("About usual");
    const yt = times.getByRole("figure").filter({ hasText: "YouTube Shorts" });
    await yt.getByRole("button", { name: "Show as a table" }).click();
    await expect(yt.getByRole("table")).toContainText("your usual");
    await yt.getByRole("button", { name: "Show as a chart" }).click();

    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: "test-results/insights/insights-dark.png", fullPage: true });
    await expectAccessible(page, "Insights, dark");
    await page.emulateMedia({ colorScheme: "light" });
    await page.evaluate(() => localStorage.setItem("clipmaker-theme", "light"));
    await page.reload();
    await expect(working.getByRole("table").first()).toBeVisible();
    await page.screenshot({ path: "test-results/insights/insights-light.png", fullPage: true });
    await expectAccessible(page, "Insights, light");
    await page.evaluate(() => localStorage.removeItem("clipmaker-theme"));

    // Check now reads at once, then waits before it may read again.
    await page.getByRole("button", { name: "Check now" }).click();
    await expect(page.getByText(/Read the numbers of \d+ posts?\.|Nothing new to read\./)).toBeVisible({ timeout: 60_000 });
    await expect(page.getByRole("button", { name: /Check again in \d+ min/ })).toBeDisabled();

    // A narrow screen: nothing sticks out sideways.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await expect(working.getByRole("table").first()).toBeVisible();
    await expectFitsWidth(page, "Insights at 390px");
    await page.screenshot({ path: "test-results/insights/insights-phone.png", fullPage: false });
  } finally {
    seed("--remove");
    await disconnectAll(request);
  }
  expect(errors).toEqual([]);
});
