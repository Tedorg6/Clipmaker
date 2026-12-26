// Preview matches export for milestone 10: layouts placed by hand (facecam + gameplay, side by side), gradient and
// picture backgrounds, a main piece moved, turned, faded and flipped by its keyframes, inset videos (rounded,
// bordered, with a shadow, moving), held frames, pieces played backwards and pieces of an imported video. Each
// is exported for real and compared with the preview frame by frame (SSIM and colour, tests/parity_compare.py),
// with a wrong picture (three frames later) that must fail, so the check can tell.
import { expect, test, type APIRequestContext } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { exportClip, frameOf, save, shoot, type Check, type Doc, type Fixture } from "./compare";
import { MEDIA, waitForAllClips, waitForClips } from "./helpers";

test.use({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 2 });

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const OUT = fileURLToPath(new URL("../test-results/motion", import.meta.url));
const BG = "#2A2A2A";
const PICTURE_THRESHOLD = 0.92; // backend/timeline/registry.py
const COLOUR_LIMIT = 20;
const MAGNIFIED_COLOUR_LIMIT = 40; // registry.py: where the editor blows its 480 px preview copy up

const TRANSFORM = { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false };

/** The clip's document made of `pieces` (each a partial video item laid end to end). */
function base(doc: Doc, pieces: Record<string, unknown>[], background: Record<string, unknown> = { type: "color", color: BG, color2: BG, assetId: null }): Doc {
  const d = structuredClone(doc);
  const first = d.tracks[0].items[0];
  let at = 0;
  d.tracks[0].items = pieces.map((p, k) => {
    const it = { ...structuredClone(first), id: `v${k + 1}`, start: at, speed: 1, transitionOut: null, transform: { ...TRANSFORM }, keyframes: {},
      reverse: false, freeze: false, look: null, adjust: {}, effects: [], ...p };
    it.layout = { mode: "fit", crop: { track: "center", x: 0.5, y: 0.5 }, regions: null, split: 0.5, ...(p.layout as object) };
    at += (it.sourceOut - it.sourceIn) / it.speed;
    return it;
  });
  d.duration = Math.round(at * 1000) / 1000;
  d.canvas.background = background;
  d.tracks = d.tracks.filter((t: { kind: string }) => t.kind !== "overlay");
  for (const t of d.tracks) if (t.kind === "captions") Object.assign(t, { hidden: true, emoji: {} });
  return d;
}

const checks = (name: string, times: number[]): Check[] =>
  times.map((t, i) => ({ name: `${name}-${i}`, entry: name, frame: frameOf(t), region: "full" }));

function facecam(doc: Doc, video: string): Fixture {
  // Facecam + gameplay from the imported 960 x 540 video: about 3x bigger, as from a 1080p recording.
  const d = base(doc, [
    { assetId: video, sourceIn: 20, sourceOut: 22, layout: { mode: "split", split: 0.35, regions: [{ x: 0, y: 0, w: 0.4, h: 0.4 }, { x: 0.2, y: 0.25, w: 0.6, h: 0.75 }] } },
    { assetId: video, sourceIn: 24, sourceOut: 26, layout: { mode: "split", split: 0.5, regions: [{ x: 0.55, y: 0.05, w: 0.4, h: 0.45 }, { x: 0.05, y: 0.4, w: 0.7, h: 0.6 }] } },
  ]);
  // Both boxes show about 310 px of the 854 x 480 preview copy across 1080: 3.5 export pixels to each.
  return { name: "facecam", doc: d, checks: checks("facecam", [0.5, 1.5, 2.5, 3.5]), detail: 3.5 };
}

function side(doc: Doc, video: string): Fixture {
  // Side by side is for square and wide shapes.
  const d = base(doc, [{ assetId: video, sourceIn: 28, sourceOut: 30, layout: { mode: "side", split: 0.5, regions: [{ x: 0, y: 0, w: 0.5, h: 1 }, { x: 0.5, y: 0, w: 0.5, h: 1 }] } }]);
  Object.assign(d.canvas, { width: 1920, height: 1080 });
  return { name: "side", doc: d, checks: checks("side", [0.5, 1.5]) };
}

