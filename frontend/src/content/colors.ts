// Colors that belong to the video itself (captions, text, the black around a picture), not to the
// interface. They are the same in light and dark mode and are burned into exports, so they live here
// rather than in the design tokens. This is the one other file allowed to hold hex colors.

export const VIDEO_BLACK = "#000000";
export const VIDEO_WHITE = "#FFFFFF";

/** Caption defaults, matching CaptionStyle in backend/models.py. */
export const CAPTION_TEXT_DEFAULT = "#FFFFFF";
export const CAPTION_HIGHLIGHT_DEFAULT = "#FFD60A";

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
