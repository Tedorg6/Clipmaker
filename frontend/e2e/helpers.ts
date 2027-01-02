// Shared bits for the browser tests: where the test videos are, and a tiny web server that hands them
// out the way a video site's direct link would (with resumable downloads).
import { createReadStream, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { deflateSync } from "node:zlib";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const MEDIA = join(process.env.CLIPMAKER_E2E_DATA ?? "", "e2e-media");

export async function serveMedia(): Promise<{ url: (name: string) => string; close: () => Promise<void> }> {
  const server: Server = createServer((req, res) => {
    const name = decodeURIComponent((req.url ?? "/").split("?")[0].slice(1));
    if (!/^[\w.-]+$/.test(name)) {
      res.writeHead(404).end();
      return;
    }
    const path = join(MEDIA, name);
    let size: number;
    try {
      size = statSync(path).size;
    } catch {
      res.writeHead(404).end("not found");
      return;
    }
    const type = name.endsWith(".html") ? "text/html" : "video/mp4";
    const range = /bytes=(\d+)-(\d*)/.exec(req.headers.range ?? "");
    if (range) {
      const start = Number(range[1]);
      const end = range[2] ? Number(range[2]) : size - 1;
      res.writeHead(206, { "Content-Type": type, "Content-Length": end - start + 1, "Content-Range": `bytes ${start}-${end}/${size}`, "Accept-Ranges": "bytes" });
      if (req.method === "HEAD") res.end();
      else createReadStream(path, { start, end }).pipe(res);
      return;
    }
    res.writeHead(200, { "Content-Type": type, "Content-Length": size, "Accept-Ranges": "bytes" });
    if (req.method === "HEAD") res.end();
    else createReadStream(path).pipe(res);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = (server.address() as AddressInfo).port;
  return {
    url: (name) => `http://127.0.0.1:${port}/${name}`,
    close: () => new Promise((resolve) => server.close(() => resolve())),
  };
}

/** Fail the test on any error in the page or the browser console. */
export function watchForErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.location().url ? `${m.text()} (${m.location().url})` : m.text());
  });
  return errors;
}

/** Wait on the progress screen until the clips are ready (each clip card has an Edit link). */
export async function waitForClips(page: Page): Promise<void> {
  await expect(page.getByRole("link", { name: "Edit" }).first()).toBeVisible({ timeout: 280_000 });
}

/** Wait until every clip of the project on screen is made (the first ones show before the last). */
export async function waitForAllClips(page: Page): Promise<void> {
  const id = Number(page.url().split("/").pop());
  await expect
    .poll(async () => (await (await page.request.get(`/api/projects/${id}`)).json()).status, { timeout: 280_000, intervals: [1000] })
    .toBe("done");
}

/** Check the page with axe (labels, contrast, headings, ARIA) in the colors it is showing now. */
export async function expectAccessible(page: Page, where: string): Promise<void> {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"]).analyze();
  const problems = result.violations.map(
    (v) => `${where}: ${v.id} (${v.help}) at ${v.nodes.map((n) => `${n.target.join(" ")} ${n.html.slice(0, 100)}`).slice(0, 3).join(" ; ")}`,
  );
  if (problems.length) console.log(problems.join("\n"));
  expect(problems).toEqual([]);
}

/** Nothing on the page is wider than the screen (no sideways scrolling on a phone). Measured again for up to 3 s,
 * so a window that was just made narrower has time to switch to its narrow layout. */
export async function expectFitsWidth(page: Page, where: string): Promise<void> {
  const screen = page.viewportSize()!.width;
  const measure = () =>
    page.evaluate((w) => {
      // The innermost elements that stick out, so a failure says what to fix.
      const out = [...document.querySelectorAll("body *")]
        .filter((el) => el.getBoundingClientRect().right > w + 0.5 && ![...el.children].some((c) => c.getBoundingClientRect().right > w + 0.5))
        .slice(0, 3)
        .map((el) => `<${el.tagName.toLowerCase()}> "${(el.textContent || "").trim().slice(0, 40)}" ends at ${Math.round(el.getBoundingClientRect().right)}px`);
      return { width: document.documentElement.scrollWidth, culprits: out };
    }, screen);
  let last = await measure();
  for (let i = 0; i < 15 && last.width > screen; i++) {
    await page.waitForTimeout(200);
    last = await measure();
  }
  expect(last.width, `${where} is wider than the screen: ${last.culprits.join("; ")}`).toBeLessThanOrEqual(screen);
}

/** Export the clip open in the editor through the export panel, and wait until it lands ("Exported"). */
export async function exportClip(page: Page, timeout = 180_000): Promise<void> {
  await page.getByRole("button", { name: "Export clip" }).click();
  const panel = page.getByRole("dialog", { name: "Export clip" });
  await panel.getByRole("button", { name: "Export clip" }).click();
  await expect(panel).toBeHidden();
  await expect(page.getByText("Exported", { exact: true }).first()).toBeVisible({ timeout });
}

/** A small PNG made here: a gradient, or one solid colour. */
export function png(w: number, h: number, solid?: [number, number, number]): Buffer {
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
      rows[o] = solid ? solid[0] : 240;
      rows[o + 1] = solid ? solid[1] : Math.round(80 + (140 * x) / w);
      rows[o + 2] = solid ? solid[2] : Math.round(40 + (120 * y) / h);
    }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", head), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]);
}

/** A stretch of the clip's own part of the video with plenty of words in it, for checks that need captions. The
 * listening model can place words a little differently on another computer, which also changes which clip comes
 * first, so no fixed stretch is sure to have any. */
export async function wordyStretch(request: APIRequestContext, clipId: number, seconds = 6): Promise<{ from: number; to: number }> {
  const clip = (await (await request.get(`/api/clips/${clipId}`)).json()) as { project_id: number; start: number; end: number };
  const { words } = (await (await request.get(`/api/projects/${clip.project_id}/transcript`)).json()) as { words: { start: number }[] };
  const last = clip.end - seconds;
  let best = { from: clip.start, n: 0 };
  for (const w of words) {
    if (w.start < Math.max(1, clip.start + 0.3) || w.start > last) continue;
    const n = words.filter((x) => x.start >= w.start && x.start < w.start + seconds - 1).length;
    if (n > best.n) best = { from: w.start, n };
  }
  expect(best.n, "the clip has words to caption").toBeGreaterThan(5);
  const from = Math.round((best.from - 0.3) * 100) / 100;
  return { from, to: Math.round((from + seconds) * 100) / 100 };
}
