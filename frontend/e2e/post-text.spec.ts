// Section 5.3 of the third brief: the text that goes with a post. Per platform a title (YouTube), a caption and
// hashtags within that platform's limits, with counters; tones; one piece at a time; saved hashtag sets; editable,
// saved as you type, over-long text kept (and flagged); copy a piece or everything.
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { expectAccessible, expectFitsWidth, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 }, permissions: ["clipboard-read", "clipboard-write"] });

type PostText = { title: string; caption: string; hashtags: { tag: string; kind: string }[]; tone: string };

async function openPostText(page: Page) {
  // The first clip card's own button: two clips can share a title (an earlier test may have made one).
  const card = page.locator("article").filter({ has: page.locator("h3, h2") }).first();
  const title = (await card.locator("h3, h2").first().textContent())!.trim();
  await card.getByRole("button", { name: `More for ${title}` }).click();
  await page.getByRole("menuitem", { name: "Post text…" }).click();
  const dialog = page.getByRole("dialog", { name: "Post text" });
  await expect(dialog).toBeVisible();
  return dialog;
}

test("post text for each platform, within its limits, editable and copyable", async ({ page, request }) => {
  test.setTimeout(300_000);
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByLabel("Choose video files").setInputFiles(join(MEDIA, "talk.mp4"));
  await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
  await waitForClips(page);
  await waitForAllClips(page);
  const projectUrl = page.url();
  const clipId = Number((await page.getByRole("link", { name: "Edit" }).first().getAttribute("href"))!.split("/").pop());
  const saved = async (platform: string): Promise<PostText> =>
    (await (await request.get(`/api/clips/${clipId}/post-text/${platform}`)).json()) as PostText;

  const dialog = await openPostText(page);
  // YouTube first: a title, a description and hashtags, made free from the clip's own words.
  const title = dialog.getByLabel("Title");
  await expect(title).not.toHaveValue("");
  await expect(dialog.getByText(/^\d+ \/ 100 characters$/)).toBeVisible();
  const caption = dialog.getByLabel("Description");
  await expect(caption).not.toHaveValue("");
  await expect(dialog.getByText(/ \/ 5,000 bytes with the hashtags$/)).toBeVisible();
  const tags = dialog.getByRole("list", { name: "Hashtags in this post" }).getByRole("listitem");
  await expect(tags.filter({ hasText: "#Shorts" })).toHaveCount(1);
  await expect(dialog.getByText("Made from this clip's own words", { exact: false })).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Where this comes from" })).toHaveAttribute("href", /^https:\/\/(developers|support)\.google\.com\//);
  await expectAccessible(page, "Post text, YouTube");

  // A title that's too long is kept as typed, and the counter says by how much.
  const long = "Why sourdough bread tastes better than anything you can buy in a shop, and how to bake it at home today";
  await title.fill(long);
  await expect(dialog.getByText(`${long.length} / 100 characters · ${long.length - 100} too many`)).toBeVisible();
  await expect.poll(async () => (await saved("youtube")).title).toBe(long);
  await title.fill("Why sourdough tastes better");
  await expect.poll(async () => (await saved("youtube")).title).toBe("Why sourdough tastes better");

  // Another tone for one piece: only the caption changes.
  const before = await saved("youtube");
  await dialog.getByRole("radio", { name: "Professional" }).click();
  await dialog.getByRole("button", { name: "New description" }).click();
  await expect.poll(async () => (await saved("youtube")).tone).toBe("professional");
  const after = await saved("youtube");
  expect(after.title).toBe(before.title);
  expect(after.hashtags).toEqual(before.hashtags);
  await expect(caption).toHaveValue(after.caption);

  // Hashtags: typed ones become #CamelCase; remove one; save them as a set and add the set back.
  await dialog.getByPlaceholder("Add a hashtag").fill("home baking");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(tags.filter({ hasText: "#HomeBaking" })).toHaveCount(1);
  await dialog.getByText("Saved hashtag sets").click();
  await dialog.getByLabel("Save these hashtags as a set").fill("Baking");
  await dialog.getByRole("button", { name: "Save set" }).click();
  await expect(page.getByText("Saved the set “Baking”.")).toBeVisible();
  await dialog.getByRole("button", { name: "Remove #HomeBaking" }).click();
  await expect(tags.filter({ hasText: "#HomeBaking" })).toHaveCount(0);
  await dialog.getByRole("list", { name: "Saved hashtag sets" }).getByRole("button", { name: "Add “Baking”" }).click();
  await expect(tags.filter({ hasText: "#HomeBaking" })).toHaveCount(1);
  await expect.poll(async () => (await saved("youtube")).hashtags.map((t) => t.tag)).toContain("#HomeBaking");

  // Copy everything: the title, then the description with its hashtags.
  await dialog.getByRole("button", { name: "Copy everything" }).click();
  await expect(page.getByText("Copied the text for YouTube.")).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  const yt = await saved("youtube");
  expect(copied).toBe([yt.title, yt.caption, yt.hashtags.map((t) => t.tag).join(" ")].join("\n\n"));
  await page.screenshot({ path: "test-results/post-text/youtube.png" });

  // Instagram: no title, a caption of 2,200 characters and at most 5 hashtags.
  await dialog.getByRole("radio", { name: "Instagram" }).click();
  await expect(dialog.getByLabel("Caption")).not.toHaveValue("");
  await expect(dialog.getByLabel("Title")).toHaveCount(0);
  await expect(dialog.getByText(/^\d \/ 5 hashtags$/)).toBeVisible();
  await expect(dialog.getByText(/ \/ 2,200 characters with the hashtags$/)).toBeVisible();
  expect((await saved("instagram")).hashtags.length).toBeLessThanOrEqual(5);
  await page.screenshot({ path: "test-results/post-text/instagram.png" });

  // TikTok is posted by hand; Facebook needs a Page.
  await dialog.getByRole("radio", { name: "TikTok" }).click();
  await expect(dialog.getByText("You post to TikTok yourself", { exact: false })).toBeVisible();
  await dialog.getByRole("radio", { name: "Facebook" }).click();
  await expect(dialog.getByText("Posting here needs a Facebook Page.")).toBeVisible();
  await expectAccessible(page, "Post text, Facebook");
  await dialog.getByRole("button", { name: "Done" }).click();

  // The same text is in the editor's export panel.
  await page.goto(`/clip/${clipId}`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.getByRole("button", { name: "Export clip" }).click();
  const panel = page.getByRole("dialog", { name: "Export clip" });
  await panel.getByRole("tab", { name: "Post text" }).click();
  await panel.getByRole("radio", { name: "YouTube" }).click();
  await expect(panel.getByLabel("Title")).toHaveValue("Why sourdough tastes better");

  // On a phone the dialog fits the screen.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(projectUrl);
  await waitForClips(page);
  const phone = await openPostText(page);
  await expect(phone.getByLabel("Title")).toHaveValue("Why sourdough tastes better");
  await expectFitsWidth(page, "Post text on a phone");
  await page.screenshot({ path: "test-results/post-text/phone.png", fullPage: true });
  expect(errors).toEqual([]);
});
