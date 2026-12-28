import { describe, expect, it } from "vitest";
import { ariaShortcut } from "./shortcut";

describe("shortcuts for screen readers", () => {
  it("names keys the way aria-keyshortcuts expects", () => {
    expect(ariaShortcut("Ctrl+Shift+Z")).toBe("Control+Shift+Z");
    expect(ariaShortcut("⌘+D")).toBe("Meta+D");
    expect(ariaShortcut("↑")).toBe("ArrowUp");
    expect(ariaShortcut("+")).toBe("Plus");
    expect(ariaShortcut("S or Ctrl+B")).toBe("S");
    expect(ariaShortcut("Space")).toBe("Space");
  });
});
