// The shortcut shown in a tooltip ("⌘+Shift+Z", "↑", "+") as aria-keyshortcuts wants it ("Meta+Shift+Z").

const KEY_NAMES: Record<string, string> = { "Ctrl/Cmd": "Control", Ctrl: "Control", "⌘": "Meta", "↑": "ArrowUp", "↓": "ArrowDown", "←": "ArrowLeft", "→": "ArrowRight" };

export function ariaShortcut(shortcut: string): string {
  const first = shortcut.split(/\s*(?:,|or)\s*/)[0].trim();
  if (first === "+") return "Plus"; // "+" itself joins keys in aria-keyshortcuts
  return first
    .split(/\s*[+ ]\s*/)
    .map((k) => KEY_NAMES[k] ?? k)
    .join("+");
}
