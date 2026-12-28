// Shared bits for the browser tests: where the test videos are, and a tiny web server that hands them
// out the way a video site's direct link would (with resumable downloads).
import { createReadStream, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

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
    if (m.type() === "error") errors.push(m.text());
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

/** Nothing on the page is wider than the screen (no sideways scrolling on a phone). */
export async function expectFitsWidth(page: Page, where: string): Promise<void> {
  const screen = page.viewportSize()!.width;
  const { width, culprits } = await page.evaluate((w) => {
    // The innermost elements that stick out, so a failure says what to fix.
    const out = [...document.querySelectorAll("body *")]
      .filter((el) => el.getBoundingClientRect().right > w + 0.5 && ![...el.children].some((c) => c.getBoundingClientRect().right > w + 0.5))
      .slice(0, 3)
      .map((el) => `<${el.tagName.toLowerCase()}> "${(el.textContent || "").trim().slice(0, 40)}" ends at ${Math.round(el.getBoundingClientRect().right)}px`);
    return { width: document.documentElement.scrollWidth, culprits: out };
  }, screen);
  expect(width, `${where} is wider than the screen: ${culprits.join("; ")}`).toBeLessThanOrEqual(screen);
}

/** Export the clip open in the editor through the export panel, and wait until it lands ("Exported"). */
export async function exportClip(page: Page, timeout = 180_000): Promise<void> {
  await page.getByRole("button", { name: "Export clip" }).click();
  const panel = page.getByRole("dialog", { name: "Export clip" });
  await panel.getByRole("button", { name: "Export clip" }).click();
  await expect(panel).toBeHidden();
  await expect(page.getByText("Exported", { exact: true }).first()).toBeVisible({ timeout });
}
