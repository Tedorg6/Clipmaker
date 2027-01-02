// Section 11 of the third brief: Insights. The empty state, then a made-up history of posts (tests/seed_insights.py,
// test data only) and one Instagram post that went out an hour ago: the app's own worker reads that post's first
// numbers from the fake Instagram on this computer while the test watches, and the screen shows them, the top
// posts, what's working with how sure it is, the best times, what ClipMaker is learning (a rule's switch, the Try
// new things share) and how Plan uses it, in both themes and on a narrow screen.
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

    // What ClipMaker is learning: each rule with its reason and evidence, a switch, the Try new things share, and
    // what changed since last week's snapshot (the seed saves one from the readings that existed a week ago).
    const learning = page.getByRole("region", { name: "What ClipMaker is learning" });
    await expect(learning.getByRole("heading", { name: "What changed this week" })).toBeVisible();
    await expect(learning.getByText(/^Since the week of /)).toBeVisible();
    const opens = learning.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "How it opens" }) });
    await expect(opens).toContainText(/A teaser opening has done best: about \d+% above your usual \(an estimate from \d+ posts/);
    await expect(opens.getByRole("table")).toContainText("a question opening");
    await expect(opens).toContainText("Used in: Plan's suggested next clip.");
    const use = opens.getByRole("switch", { name: "How it opens" });
    await use.click();
    await expect(use).toHaveAttribute("aria-checked", "false");
    await expect(opens).toContainText("Turned off. When on, used in:");
    await use.click();
    await expect(use).toHaveAttribute("aria-checked", "true");
    const share = learning.getByRole("textbox", { name: "Share of suggestions that try something new, typed value" });
    await share.fill("0");
    await share.press("Enter");
    await expect(learning).toContainText("Always the best so far");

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

    // Plan uses it: with Try new things at 0, next week's dashed times are the best learned ones, with the reason,
    // and the Ready tray marks the suggested next clip.
    await page.goto("/plan");
    await page.getByRole("button", { name: "Next week" }).click();
    await expect(page.getByText("your best time").first()).toBeVisible();
    await expect(page.getByText(/Dashed times are suggestions\. .+ has done best: /)).toBeVisible();
    await expect(page.getByText("Suggested next", { exact: true })).toBeVisible();
    await page.goto("/insights");
    await share.fill("20");
    await share.press("Enter");
    await expect(learning).toContainText("About 20% of suggestions try something other than the best so far");

    // A narrow screen: nothing sticks out sideways.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await expect(working.getByRole("table").first()).toBeVisible();
    await expectFitsWidth(page, "Insights at 390px");
    await page.screenshot({ path: "test-results/insights/insights-phone.png", fullPage: false });
  } finally {
    seed("--remove");
    await request.put("/api/insights/learning", { data: { explore: 0.2 } });
    await disconnectAll(request);
  }
  expect(errors).toEqual([]);
});
