// Draws the callout stickers (generic Follow, Like and Comment buttons, made for ClipMaker: no platform's logo
// or colours) into backend/assets/callouts/. Run it again only to change how they look:
//
//     node scripts/make_callouts.mjs
//
// It draws in Chromium (frontend/node_modules/playwright) with the bundled Montserrat Black, and saves each as a
// 512 x 512 WebP with a transparent background. They are placed like emoji (backend/services/emoji.py).
import { createRequire } from "node:module";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(join(ROOT, "frontend", "package.json"));
const { chromium } = require("playwright");

const OUT = join(ROOT, "backend", "assets", "callouts");
const FONT = readFileSync(join(ROOT, "backend", "assets", "fonts", "Montserrat-Black.ttf")).toString("base64");
const CALLOUTS = [
  { id: "callout-follow", word: "Follow" },
  { id: "callout-like", word: "Like" },
  { id: "callout-comment", word: "Comment" },
];

const browser = await chromium.launch();
const page = await browser.newPage();
await page.setContent("<!doctype html><canvas width=512 height=512></canvas>");
mkdirSync(OUT, { recursive: true });
for (const c of CALLOUTS) {
  const url = await page.evaluate(async ({ id, word, font }) => {
    const face = new FontFace("Callout", `url(data:font/ttf;base64,${font})`);
    await face.load();
    document.fonts.add(face);
    const canvas = document.querySelector("canvas");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, 512, 512);
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    const INK = "#151515";
    const ORANGE = "#FF7A1A";
    const outline = (width) => {
      ctx.lineWidth = width;
      ctx.strokeStyle = INK;
      ctx.stroke();
    };
    if (id === "callout-follow") {
      // A round button with a plus.
      ctx.beginPath();
      ctx.arc(256, 200, 150, 0, Math.PI * 2);
      outline(34);
      ctx.fillStyle = ORANGE;
      ctx.fill();
      ctx.lineWidth = 14;
      ctx.strokeStyle = "#FFFFFF";
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(256, 125);
      ctx.lineTo(256, 275);
      ctx.moveTo(181, 200);
      ctx.lineTo(331, 200);
      ctx.lineWidth = 46;
      ctx.strokeStyle = "#FFFFFF";
      ctx.stroke();
    } else if (id === "callout-like") {
      // A heart.
      const heart = () => {
        ctx.beginPath();
        ctx.moveTo(256, 128);
        ctx.bezierCurveTo(226, 62, 96, 50, 96, 160);
        ctx.bezierCurveTo(96, 240, 196, 300, 256, 352);
        ctx.bezierCurveTo(316, 300, 416, 240, 416, 160);
        ctx.bezierCurveTo(416, 50, 286, 62, 256, 128);
        ctx.closePath();
      };
      heart();
      outline(34);
      ctx.fillStyle = "#F23B4E";
      ctx.fill();
      ctx.lineWidth = 14;
      ctx.strokeStyle = "#FFFFFF";
      ctx.stroke();
    } else {
      // A speech bubble with three dots.
      ctx.beginPath();
      ctx.roundRect(86, 62, 340, 236, 78);
      // The tail, drawn the same way round as the bubble, so where they overlap is filled too.
      ctx.moveTo(150, 280);
      ctx.lineTo(222, 292);
      ctx.lineTo(126, 356);
      ctx.closePath();
      outline(34);
      ctx.fillStyle = "#FFFFFF";
      ctx.fill();
      ctx.beginPath();
      for (const x of [178, 256, 334]) {
        ctx.moveTo(x + 25, 180);
        ctx.arc(x, 180, 25, 0, Math.PI * 2);
      }
      ctx.fillStyle = ORANGE;
      ctx.fill();
    }
    // The word, white with a dark edge so it reads over any picture.
    let size = 96;
    ctx.font = `${size}px Callout`;
    while (ctx.measureText(word).width > 460 && size > 40) ctx.font = `${--size}px Callout`;
    ctx.textAlign = "center";
    ctx.textBaseline = "alphabetic";
    ctx.lineWidth = 20;
    ctx.strokeStyle = INK;
    ctx.strokeText(word, 256, 470);
    ctx.fillStyle = "#FFFFFF";
    ctx.fillText(word, 256, 470);
    return canvas.toDataURL("image/webp", 1);
  }, { ...c, font: FONT });
  const file = join(OUT, `${c.id}.webp`);
  writeFileSync(file, Buffer.from(url.split(",")[1], "base64"));
  console.log(file);
}
await browser.close();