function gradient(doc: Doc): Fixture {
  const d = base(doc, [{ sourceIn: 30, sourceOut: 32 }], { type: "gradient", color: "#FF6A00", color2: "#3B1E8C", assetId: null });
  return { name: "gradient", doc: d, checks: checks("gradient", [0.4, 1.4]) };
}

function picture(doc: Doc, libraryId: number): Fixture {
  const d = base(doc, [{ sourceIn: 33, sourceOut: 35 }], { type: "image", color: BG, color2: BG, assetId: "bgpic" });
  d.assets.bgpic = { kind: "image", source: "library", libraryId, name: null };
  return { name: "picture", doc: d, checks: checks("picture", [0.4, 1.4]) };
}

function moving(doc: Doc): Fixture {
  // Grows, turns and fades in over blur, flipped; then holds.
  const d = base(doc, [{
    sourceIn: 36, sourceOut: 39, layout: { mode: "full" },
    transform: { x: 0.46, y: 0.54, scale: 0.8, rotation: 6, opacity: 0.9, flipX: true, flipY: false },
    keyframes: {
      scale: [{ t: 0, v: 0.55, ease: "out" }, { t: 1.6, v: 0.8, ease: "linear" }],
      rotation: [{ t: 0, v: -8, ease: "inOut" }, { t: 1.6, v: 6, ease: "linear" }],
      opacity: [{ t: 0, v: 0.3, ease: "linear" }, { t: 1.2, v: 0.9, ease: "linear" }],
    },
  }], { type: "blur", color: BG, color2: BG, assetId: null });
  // A 202 x 360 crop of the 640 x 360 video fills 1080 x 1920 (5.3x), at 0.8 of its size: 4.3.
  return { name: "moving", doc: d, checks: checks("moving", [0.3, 0.8, 1.3, 2.4]), detail: 4.3 };
}

function insets(doc: Doc, video: string): Fixture {
  const d = base(doc, [{ sourceIn: 40, sourceOut: 43 }]);
  d.tracks.splice(1, 0, { id: "t-inset", kind: "video", name: "Inset", main: false, hidden: false, locked: false, muted: false, items: [{
    ...structuredClone(d.tracks[0].items[0]), id: "i1", assetId: video, start: 0.2, sourceIn: 5, sourceOut: 7.6,
    transform: { x: 0.68, y: 0.26, scale: 1, rotation: 4, opacity: 1, flipX: false, flipY: false },
    keyframes: { scale: [{ t: 0, v: 0.6, ease: "bounce" }, { t: 0.8, v: 1, ease: "linear" }] },
    pip: { region: { x: 0.1, y: 0.05, w: 0.6, h: 0.7 }, width: 0.42, radius: 40, borderWidth: 6, borderColor: "#FFD400", shadow: true },
  }] });
  return { name: `insets-${video}`, doc: d, checks: checks(`insets-${video}`, [0.5, 0.9, 1.8, 2.6]) };
}

function stillAndBackwards(doc: Doc, video: string): Fixture {
  const d = base(doc, [
    { sourceIn: 44, sourceOut: 45.5 },
    { sourceIn: 46, sourceOut: 47.2, freeze: true },
    { sourceIn: 48, sourceOut: 50, reverse: true },
    { sourceIn: 10, sourceOut: 11.5, assetId: video },
  ]);
  return { name: "still-backwards-imported", doc: d, checks: checks("still-backwards-imported", [0.4, 1.8, 2.5, 3.2, 4.3, 5.4]) };
}

async function importVideo(request: APIRequestContext, projectId: number, file: string): Promise<number> {
  const r = await request.post(`/api/assets/video?project_id=${projectId}&filename=long.mp4`, {
    data: readFileSync(file), headers: { "Content-Type": "application/octet-stream" }, timeout: 120_000 });
  expect(r.status(), await r.text()).toBe(200);
  return (await r.json()).id;
}

