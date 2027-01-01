// Where the logo watermark goes (third brief, 5.4): the same maths as backend/pipeline/watermark.py `place`, so the
// live preview in Settings shows what the export draws. Shared cases: tests/test_watermark.py and watermark.test.ts.

export const POSITIONS = ["top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right"] as const;
export type Position = (typeof POSITIONS)[number];

export const POSITION_LABELS: Record<Position, string> = {
  "top-left": "Top left", top: "Top", "top-right": "Top right",
  left: "Left", center: "Middle", right: "Right",
  "bottom-left": "Bottom left", bottom: "Bottom", "bottom-right": "Bottom right",
};

const r4 = (v: number) => Math.round(v * 10000) / 10000;

/** The logo's centre (x, y as shares of the canvas) and its width in pixels. The margin is the same number of pixels
 * from the side and from the top or bottom. */
export function place(position: string, size: number, margin: number, logoW: number, logoH: number, canvasW: number, canvasH: number) {
  const w = size * canvasW;
  const h = logoW > 0 && logoH > 0 ? w * (logoH / logoW) : w;
  const m = margin * canvasW;
  const col = position.endsWith("left") ? "left" : position.endsWith("right") ? "right" : "center";
  const row = position.startsWith("top") ? "top" : position.startsWith("bottom") ? "bottom" : "middle";
  const x = col === "left" ? m + w / 2 : col === "right" ? canvasW - m - w / 2 : canvasW / 2;
  const y = row === "top" ? m + h / 2 : row === "bottom" ? canvasH - m - h / 2 : canvasH / 2;
  return { x: r4(x / canvasW), y: r4(y / canvasH), width: Math.round(w * 10) / 10 };
}
