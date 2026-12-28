// Ctrl/Cmd+K: search every editor action by name and run it. A text box with a list under it (a combobox):
// type to narrow, ↑ and ↓ to move, Enter to run, Escape to close.
import { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";
import { Search } from "lucide-react";
import { Kbd } from "../ui";
import { searchCommands, type Command } from "./commands";
import { modKey } from "./keys";

export function CommandPalette({ open, commands, onClose }: { open: boolean; commands: () => Command[]; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const id = useId();
  // The list is built when the palette opens, so it matches the editor at that moment (selection, registry).
  const build = useRef(commands);
  build.current = commands;
  const all = useMemo(() => (open ? build.current() : []), [open]);
  const found = useMemo(() => searchCommands(all, query), [all, query]);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      setQuery("");
      setActive(0);
      d.showModal();
      input.current?.focus();
    }
    if (!open && d.open) d.close();
  }, [open]);

  useEffect(() => setActive(0), [query]);
  useEffect(() => {
    listRef.current?.querySelector(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const run = (c: Command | undefined) => {
    if (!c) return;
    onClose();
    // After the dialog has closed, so focus is back in the editor and the action's own dialogs can open.
    window.setTimeout(c.run, 0);
  };

  const mod = modKey();
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onCancel={onClose}
      aria-label="Search all commands"
      className="mx-auto mt-[12vh] w-[min(94vw,36rem)] overflow-hidden rounded-lg border border-line bg-panel p-0 text-paper shadow-float backdrop:bg-scrim"
      onClick={(e) => {
        if (e.target === ref.current) onClose(); // a click on the dimmed page
      }}
    >
      <div className="flex items-center gap-2 border-b border-line px-4">
        <Search aria-hidden size={18} className="shrink-0 text-muted" />
        <input
          ref={input}
          role="combobox"
          aria-expanded="true"
          aria-controls={`${id}-list`}
          aria-activedescendant={found[active] ? `${id}-${active}` : undefined}
          aria-autocomplete="list"
          aria-label="Search all commands"
          placeholder="Try “add text” or “warm look”"
          className="h-12 min-w-0 flex-1 bg-transparent text-base text-paper placeholder:text-muted focus:outline-none"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              if (!found.length) return;
              setActive((a) => (a + (e.key === "ArrowDown" ? 1 : -1) + found.length) % found.length);
            } else if (e.key === "Home" && e.ctrlKey) {
              setActive(0);
            } else if (e.key === "Enter") {
              e.preventDefault();
              run(found[active]);
            }
          }}
        />
      </div>
      <ul ref={listRef} id={`${id}-list`} role="listbox" aria-label="Commands" className="max-h-[min(24rem,60dvh)] overflow-y-auto py-1">
        {found.map((c, i) => (
          <li
            key={c.id}
            id={`${id}-${i}`}
            data-i={i}
            role="option"
            aria-selected={i === active}
            className={`flex cursor-pointer items-center gap-3 px-4 py-2 text-sm ${i === active ? "bg-raised" : ""}`}
            onMouseMove={() => i !== active && setActive(i)}
            onClick={() => run(c)}
          >
            <span className="min-w-0 flex-1 truncate">{c.label}</span>
            {c.shortcut && (
              <span className="flex shrink-0 items-center gap-0.5" aria-label={`Shortcut ${c.shortcut.replace("Mod", mod)}`}>
                {c.shortcut.replace("Mod", mod).split(" ").map((k, j) => (
                  <Fragment key={j}>
                    <Kbd>{k}</Kbd>
                  </Fragment>
                ))}
              </span>
            )}
          </li>
        ))}
      </ul>
      {!found.length && <p className="px-4 pb-4 pt-2 text-sm text-muted" role="status">Nothing matches “{query}”. Try one word, like “text”, “look” or “music”.</p>}
      <p className="border-t border-line px-4 py-2 text-xs text-muted">
        <Kbd>↑</Kbd> <Kbd>↓</Kbd> to move, <Kbd>Enter</Kbd> to run, <Kbd>Esc</Kbd> to close
      </p>
    </dialog>
  );
}