async function importPicture(request: APIRequestContext, projectId: number): Promise<number> {
  // A picture with detail everywhere (a test pattern), so a wrong cut or offset shows.
  const file = join(OUT, "background.png");
  execFileSync("uv", ["run", "python", "-c",
    "import cv2, numpy as np, sys; y, x = np.mgrid[0:900, 0:700]; im = np.dstack([(x * 255 // 700), (y * 255 // 900), ((x // 50 + y // 50) % 2) * 200]).astype(np.uint8); cv2.imwrite(sys.argv[1], im)",
    file], { cwd: ROOT });
  const r = await request.post(`/api/assets?project_id=${projectId}&kind=image&filename=background.png`, {
    data: readFileSync(file), headers: { "Content-Type": "application/octet-stream" } });
  expect(r.status(), await r.text()).toBe(200);
  return (await r.json()).id;
}

test("the preview matches the export for layouts, backgrounds, motion, insets, held frames and reversed pieces", async ({ page, request }) => {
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
  const clip = await (await request.get(`/api/clips/${clipId}`)).json();
  const original = (await (await request.get(`/api/clips/${clipId}/timeline`)).json()).document;
  const videoId = await importVideo(request, clip.project_id, join(MEDIA, "long.mp4"));
  const pictureId = await importPicture(request, clip.project_id);
  const withVideo = structuredClone(original);
  withVideo.assets.cam = { kind: "video", source: "library", libraryId: videoId, name: null };

  const only = process.env.MOTION_ONLY;
  const fixtures = [facecam(withVideo, "cam"), side(withVideo, "cam"), gradient(original), picture(original, pictureId), moving(original), insets(original, "src"),
    insets(withVideo, "cam"), stillAndBackwards(withVideo, "cam")].filter((f) => !only || f.name.startsWith(only));

  const lines: string[] = [];
  const low: string[] = [];
  for (const fx of fixtures) {
    await save(request, clipId, fx.doc);
    const video = join(OUT, `${fx.name}.mp4`);
    await exportClip(request, clipId, video);
    const shots = await shoot(page, clipId, fx, OUT);
    const job = join(OUT, `${fx.name}.json`);
    writeFileSync(job, JSON.stringify({
      video, bg: BG, out_dir: join(OUT, "pairs"), ...(fx.detail ? { detail: fx.detail } : {}),
      checks: fx.checks.map((c) => ({ name: c.name, frame: c.frame, region: c.region, preview: shots[c.name] })),
    }));
    const got: { ssim: number[]; colour: number[]; control: number | null; control_colour: number | null; control_kind: string } = JSON.parse(
      execFileSync("uv", ["run", "python", "-m", "tests.parity_compare", job], { cwd: ROOT, encoding: "utf-8" }));
    const limit = fx.detail ? MAGNIFIED_COLOUR_LIMIT : COLOUR_LIMIT;
    fx.checks.forEach((c, i) => {
      const ok = got.ssim[i] >= PICTURE_THRESHOLD && got.colour[i] <= limit;
      lines.push(`${ok ? "ok  " : "LOW "} ${c.name}  ssim ${got.ssim[i].toFixed(4)}  colour ${got.colour[i].toFixed(2)}`);
      if (!ok) low.push(c.name);
    });
    console.log(lines.splice(0).join("\n") + `\n     control (${got.control_kind}): ssim ${got.control}, colour ${got.control_colour}`);
    const caught = got.control! < PICTURE_THRESHOLD || (got.control_colour ?? 0) > limit;
    expect(caught, `${fx.name}: ${got.control_kind} off scores ${got.control}, colour ${got.control_colour}`).toBe(true);
  }
  await save(request, clipId, original);
  expect(low, "every check reaches the picture threshold").toEqual([]);
});
