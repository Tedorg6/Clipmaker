// Shared by the preview-against-export tests (parity.spec.ts, motion.spec.ts): save a document, export it, and
// take the preview's picture at exact frames of the export.
import { expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

// The preview is always this tall (CSS pixels, so 2256 at twice the pixels), whatever the editor shows around
// it: the window is made taller or shorter to fit (see fitFrame). A smaller preview has fewer pixels to draw the
// same text with, so without this the scores would follow the editor's layout (a taller timeline) and not how
// the preview draws.
export const FRAME_H = 1128;
export const FPS = 30;

export type Check = { name: string; entry: string; frame: number; region: "top" | "bottom" | "full" };
/** `detail`: how many export pixels one pixel of the editor's preview copy covers where the picture is blown up
 * (tests/parity_compare.py); such checks use the magnified colour limit. */
export type Fixture = { name: string; doc: Doc; checks: Check[]; controlFrames?: number; detail?: number };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Doc = any;

export const frameOf = (t: number) => Math.round(t * FPS);

export async function save(request: APIRequestContext, clipId: number, doc: Doc): Promise<void> {
  const { version } = await (await request.get(`/api/clips/${clipId}/timeline`)).json();
  const r = await request.put(`/api/clips/${clipId}/timeline`, { data: { document: doc, version } });
  expect(r.status(), await r.text()).toBe(200);
}

export async function exportClip(request: APIRequestContext, clipId: number, file: string): Promise<void> {
  expect((await request.post(`/api/clips/${clipId}/render`)).status()).toBe(200);
  await expect.poll(async () => {
    const c = await (await request.get(`/api/clips/${clipId}`)).json();
    if (c.status === "failed") throw new Error(`the export failed: ${JSON.stringify(c.error)}`);
    return c.status;
  }, { timeout: 280_000, intervals: [1000] }).toBe("done");
  const video = await request.get(`/api/clips/${clipId}/download`);
  writeFileSync(file, await video.body());
}

/** Makes the window taller or shorter until the preview is FRAME_H high. The timeline keeps its height, so each
 * pixel of window is one of preview, but the frame's size is rounded, so it can take a second try. */
export async function fitFrame(page: Page, frame: Locator): Promise<void> {
  const height = async () => Math.round((await frame.boundingBox())!.height);
  for (let i = 0; i < 4; i++) {
    const h = await height();
    if (h === FRAME_H) return;
    const { width, height: tall } = page.viewportSize()!;
    await page.setViewportSize({ width, height: tall + FRAME_H - h });
    await expect.poll(height, { timeout: 5_000 }).not.toBe(h);
  }
  expect(await height(), "the preview is the size it is measured at").toBe(FRAME_H);
}

export async function shoot(page: Page, clipId: number, fx: Fixture, out: string): Promise<Record<string, string>> {
  await page.goto(`/clip/${clipId}?test-hooks`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.waitForFunction((dur) => {
    const w = window as unknown as { __studio?: { ready: boolean }; __store?: { getState(): { doc: { duration: number } } } };
    return w.__studio?.ready && Math.abs((w.__store?.getState().doc.duration ?? 0) - dur) < 1e-3;
  }, fx.doc.duration);
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const frame = page.locator("[data-preview-frame]");
  // A tall canvas is sized by its height; a square or wide one is as wide as the preview column allows.
  if (fx.doc.canvas.height > fx.doc.canvas.width) await fitFrame(page, frame);
  const shots: Record<string, string> = {};
  for (const c of fx.checks) {
    await page.evaluate(async (t) => {
      type Engine = { pause(): void; seek(t: number): void; settled(): boolean; invalidate(): void; onFrame(fn: (time: number) => void): () => void };
      const s = (window as unknown as { __studio: Engine }).__studio;
      s.pause();
      s.seek(t);
      const start = performance.now();
      while (!s.settled() && performance.now() - start < 10_000) await new Promise((r) => requestAnimationFrame(r));
    }, (c.frame + 0.003) / FPS);
    await expect(page.getByText("Loading the preview")).toBeHidden();
    await page.waitForTimeout(250); // fonts, pictures and the captions catch up with the new time
    // Then one more frame drawn from scratch at this time (the layers are drawn with it), so the picture taken
    // is never one from before the seek, or one drawn before a font or picture arrived.
    await page.evaluate(async (t) => {
      type Engine = { invalidate(): void; onFrame(fn: (time: number) => void): () => void };
      const s = (window as unknown as { __studio: Engine }).__studio;
      await new Promise<void>((done) => {
        const off = s.onFrame((time) => {
          if (Math.abs(time - t) > 1e-6) return;
          off();
          done();
        });
        s.invalidate();
        setTimeout(done, 5_000);
      });
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    }, (c.frame + 0.003) / FPS);
    const file = join(out, `${c.name}-preview.png`);
    // Exactly the frame's pixels. Centred, the frame can sit half a CSS pixel off the grid (a whole pixel
    // here), and an element screenshot rounds out to whole CSS pixels: a pixel of background on each side.
    await page.screenshot({ path: file, clip: (await frame.boundingBox())! });
    shots[c.name] = file;
  }
  return shots;
}
