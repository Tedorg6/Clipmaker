// Motion and layout in the editor: speed with natural-pitch voices, a punch-in, a held frame, Facecam +
// gameplay's boxes, a gradient around the whole picture, picture in picture dragged on the preview, a key in
// Advanced mode, and the Media drawer (a picture as a piece, another moment of the same video), then an export
// that keeps all of it.
import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";
import { deflateSync } from "node:zlib";
import { expectAccessible, MEDIA, waitForAllClips, waitForClips, watchForErrors } from "./helpers";

type Item = { id: string; speed: number; keepPitch: boolean; freeze?: boolean; assetId: string; effects?: { id: string }[];
  keyframes?: Record<string, unknown[]>; layout: { mode: string }; transform: { x: number; y: number } };
type Track = { kind: string; main?: boolean; items: Item[] };

/** A small PNG made here (a warm gradient), so the test needs no picture file of its own. */
function png(w: number, h: number): Buffer {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (b: Buffer) => {
    let c = 0xffffffff;
    for (const x of b) c = crcTable[(c ^ x) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type: string, data: Buffer) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
    const sum = Buffer.alloc(4);
    sum.writeUInt32BE(crc(body));
    return Buffer.concat([len, body, sum]);
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(w, 0);
  head.writeUInt32BE(h, 4);
  head[8] = 8; // bits per channel
  head[9] = 2; // RGB
  const rows = Buffer.alloc((w * 3 + 1) * h);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const o = y * (w * 3 + 1) + 1 + x * 3;
      rows[o] = 240;
      rows[o + 1] = Math.round(80 + (140 * x) / w);
      rows[o + 2] = Math.round(40 + (120 * y) / h);
    }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", head), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]);
}

/** Arrow keys and Delete act on the editor, not on whatever control was last clicked. */
const unfocus = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

