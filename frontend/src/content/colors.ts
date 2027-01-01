// Colors that belong to the video itself (captions, text, the black around a picture), not to the
// interface. They are the same in light and dark mode and are burned into exports, so they live here
// rather than in the design tokens. This is the one other file allowed to hold hex colors.

export const VIDEO_BLACK = "#000000";
export const VIDEO_WHITE = "#FFFFFF";
/** Where a background gradient starts when both its colours are the same (a deep slate into black). */
export const GRADIENT_TOP = "#2B3A55";

/** Caption defaults, matching CaptionStyle in backend/models.py. */
export const CAPTION_TEXT_DEFAULT = "#FFFFFF";
export const CAPTION_HIGHLIGHT_DEFAULT = "#FFD60A";
/** Key words, when they aren't being said. */
export const CAPTION_KEYWORD_DEFAULT = "#4ADE80";

export const CAPTION_HIGHLIGHTS = [
  { value: "#FFD60A", label: "Yellow" },
  { value: "#4ADE80", label: "Green" },
  { value: "#38BDF8", label: "Blue" },
  { value: "#F472B6", label: "Pink" },
  { value: "#FB923C", label: "Orange" },
  { value: "#FFFFFF", label: "White" },
];

export const CAPTION_TEXT_COLORS = [
  { value: "#FFFFFF", label: "White" },
  { value: "#FFD60A", label: "Yellow" },
  { value: "#E5E7EB", label: "Light grey" },
];

/** Colors for text, shapes and bars put on the video (the editor's layers). */
export const LAYER = {
  white: "#FFFFFF",
  black: "#000000",
  ink: "#111111",
  yellow: "#FFD60A",
  green: "#22C55E",
  red: "#EF4444",
};

export const LAYER_SWATCHES = [
  { value: "#FFFFFF", label: "White" },
  { value: "#111111", label: "Black" },
  { value: "#FFD60A", label: "Yellow" },
  { value: "#4ADE80", label: "Green" },
  { value: "#38BDF8", label: "Blue" },
  { value: "#F472B6", label: "Pink" },
  { value: "#FB923C", label: "Orange" },
  { value: "#EF4444", label: "Red" },
];

/** A stand-in for a video frame behind the logo watermark's preview in Settings (a dim, neutral scene). */
export const SAMPLE_FRAME = "linear-gradient(to bottom, #2B3A4A, #3B4F5F, #1D2731)";
