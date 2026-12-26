// Preview matches export: every transition, look, adjustment, effect, text animation and caption style is shown in the editor's preview
// and made by the real export, and the two are compared frame by frame (SSIM, tests/parity_compare.py). The
// lowest score of each goes to backend/timeline/parity.json; the app offers only entries that reach their
// threshold (backend/timeline/registry.py), so one that drifts apart is hidden rather than shown wrong.
//
// The fixtures fit the video into a plain background, so text and captions sit on an empty band where any
// difference shows. Each check is at an exact frame of the export; the preview is seeked a tenth of a
// millisecond past it, so the browser surely shows that same video frame while text moves by far less than a
// pixel.
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { MEDIA, waitForAllClips, waitForClips } from "./helpers";

// A tall window at twice the pixels: the preview comes out about as big as the export (1080 x 1920), so the
// comparison is between two full-size pictures and not between two blurry thumbnails.
test.use({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 2 });
// And always at this height (CSS pixels, so 2256 at twice the pixels), whatever the editor shows around it: the
// window is made taller or shorter to fit (see fitFrame). A smaller preview has fewer pixels to draw the same
// text with, so without this the scores would follow the editor's layout (a taller timeline) and not how the
// preview draws.
const FRAME_H = 1128;

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const OUT = fileURLToPath(new URL("../test-results/parity", import.meta.url));
const FPS = 30;
const BG = "#2A2A2A";
const COLOUR_LIMIT = 20; // the same as backend/timeline/registry.py

type Entry = { id: string; kind: string; name: string; slot?: string | null; parity_threshold?: number | null; settings: { key: string; default: unknown }[] };
type Check = { name: string; entry: string; frame: number; region: "top" | "bottom" | "full" };
type Fixture = { name: string; doc: Doc; checks: Check[]; controlFrames?: number };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Doc = any;

const frameOf = (t: number) => Math.round(t * FPS);
const lengthOf = (e: Entry) => Number(e.settings.find((s) => s.key === "duration")?.default ?? 0.4);

/** The clip's document with the video fitted into a plain background, made of `pieces` (source seconds). */
function base(doc: Doc, pieces: { from: number; to: number; transition?: { id: string; duration: number } }[]): Doc {
  const d = structuredClone(doc);
  const first = d.tracks[0].items[0];
  let at = 0;
  d.tracks[0].items = pieces.map((p, k) => {
    const it = { ...structuredClone(first), id: `v${k + 1}`, start: at, sourceIn: p.from, sourceOut: p.to, speed: 1,
      layout: { ...first.layout, mode: "fit" }, transitionOut: p.transition ?? null };
    at += p.to - p.from - (p.transition?.duration ?? 0);
    return it;
  });
  const last = d.tracks[0].items[d.tracks[0].items.length - 1];
  d.duration = Math.round((last.start + last.sourceOut - last.sourceIn) * 1000) / 1000;
  d.canvas.background = { type: "color", color: BG, color2: BG, assetId: null };
  d.tracks = d.tracks.filter((t: { kind: string }) => t.kind !== "overlay");
  for (const t of d.tracks) if (t.kind === "captions") Object.assign(t, { hidden: true, emoji: {} });
  return d;
}