test("speed, punch-ins, held frames, layouts, picture in picture, keys and the Media drawer", async ({ page, request }) => {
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
  const saved = async () => {
    await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
    return (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document as { canvas: { width: number; height: number; background: { type: string; color: string; color2: string } }; tracks: Track[] };
  };
  const pieces = page.getByRole("button", { name: /^Piece \d+,/ });

  // Speed: one and a half times, and the voices keep their pitch.
  await page.getByRole("button", { name: /^Piece 1,/ }).click();
  await page.getByRole("radio", { name: "1.5×" }).click();
  await expect(page.getByRole("switch", { name: "Keep voices at their natural pitch" })).toBeChecked();

  // One second in: a punch-in, then the frame there held for a second.
  await unfocus(page);
  await page.keyboard.press("Shift+ArrowRight");
  await page.getByRole("button", { name: "Punch in at the playhead" }).click();
  await page.getByRole("button", { name: "Hold the frame at the playhead" }).click();
  await expect(page.getByRole("heading", { name: "Held frame" })).toBeVisible();
  await expect(page.getByText("One frame of the video, standing still. It plays no sound.")).toBeVisible();
  await expect(pieces).toHaveCount(3);
  await expectAccessible(page, "Editor, a held frame");

  // Facecam + gameplay: two boxes over the video, moved with the keyboard, then swapped.
  await page.getByRole("button", { name: /^Piece 1,/ }).click();
  await page.getByRole("radiogroup", { name: "Layout" }).getByRole("radio", { name: "Facecam + gameplay" }).click();
  const cam = page.getByRole("slider", { name: "Facecam box" });
  await expect(cam).toBeVisible();
  await expect(page.getByRole("slider", { name: "Game box" })).toBeVisible();
  const before = await cam.getAttribute("aria-valuetext");
  await cam.focus();
  await page.keyboard.press("ArrowRight");
  await expect(cam).not.toHaveAttribute("aria-valuetext", before ?? "");
  await page.getByRole("button", { name: "Swap top and bottom" }).click();
  await expectAccessible(page, "Editor, facecam and game boxes");

  // Whole picture over a gradient, on the third piece.
  await page.getByRole("button", { name: /^Piece 3,/ }).click();
  await page.getByRole("radiogroup", { name: "Layout" }).getByRole("radio", { name: "Whole picture" }).click();
  await page.getByRole("radio", { name: "Gradient" }).click();
  await expect(page.getByText("Top color")).toBeVisible();

  // Picture in picture: it shows on its own lane; Delete takes it away, undo brings it back.
  await page.getByRole("button", { name: "Add picture in picture" }).click();
  const inset = page.getByRole("button", { name: /^Inset, From / });
  await expect(inset).toBeVisible();
  await expect(page.getByRole("heading", { name: "Picture in picture" })).toBeVisible();
  await unfocus(page);
  await page.keyboard.press("Delete");
  await expect(inset).toHaveCount(0);
  await page.keyboard.press("Control+z");
  await expect(inset).toBeVisible();

  // Drag it on the preview (the playhead over it, at three seconds): it moves, and stays selected.
  await unfocus(page);
  await page.keyboard.press("Shift+ArrowRight");
  await page.keyboard.press("Shift+ArrowRight");
  let doc = await saved();
  const placed = doc.tracks.find((t) => t.kind === "video" && !t.main)!.items[0];
  const frame = (await page.locator("[data-preview-frame]").boundingBox())!;
  const k = frame.width / doc.canvas.width;
  const [x0, y0] = [frame.x + placed.transform.x * doc.canvas.width * k, frame.y + placed.transform.y * doc.canvas.height * k];
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  await page.mouse.move(x0 - frame.width * 0.2, y0 + frame.height * 0.25, { steps: 8 });
  await page.mouse.up();
  doc = await saved();
  const moved = doc.tracks.find((t) => t.kind === "video" && !t.main)!.items[0];
  expect(moved.transform.x).toBeLessThan(placed.transform.x - 0.1);
  expect(moved.transform.y).toBeGreaterThan(placed.transform.y + 0.1);
  await expect(page.getByRole("heading", { name: "Picture in picture" })).toBeVisible();

  // Advanced: a size key on the first piece at the playhead.
  await page.getByRole("radio", { name: "Advanced" }).click();
  await page.getByRole("button", { name: /^Piece 1,/ }).click();
  await unfocus(page);
  await page.keyboard.press("Home");
  await page.getByRole("button", { name: "Add a size key at the playhead" }).click();
  await expect(page.getByText("1 key", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Take away the size key at the playhead" })).toBeVisible();
  await page.getByRole("radio", { name: "Simple" }).click();

  // The Media drawer: the permission line, a picture of my own as a piece, and another moment of this video.
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Media", exact: true }).click();
  await expect(page.getByText("Use videos and pictures you own or have permission to use.")).toBeVisible();
  await page.locator('#studio-drawer input[type="file"][accept*="png"]').setInputFiles({ name: "poster.png", mimeType: "image/png", buffer: png(320, 180) });
  const pictures = page.getByRole("region", { name: "My pictures" });
  await expect(pictures.getByText("poster", { exact: true })).toBeVisible({ timeout: 30_000 });
  await pictures.getByRole("button", { name: "Add as a piece" }).click();
  await expect(pieces).toHaveCount(4, { timeout: 30_000 });
  await page.getByRole("button", { name: /^Add \d+:\d\d\.\d as a piece$/ }).click();
  await expect(pieces).toHaveCount(5);
  await expectAccessible(page, "Editor, Media drawer");

  doc = await saved();
  const main = doc.tracks.find((t) => t.main)!.items;
  expect(main[0]).toMatchObject({ speed: 1.5, keepPitch: true, layout: { mode: "split" } });
  expect(main[0].keyframes?.scale).toHaveLength(1);
  expect(main[1].freeze).toBe(true);
  expect(main.flatMap((it) => it.effects ?? []).some((e) => e.id === "punch-in")).toBe(true);
  expect(main[2].layout.mode).toBe("fit");
  expect(doc.canvas.background.type).toBe("gradient");
  expect(doc.canvas.background.color).not.toBe(doc.canvas.background.color2);
  expect(main[3].assetId).not.toBe("src");
  expect(main[4].assetId).toBe("src");

  await page.getByRole("button", { name: "Export clip" }).click();
  await expect(page.getByText("Exported. The clip is ready to download.")).toBeVisible({ timeout: 240_000 });
  expect(errors).toEqual([]);
});
