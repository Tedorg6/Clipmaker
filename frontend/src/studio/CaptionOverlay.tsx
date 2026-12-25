// Captions drawn in the browser over the preview, from the same layout the render uses
// (backend/pipeline/captions.py). Sizes are in the clip's own pixels, scaled to the preview's size.
import { useCallback, useEffect, useState, type CSSProperties } from "react";
import type { CaptionLayout, CaptionStyle } from "../api/client";
import { CAPTION_HIGHLIGHT_DEFAULT, CAPTION_TEXT_DEFAULT, VIDEO_BLACK } from "../content/colors";

// Mirrors captions.PRESETS (the look; sizes come with the layout).
export const PRESET_LOOK: Record<string, { outline: number; shadow: number; box: boolean; pop: number }> = {
  bold: { outline: 7, shadow: 3, box: false, pop: 100 },
  pop: { outline: 6, shadow: 0, box: false, pop: 115 },
  box: { outline: 14, shadow: 0, box: true, pop: 100 },
  clean: { outline: 3, shadow: 2, box: false, pop: 100 },
  minimal: { outline: 3, shadow: 2, box: false, pop: 100 },
  none: { outline: 3, shadow: 2, box: false, pop: 100 },
};

const loaded = new Map<string, Promise<string>>();

/** Load a caption font from the app under its own name, with the line metrics libass uses. */
export function loadCaptionFont(layout: CaptionLayout): Promise<string> {
  const name = `cm-${layout.font_file.replace(/\W/g, "-")}`;
  let p = loaded.get(name);
  if (!p) {
    const asc = (layout.ascent ?? 0.8) / layout.em_scale;
    const desc = (1 - (layout.ascent ?? 0.8)) / layout.em_scale;
    const face = new FontFace(name, `url(/fonts/${encodeURIComponent(layout.font_file)})`, {
      ascentOverride: `${(asc * 100).toFixed(2)}%`,
      descentOverride: `${(desc * 100).toFixed(2)}%`,
      lineGapOverride: "0%",
    });
    p = face.load().then((f) => {
      document.fonts.add(f);
      return name;
    });
    p.catch(() => loaded.delete(name));
    loaded.set(name, p);
  }
  return p;
}

/** Which caption and which word show at clip time `t` (seconds from the layout's start). */
export function activeAt(layout: CaptionLayout, t: number): [number, number] {
  for (let g = 0; g < layout.groups.length; g++) {
    const group = layout.groups[g];
    if (t >= group.start && t < group.end) {
      const times = group.word_times;
      let active = 0;
      for (let k = 1; k < times.length; k++) if (t >= times[k][1]) active = k;
      return [g, times.length ? times[active][0] : -1];
    }
  }
  return [-1, -1];
}

function joinerFor(family: string): string {
  return /^Noto Sans (JP|SC|Thai)/.test(family) ? "" : " ";
}

export default function CaptionOverlay({
  layout,
  style,
  width,
  clock,
  layoutStart,
  clipStart,
  clipEnd,
}: {
  layout: CaptionLayout;
  style: CaptionStyle;
  width: number; // preview width in CSS pixels
  clock: { time: number; subscribe: (fn: (time: number) => void) => () => void };
  layoutStart: number; // seconds into the video where the layout's time 0 is
  clipStart: number;
  clipEnd: number;
}) {
  // Which caption group and word show now. The indexes belong to one layout, so keep that layout with
  // them: a new layout (another shape, a fixed word) can group the words differently.
  const [shown, setShown] = useState<{ layout: CaptionLayout; at: [number, number] } | null>(null);
  const [font, setFont] = useState<string | null>(null);
  const activeFor = useCallback(
    (time: number): [number, number] => (time < clipStart - 0.01 || time > clipEnd + 0.01 ? [-1, -1] : activeAt(layout, time - layoutStart)),
    [layout, layoutStart, clipStart, clipEnd],
  );

  useEffect(() => {
    let alive = true;
    loadCaptionFont(layout)
      .then((name) => alive && setFont(name))
      .catch(() => alive && setFont("sans-serif"));
    return () => {
      alive = false;
    };
  }, [layout]);

  useEffect(
    () =>
      clock.subscribe((time) => {
        const next = activeFor(time);
        setShown((prev) => (prev && prev.layout === layout && prev.at[0] === next[0] && prev.at[1] === next[1] ? prev : { layout, at: next }));
      }),
    [clock, layout, activeFor],
  );

  const active = shown && shown.layout === layout ? shown.at : activeFor(clock.time);
  const group = active[0] >= 0 ? layout.groups[active[0]] : undefined;
  if (!font || !group || style.preset === "none") return null;
  const k = width / layout.width;
  const look = PRESET_LOOK[style.preset ?? "bold"] ?? PRESET_LOOK.bold;
  const unit = Math.min(layout.width, layout.height) / 1080;
  const outline = look.outline * unit * k;
  const shadow = look.shadow * unit * k;
  const lineHeight = group.font_size * k;
  const fontSize = group.font_size * layout.em_scale * k;
  const joiner = joinerFor(layout.font_family);

  const box: CSSProperties = {
    position: "absolute",
    left: layout.margin_l * k,
    right: layout.margin_r * k,
    textAlign: "center",
    direction: layout.rtl ? "rtl" : "ltr",
    pointerEvents: "none",
  };
  if (layout.alignment === 8) box.top = layout.margin_v * k;
  else if (layout.alignment === 5) {
    box.top = "50%";
    box.transform = "translateY(-50%)";
  } else box.bottom = layout.margin_v * k;

  // Each line is as tall as libass makes it (the font size); the box style pads around the text
  // without pushing the lines apart, like libass's boxes, which overlap a little.
  const lineStyle: CSSProperties = {
    fontFamily: `"${font}"`,
    fontSize,
    lineHeight: `${lineHeight}px`,
    color: style.text_color ?? CAPTION_TEXT_DEFAULT,
    whiteSpace: "pre",
  };
  const inner: CSSProperties = {};
  if (look.box) {
    Object.assign(inner, { display: "inline-block", background: "rgba(0,0,0,0.75)", padding: outline, margin: `${-outline}px 0` });
  } else {
    Object.assign(lineStyle, {
      WebkitTextStroke: `${outline * 2}px ${VIDEO_BLACK}`,
      paintOrder: "stroke fill",
      textShadow: shadow > 0 ? `${shadow}px ${shadow}px 0 rgba(0,0,0,0.5)` : undefined,
    });
  }

  return (
    <div style={box} aria-hidden>
      {group.lines.map((line, li) => (
        <div key={li} style={lineStyle}>
          <span style={inner}>
            {line.words.map((wi, i) => {
              const word = layout.texts[String(wi)] ?? "";
              const on = wi === active[1];
              return (
                <span key={wi}>
                  {i > 0 ? joiner : ""}
                  <span style={on ? { color: style.highlight_color ?? CAPTION_HIGHLIGHT_DEFAULT, fontSize: look.pop !== 100 ? `${look.pop}%` : undefined } : undefined}>{word}</span>
                </span>
              );
            })}
          </span>
        </div>
      ))}
    </div>
  );
}