function animations(doc: Doc, entries: Entry[]): Fixture {
  const SLOT = 1.6;
  const SHOW = 1.2;
  const d = base(doc, [{ from: 20, to: 20 + 0.4 + entries.length * SLOT }]);
  const checks: Check[] = [];
  const items = entries.map((e, k) => {
    const start = Math.round((0.4 + k * SLOT) * 10) / 10;
    const end = start + SHOW;
    const len = e.slot === "loop" ? 0.8 : lengthOf(e);
    const ref = { id: e.id, duration: len };
    const moments = e.slot === "in" ? [start + len * 0.35, start + len * 0.7, start + len + 0.1]
      : e.slot === "out" ? [end - len * 0.7, end - len * 0.35, start + 0.1]
        : [start + 0.1, start + 0.3, start + 0.5, start + 0.7];
    moments.forEach((t, i) => checks.push({ name: `animation-${e.id}-${i}`, entry: `animation:${e.id}`, frame: frameOf(t), region: "top" }));
    return {
      id: `x${k + 1}`, type: "text", start, duration: SHOW, text: "Same as export",
      style: { font: "anton", size: 110, fill: "#FFFFFF", fill2: null, stroke: { color: "#000000", width: 6 }, shadow: null, box: null,
        letterSpacing: 0, lineHeight: 1.1, align: "center", width: 0.84, uppercase: true },
      transform: { x: 0.5, y: 0.17, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {},
      animation: { in: e.slot === "in" ? ref : null, out: e.slot === "out" ? ref : null, loop: e.slot === "loop" ? ref : null },
    };
  });
  d.tracks.splice(1, 0, { id: "t-layers", kind: "overlay", name: "Layers", hidden: false, locked: false, items });
  return { name: "animations", doc: d, checks };
}

function transitions(doc: Doc, all: Entry[]): Fixture {
  const LEN = 2;
  const MIX = 0.6;
  // Zoom in first: its outgoing piece is then one that fills the frame (see below).
  const entries = [...all].sort((a, b) => Number(b.id === "zoom-in") - Number(a.id === "zoom-in"));
  const d = base(doc, [...entries, null].map((e, k) => ({ from: 30 + k * LEN, to: 30 + (k + 1) * LEN, transition: e ? { id: e.id, duration: MIX } : undefined })));
  // Every other piece fills the frame, so each transition goes between two pictures that look different (the
  // test video alone looks much the same from one second to the next). The frame is small (360 x 640): what is
  // measured is how two pictures are mixed, and at full size the small test video would be enlarged five times,
  // where the browser and ffmpeg (Lanczos) enlarge every edge a little differently. At this size it is
  // enlarged 1.8 times, as a 1080p video is in a full-size 9:16 frame.
  // The pieces that fill the frame are centred inside a colour bar: halfway through, Zoom in shows one pixel
  // from the middle of the outgoing picture over the whole frame, and the test video's middle is a sharp edge
  // between two bars, where that one pixel's colour depends on how each side scales the picture.
  d.canvas = { ...d.canvas, width: 360, height: 640 };
  d.tracks[0].items.forEach((it: Doc, k: number) => {
    if (k % 2 === 0) it.layout = { mode: "full", crop: { track: "manual", x: 0.42, y: 0.5 } };
  });
  const checks: Check[] = [];
  entries.forEach((e, k) => {
    const at = d.tracks[0].items[k + 1].start;
    [0.25, 0.5, 0.75].forEach((p, i) => checks.push({ name: `transition-${e.id}-${i}`, entry: `transition:${e.id}`, frame: frameOf(at + MIX * p), region: "full" }));
  });
  return { name: "transitions", doc: d, checks };
}

// Looks, adjustments and effects: one piece each, filling a small frame (360 x 640, as for transitions: what
// is measured is what each does to a picture, not how two programs enlarge one). The pieces are cut together,
// and the order puts very different ones side by side: the wrong picture each fixture must tell apart is the
// next piece's frame.
const PIECE = 1.2;
const LOOK_ORDER = ["natural", "mono", "warm", "cool", "vivid", "night", "matte", "faded", "film", "teal-orange"];
const ADJUST_VALUES: Record<string, number> = { saturation: -0.9, temperature: 0.8, tint: 0.8, brightness: 0.6, contrast: 0.8,
  highlights: -0.8, shadows: 0.8, vibrance: 0.8, sharpness: 0.8, blur: 0.5, vignette: 0.9, grain: 0.7 };
const EFFECT_ORDER = ["mirror", "flash", "shake", "bw-pop", "zoom-pulse", "rgb-split", "slow-zoom", "vignette-pulse", "blur-in", "blur-out"];

function pictures(doc: Doc, kind: "look" | "adjust" | "effect", entries: Entry[]): Fixture {
  const order = kind === "look" ? LOOK_ORDER : kind === "adjust" ? Object.keys(ADJUST_VALUES) : EFFECT_ORDER;
  const list = [...entries].sort((a, b) => (order.indexOf(a.id) + 1 || 99) - (order.indexOf(b.id) + 1 || 99));
  const d = base(doc, [...list, null].map((_, k) => ({ from: 30 + k * PIECE, to: 30 + (k + 1) * PIECE })));
  d.canvas = { ...d.canvas, width: 360, height: 640 };
  const checks: Check[] = [];
  d.tracks[0].items.forEach((it: Doc, k: number) => {
    it.layout = { mode: "full", crop: { track: "manual", x: 0.42, y: 0.5 } };
    it.look = null;
    it.adjust = {};
    it.effects = [];
    const e = list[k];
    if (!e) return; // a plain last piece: the last entry's next piece
    if (kind === "look") it.look = { id: e.id, strength: 1 };
    else if (kind === "adjust") it.adjust = { [e.id]: ADJUST_VALUES[e.id] ?? 0.7 };
    else {
      const params: Record<string, unknown> = Object.fromEntries(e.settings.map((s) => [s.key, s.default]));
      if (e.id === "blur-out") params.length = 0.8;
      else if (Number(params.length) > 0) params.length = 1.0;
      it.effects = [{ id: e.id, start: e.id === "blur-out" ? 0.3 : 0.1, params, enabled: true }];
    }
    const moments = kind === "effect" ? [0.25, 0.55, 0.85] : [0.3, 0.8];
    moments.forEach((f, i) => checks.push({ name: `${kind}-${e.id}-${i}`, entry: `${kind}:${e.id}`, frame: frameOf(it.start + PIECE * f), region: "full" }));
  });
  return { name: `${kind}s`, doc: d, checks, controlFrames: frameOf(PIECE) };
}

async function captions(request: APIRequestContext, clipId: number, doc: Doc, e: Entry): Promise<Fixture> {
  const d = base(doc, [{ from: 20, to: 26 }]);
  const track = d.tracks.find((t: { kind: string }) => t.kind === "captions");
  Object.assign(track, { hidden: false, style: { ...track.style, preset: e.id, y: null, font: null } });
  const lay = await (await request.post(`/api/clips/${clipId}/timeline-captions`, { data: { document: d } })).json();
  expect(lay, "the test video has words in its first seconds").not.toBeNull();
  const words: [number, number, number][] = lay.groups.flatMap((g: { word_times: [number, number, number][] }) => g.word_times);
  const picks = [0.15, 0.35, 0.55, 0.75, 0.9].map((f) => words[Math.min(words.length - 1, Math.floor(f * words.length))]);
  const checks = picks.map(([, s, t], i): Check => ({ name: `caption-${e.id}-${i}`, entry: `caption:${e.id}`, frame: frameOf((s + t) / 2), region: "bottom" }));
  return { name: `caption-${e.id}`, doc: d, checks };
}

async function save(request: APIRequestContext, clipId: number, doc: Doc): Promise<void> {
  const { version } = await (await request.get(`/api/clips/${clipId}/timeline`)).json();
  const r = await request.put(`/api/clips/${clipId}/timeline`, { data: { document: doc, version } });
  expect(r.status(), await r.text()).toBe(200);
}

async function exportClip(request: APIRequestContext, clipId: number, file: string): Promise<void> {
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
async function fitFrame(page: Page, frame: Locator): Promise<void> {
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

async function shoot(page: Page, clipId: number, fx: Fixture): Promise<Record<string, string>> {
  await page.goto(`/clip/${clipId}?test-hooks`);
  await expect(page.getByText("Loading the preview")).toBeHidden({ timeout: 30_000 });
  await page.waitForFunction((dur) => {
    const w = window as unknown as { __studio?: { ready: boolean }; __store?: { getState(): { doc: { duration: number } } } };
    return w.__studio?.ready && Math.abs((w.__store?.getState().doc.duration ?? 0) - dur) < 1e-3;
  }, fx.doc.duration);
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const frame = page.locator("[data-preview-frame]");
  await fitFrame(page, frame);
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
    const file = join(OUT, `${c.name}-preview.png`);
    // Exactly the frame's pixels. Centred, the frame can sit half a CSS pixel off the grid (a whole pixel
    // here), and an element screenshot rounds out to whole CSS pixels: a pixel of background on each side.
    await page.screenshot({ path: file, clip: (await frame.boundingBox())! });
    shots[c.name] = file;
  }
  return shots;
}

test("the preview matches the export for every transition, look, adjustment, effect, text animation and caption style", async ({ page, request }) => {
  test.setTimeout(1_800_000);
  mkdirSync(OUT, { recursive: true });
  let clipId = Number(process.env.PARITY_CLIP ?? 0);
  if (!clipId) {
    await page.goto("/");
    await page.getByLabel("Choose a video file").setInputFiles(join(MEDIA, "talk.mp4"));
    await expect(page).toHaveURL(/\/project\/\d+$/, { timeout: 60_000 });
    await waitForClips(page);
    await waitForAllClips(page);
    const href = await page.getByRole("link", { name: "Edit" }).first().getAttribute("href");
    clipId = Number(href!.split("/").pop());
  }
  const original = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
  const entries: Entry[] = await (await request.get("/api/registry")).json();
  const measured = entries.filter((e) => e.parity_threshold != null);
  const only = process.env.PARITY_ONLY; // e.g. "caption" while working on one kind
  const pick = (kind: string) => measured.filter((e) => e.kind === kind && (!only || only === kind));

  const fixtures: Fixture[] = [];
  if (pick("animation").length) fixtures.push(animations(original, pick("animation")));
  if (pick("transition").length) fixtures.push(transitions(original, pick("transition")));
  for (const kind of ["look", "adjust", "effect"] as const) if (pick(kind).length) fixtures.push(pictures(original, kind, pick(kind)));
  for (const e of pick("caption")) fixtures.push(await captions(request, clipId, original, e));

  const scores: Record<string, number[]> = {};
  const colours: Record<string, number[]> = {};
  const controls: Record<string, { ssim: number; colour: number | null; off_by: string }> = {};
  for (const fx of fixtures) {
    await save(request, clipId, fx.doc);
    const video = join(OUT, `${fx.name}.mp4`);
    await exportClip(request, clipId, video);
    const shots = await shoot(page, clipId, fx);
    const job = join(OUT, `${fx.name}.json`);
    writeFileSync(job, JSON.stringify({
      video, bg: BG, out_dir: join(OUT, "pairs"), ...(fx.controlFrames ? { control_frames: fx.controlFrames } : {}),
      checks: fx.checks.map((c) => ({ name: c.name, frame: c.frame, region: c.region, preview: shots[c.name] })),
    }));
    const got: { ssim: number[]; colour: number[]; control: number | null; control_colour: number | null; control_kind: string } = JSON.parse(
      execFileSync("uv", ["run", "python", "-m", "tests.parity_compare", job], { cwd: ROOT, encoding: "utf-8" }));
    fx.checks.forEach((c, i) => {
      (scores[c.entry] ??= []).push(got.ssim[i]);
      (colours[c.entry] ??= []).push(got.colour[i]);
    });
    // A wrong picture must fail: one check compared with the export moved 3 px (text), 3 frames later (whole
    // pictures) or with the next piece (looks and effects) fails the threshold or the colour limit, so the
    // measurement can tell.
    const lowest = Math.min(...measured.filter((e) => fx.checks.some((c) => c.entry === `${e.kind}:${e.id}`)).map((e) => e.parity_threshold!));
    // An entry must pass both, so a wrong picture is caught by failing either.
    const caught = got.control! < lowest || (got.control_colour ?? 0) > COLOUR_LIMIT;
    expect(caught, `${fx.name}: ${got.control_kind} off scores ${got.control} (needs under ${lowest}), colour ${got.control_colour}`).toBe(true);
    controls[fx.name] = { ssim: got.control!, colour: got.control_colour, off_by: got.control_kind };
  }
  await save(request, clipId, original);

  const results = Object.fromEntries(Object.entries(scores).map(([k, v]) => [k, { ssim: Math.min(...v), colour: Math.max(...colours[k]), checks: v.length }]));
  const lines = measured.filter((e) => results[`${e.kind}:${e.id}`]).map((e) => {
    const r = results[`${e.kind}:${e.id}`];
    const ok = r.ssim >= e.parity_threshold! && r.colour <= COLOUR_LIMIT;
    return `${ok ? "ok  " : "LOW "} ${e.kind}:${e.id}  ssim ${r.ssim.toFixed(4)} (needs ${e.parity_threshold})  colour ${r.colour.toFixed(2)} (at most ${COLOUR_LIMIT})`;
  });
  console.log(lines.join("\n"));
  if (!only) {
    writeFileSync(join(ROOT, "backend/timeline/parity.json"), JSON.stringify({
      about: "Written by frontend/e2e/parity.spec.ts: for each entry, the lowest SSIM (of the brightness) and the largest colour difference (CIELAB chroma, 99th percentile; tests/parity_compare.py) between the editor's preview and the export.",
      measured_on: new Date().toISOString().slice(0, 10),
      entries: results,
      controls,
    }, null, 2) + "\n");
  }
  for (const e of measured.filter((x) => !only || x.kind === only)) expect(results[`${e.kind}:${e.id}`]?.checks ?? 0, `${e.kind}:${e.id} was measured`).toBeGreaterThan(0);
});
