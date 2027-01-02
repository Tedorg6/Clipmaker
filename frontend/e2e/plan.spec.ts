// Section 9 of the third brief: the Plan. Drag clips from Ready onto the week, move them, plan one with the
// keyboard, the rules (posts a day) refusing a time, the month view, and Ask first: the notification's link
// opens the approval page, nothing goes out before the OK, and after it the post goes out once at its time.
// The plan's clock is moved forward with test-clock.json (read only when the test server sets
// CLIPMAKER_TEST_CLOCK); the platforms are the fake ones on this computer.
import { rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { FAKE_PLATFORMS_PORT } from "./ports";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/New_York" });

const FAKE = `http://127.0.0.1:${FAKE_PLATFORMS_PORT}`;
const CLOCK = join(process.env.CLIPMAKER_E2E_DATA ?? "", "test-clock.json");

/** Move the plan's clock so that it reads `at` (UTC seconds) now. */
function setClock(at: number | null) {
  if (at === null) rmSync(CLOCK, { force: true });
  else writeFileSync(CLOCK, JSON.stringify({ offset: at - Date.now() / 1000 }));
}

async function connectFacebook(request: APIRequestContext) {
  expect((await request.post(`${FAKE}/_control`, { data: { reset: true } })).ok()).toBe(true);
  for (const p of ["youtube", "instagram", "facebook", "tiktok"]) expect((await request.post(`/api/accounts/${p}/disconnect`)).ok()).toBe(true);
  await request.put("/api/accounts/facebook/app", { data: { client_id: "1122334455", client_secret: "fake-meta-app-secret" } });
  const out = await (await request.post("/api/accounts/facebook/token", { data: { token: "EAAfakeShortLivedFacebookUserToken01" } })).json();
  if (out.account?.status !== "connected") await request.post("/api/accounts/facebook/page", { data: { page_id: out.pages[0].id } });
  expect((await (await request.get("/api/accounts/facebook")).json()).status).toBe("connected");
}

function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

const card = (page: Page, day: string) => page.locator(`[data-day="${day}"] [data-post]`);

test("plan by dragging, moving and the keyboard; the rules; and approving from the notification's link", async ({ page, request }) => {
  test.setTimeout(600_000);
  const errors = watchForErrors(page);
  setClock(null);
  await connectFacebook(request);
  await request.put("/api/plan/rules/facebook", { data: { posts_per_day: 1, gap_minutes: 180, quiet_start: "23:00", quiet_end: "08:00", days_off: [] } });

  try {
    await page.goto("/");
    await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
    await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
    await waitForClips(page);
    await waitForAllClips(page);
    await page.getByRole("radiogroup", { name: "Who owns this video?" }).getByRole("radio", { name: "Mine", exact: true }).click();
    await expect(page.getByText("You said this video is yours.")).toBeVisible();

    // The Plan, in this computer's time zone (the browser's, sent by the page).
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Plan" }).click();
    await expect(page).toHaveURL(/\/plan$/);
    await expect(page.getByRole("heading", { name: "Plan", level: 1 })).toBeVisible();
    await expect(page.getByText(/Times are in America\/New York, this computer's time zone/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Nothing planned." })).toBeVisible();

    // Two days ahead in the week shown (the next week when this one is nearly over).
    const week = await (await request.get("/api/plan?view=week")).json();
    let days = (week.days as { date: string }[]).map((d) => d.date).filter((d) => d > week.today);
    if (days.length < 2) {
      await page.getByRole("button", { name: "Next week" }).click();
      days = [addDays(week.start, 7), addDays(week.start, 8)];
    }
    const [dayA, dayB] = days;
    await expect(page.locator(`[data-day="${dayA}"]`)).toBeVisible();

    const tray = page.getByRole("region", { name: "Ready" });
    await tray.getByLabel("Clips for", { exact: true }).selectOption("facebook");
    const ready = tray.getByRole("list", { name: "Clips ready for Facebook" }).getByRole("listitem");
    await expect(ready.first()).toBeVisible();
    const firstTitle = (await ready.first().locator("p").first().textContent())!.trim();
    const readyCount = await ready.count();

    // Drag onto a suggested time.
    const slot = page.locator(`[data-slot="${dayA} 13:00"]`);
    await expect(slot).toContainText("1:00 pm");
    await ready.first().dragTo(slot);
    await expect(page.getByText(new RegExp(`is planned for .*1:00 pm`))).toBeVisible();
    await expect(card(page, dayA)).toHaveCount(1);
    await expect(card(page, dayA)).toContainText(firstTitle);
    await expect(card(page, dayA)).toContainText("Planned");
    await expect(page.getByRole("heading", { name: "Nothing planned." })).toBeHidden();
    await expect(ready).toHaveCount(readyCount - 1);

    // Drag the card onto another day: it takes that day's first free time.
    await card(page, dayA).dragTo(page.locator(`[data-day="${dayB}"]`).getByRole("heading"));
    await expect(card(page, dayB)).toHaveCount(1);
    await expect(card(page, dayA)).toHaveCount(0);
    await expect(card(page, dayB)).toContainText("1:00 pm");
    const postId = Number(await card(page, dayB).getAttribute("data-post"));

    // With the keyboard: Plan… on a clip. One post a day is the rule, so that day is refused first.
    const second = ready.first();
    const secondTitle = (await second.locator("p").first().textContent())!.trim();
    await second.getByRole("button", { name: /^Plan “/ }).click();
    const dialog = page.getByRole("dialog", { name: `Plan “${secondTitle}” for Facebook` });
    await expect(dialog.getByText(/The next free time for Facebook is/)).toBeVisible();
    await dialog.getByLabel("Day").fill(dayB);
    await dialog.getByLabel("Time").fill("20:00");
    await dialog.getByRole("button", { name: "Add to plan" }).click();
    await expect(dialog.getByRole("alert")).toContainText("the rules allow 1 a day");
    await dialog.getByRole("button", { name: "Cancel" }).click();

    // Two a day for Facebook, in the rules; then the same time fits.
    await page.getByRole("button", { name: "Rules" }).click();
    const rules = page.getByRole("dialog", { name: "Rules for the plan" });
    await rules.getByRole("radiogroup", { name: "Platform" }).getByRole("radio", { name: "Facebook" }).click();
    await rules.getByLabel("Posts a day").selectOption("2");
    await expect(rules.getByText("Facebook allows 30; ClipMaker stays below that.")).toBeVisible();
    await page.screenshot({ path: "test-results/plan/plan-rules.png" });
    await rules.getByRole("button", { name: "Save for Facebook" }).click();
    await expect(page.getByText("Saved the rules for Facebook.")).toBeVisible();
    await rules.getByRole("button", { name: "Close" }).click();

    await second.getByRole("button", { name: /^Plan “/ }).click();
    await dialog.getByLabel("Day").fill(dayB); // typed before the next free time arrives: it stays
    await dialog.getByLabel("Time").fill("20:00");
    await expect(dialog.getByText(/The next free time for Facebook is/)).toBeVisible();
    await expect(dialog.getByLabel("Day")).toHaveValue(dayB);
    await dialog.getByRole("button", { name: "Add to plan" }).click();
    await expect(dialog).toBeHidden();
    await expect(card(page, dayB)).toHaveCount(2);
    await expect(card(page, dayB).last()).toContainText("8:00 pm");
    await page.mouse.move(0, 0);
    await page.screenshot({ path: "test-results/plan/plan-week.png" });
    await expectAccessible(page, "Plan, week");

    // The month: the same posts, smaller.
    await page.getByRole("radiogroup", { name: "Show" }).getByRole("radio", { name: "Month" }).click();
    await expect(page.locator(`[data-day="${dayB}"] [data-post]`)).toHaveCount(2);
    await page.screenshot({ path: "test-results/plan/plan-month.png" });
    await expectAccessible(page, "Plan, month");
    await page.getByRole("radiogroup", { name: "Show" }).getByRole("radio", { name: "Week" }).click();

    // The two clips share most of their words, so the second would block approving the first (the duplicate
    // check): take it off the plan with its menu.
    await card(page, dayB).last().getByRole("button", { name: `More for “${secondTitle}”` }).click();
    await page.getByRole("menuitem", { name: "Remove from the plan" }).click();
    await expect(page.getByText("Removed from the plan.")).toBeVisible();
    await expect(card(page, dayB)).toHaveCount(1);

    // Ask first: 20 minutes before its time, ClipMaker asks (in the desktop app, a notification whose link is
    // /approve/<id>); the Plan link gets a dot and the card waits for the OK.
    const planned = (await (await request.get(`/api/posts/${postId}/approval`)).json()).post.planned_at as number;
    setClock(planned - 20 * 60);
    await expect.poll(async () => (await (await request.get(`/api/posts/${postId}/approval`)).json()).post.needs_ok, { timeout: 30_000 }).toBe(true);
    await page.reload();
    const planLink = page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: /Plan/ });
    await expect(planLink).toContainText("(needs you)");
    await expect(page.locator(`[data-post="${postId}"]`)).toContainText("Waiting for your OK");

    // Past its time without an answer: it doesn't go out.
    setClock(planned + 30);
    await page.waitForTimeout(5_000);
    expect((await (await request.get(`/api/posts/${postId}/approval`)).json()).post.state).toBe("planned");
    setClock(planned - 20 * 60);

    // The notification's link.
    await page.goto(`/approve/${postId}`);
    await expect(page.getByRole("heading", { name: "Post to Facebook Reels?" })).toBeVisible();
    await expect(page.getByText("Still making the file and checking it…")).toBeHidden({ timeout: 180_000 });
    // The disclosure questions are asked the first time, in the Post panel: Edit goes there.
    await expect(page.getByRole("alert")).toContainText("Disclosures");
    await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();
    await page.getByRole("link", { name: "Edit" }).click();
    await expect(page).toHaveURL(/\/clip\/\d+\/post\/facebook$/);
    const panel = page.getByRole("tabpanel");
    await expect(panel.getByText(/^Planned for /)).toBeVisible();
    await panel.getByRole("checkbox", { name: /These answers are right/ }).check();
    await expect(panel.getByRole("button", { name: "Approve" })).toBeVisible();
    await panel.getByText(/^Planned for /).scrollIntoViewIfNeeded();
    await page.screenshot({ path: "test-results/plan/post-panel-planned.png" });
    await page.goBack();
    await expect(page).toHaveURL(new RegExp(`/approve/${postId}$`));
    const approve = page.getByRole("button", { name: "Approve" });
    await expect(approve).toBeEnabled({ timeout: 30_000 });
    await expect(page.getByText("It won't go out without your OK.")).toBeVisible();
    await page.screenshot({ path: "test-results/plan/approve.png" });
    await expectAccessible(page, "Approval page");
    await approve.click();
    await expect(page.getByText("Approved.", { exact: true }).first()).toBeVisible();
    expect((await (await request.get(`/api/posts/${postId}/approval`)).json()).post.state).toBe("planned");

    // At its time it goes out, once.
    setClock(planned + 5);
    await expect.poll(async () => (await (await request.get(`/api/posts/${postId}/approval`)).json()).post.state, { timeout: 120_000 }).toBe("posted");
    const published = (await (await request.post(`${FAKE}/_control`, { data: {} })).json()).published as [string, string][];
    expect(published.filter(([p]) => p === "facebook")).toHaveLength(1);
    // It shows on the day it went out (the real one: the test clock is put back first).
    setClock(null);
    await page.goto("/plan");
    await expect(page.locator(`[data-post="${postId}"]`)).toContainText("Posted");
    await page.screenshot({ path: "test-results/plan/plan-posted.png" });

    // On a phone the plan fits, without the tray.
    await page.setViewportSize({ width: 390, height: 844 });
    await expectFitsWidth(page, "The plan on a phone");
    await page.screenshot({ path: "test-results/plan/plan-phone.png", fullPage: true });
  } finally {
    // Leave nothing planned and the clock as it was, for the tests after this one.
    setClock(null);
    const left = await (await request.get("/api/plan?view=month")).json();
    for (const c of left.cards as { post: { id: number; state: string } }[]) {
      if (c.post.state === "planned") await request.delete(`/api/posts/${c.post.id}/plan`);
    }
    const next = await (await request.get(`/api/plan?view=month&start=${addDays(left.month_start, 40)}`)).json();
    for (const c of next.cards as { post: { id: number; state: string } }[]) {
      if (c.post.state === "planned") await request.delete(`/api/posts/${c.post.id}/plan`);
    }
    await request.put("/api/plan/rules/facebook", { data: { posts_per_day: 1, gap_minutes: 180, quiet_start: "23:00", quiet_end: "08:00", days_off: [] } });
  }
  // The one refusal on purpose: the time the rules refused (409 from /api/plan).
  expect(errors.filter((e) => !/status of 409 \(Conflict\) \(http:\/\/127\.0\.0\.1:\d+\/api\/plan\)/.test(e))).toEqual([]);
});
