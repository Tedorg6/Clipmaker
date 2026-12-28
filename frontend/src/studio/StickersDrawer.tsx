// The Stickers drawer: emoji (searchable), callouts, shapes, a progress bar, and pictures you import yourself.
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Check, Circle, Highlighter, Minus, RectangleHorizontal, Search, Trash2, Upload, X, type LucideIcon } from "lucide-react";
import { api, toFriendly, type RegistryEntry } from "../api/client";
import { Button, IconButton, Input, toast } from "../ui";
import type { Doc, ShapeItem } from "./doc";
import { importFile, refreshLibrary, useLibrary } from "./library";
import { addImage, addProgress, addShape, addSticker, allLayers, CALLOUT_SIZE, SHAPES } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import { useEditor, type EditorStore } from "./store";
import { DrawerEmpty } from "./DrawerEmpty";
import { selectAdded } from "./keys";

const SHAPE_ICONS: Record<ShapeItem["shape"], LucideIcon> = {
  arrow: ArrowRight, circle: Circle, rect: RectangleHorizontal, underline: Minus, highlight: Highlighter, check: Check, cross: X,
};


export default function StickersDrawer({ store, engine, stickers, projectId }: { store: EditorStore; engine: PreviewEngine | null; stickers: RegistryEntry[]; projectId: number }) {
  const [q, setQ] = useState("");
  // 500 emoji: the first two groups show at once, the rest a moment later, so the drawer opens without a wait.
  const [everything, setEverything] = useState(false);
  useEffect(() => {
    const id = window.setTimeout(() => setEverything(true), 120);
    return () => window.clearTimeout(id);
  }, []);
  const lib = useLibrary(projectId);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const progress = useEditor(store, (s) => allLayers(s.doc).find((i) => i.type === "progress"));
  const at = () => engine?.time ?? store.getState().playhead;
  const hasAny = useEditor(store, (s) => allLayers(s.doc).some((l) => l.type === "sticker" || l.type === "shape" || l.type === "image"));
  const added = (label: string, make: (d: Doc) => string) => {
    let id = "";
    store.getState().edit(label, (d) => void (id = make(d)));
    selectAdded(store, engine, id ? [id] : []);
  };

  const callouts = useMemo(() => stickers.filter((s) => s.meta?.group === "Callouts"), [stickers]);
  const shown = useMemo(() => {
    const emoji = stickers.filter((s) => s.meta?.group !== "Callouts");
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const list = words.length ? emoji.filter((s) => words.every((w) => s.name.toLowerCase().includes(w) || String(s.meta?.char) === w)) : emoji;
    const groups = new Map<string, RegistryEntry[]>();
    for (const s of list) {
      const g = words.length ? "Found" : String(s.meta?.group ?? "Other");
      groups.set(g, [...(groups.get(g) ?? []), s]);
    }
    return groups;
  }, [q, stickers]);

  const remove = async (id: number, name: string) => {
    try {
      const refused = await api.deleteAsset(id);
      if (refused && refused.used_by.length) {
        toast(`“${name}” is used by ${refused.used_by.length === 1 ? "a clip" : `${refused.used_by.length} clips`}. Remove it there first.`);
        return;
      }
      await refreshLibrary(projectId);
    } catch (e) {
      toast(toFriendly(e).title);
    }
  };

  return (
    <div className="space-y-5 px-4 pb-6 pt-3">
      {!hasAny && (
        <DrawerEmpty title="No stickers yet." action="Add an arrow" onAction={() => added("Added a shape: Arrow", (d) => addShape(d, "arrow", at()))}>
          An arrow points at what matters; drag it into place on the preview.
        </DrawerEmpty>
      )}
      <section aria-labelledby="emoji-head">
        <h3 id="emoji-head" className="sr-only">Emoji</h3>
        <label className="relative block">
          <span className="sr-only">Search emoji</span>
          <Search aria-hidden size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <Input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search emoji" className="pl-9" />
        </label>
        <div className="mt-3 max-h-[19rem] overflow-y-auto pr-1">
          {shown.size === 0 && <p className="py-4 text-center text-sm text-muted">No emoji match “{q}”.</p>}
          {[...shown].slice(0, everything || q ? undefined : 2).map(([group, list]) => (
            <div key={group} role="group" aria-label={group} className="mb-3 [contain-intrinsic-size:auto_12rem] [content-visibility:auto]">
              {!q && <p className="mb-1 text-sm font-semibold text-muted">{group}</p>}
              <div className="grid grid-cols-6 gap-1">
                {list.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    title={s.name}
                    aria-label={s.name}
                    onClick={() => added(`Added ${s.name}`, (d) => addSticker(d, String(s.meta?.char), at()))}
                    className="flex aspect-square items-center justify-center rounded-md hover:bg-raised focus-visible:bg-raised"
                  >
                    <img src={`/api/emoji/${s.id}.webp`} alt="" loading="lazy" decoding="async" className="h-7 w-7" />
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      {callouts.length > 0 && (
        <section aria-labelledby="callouts-head">
          <h3 id="callouts-head" className="mb-2 text-sm font-semibold text-muted">Callouts</h3>
          <p className="mb-2 text-sm text-muted">Ask people to follow, like or comment.</p>
          <div className="grid grid-cols-3 gap-1">
            {callouts.map((s) => (
              <button key={s.id} type="button" aria-label={s.name} title={s.name}
                onClick={() => added(`Added a callout: ${s.name}`, (d) => addSticker(d, String(s.meta?.char), at(), CALLOUT_SIZE))}
                className="flex items-center justify-center rounded-md p-1 hover:bg-raised focus-visible:bg-raised">
                {/* The word is part of the picture. */}
                <img src={`/api/emoji/${s.id}.webp`} alt="" loading="lazy" decoding="async" className="h-20 w-20" />
              </button>
            ))}
          </div>
        </section>
      )}

      <section aria-labelledby="shapes-head">
        <h3 id="shapes-head" className="mb-2 text-sm font-semibold text-muted">Shapes</h3>
        <div className="grid grid-cols-4 gap-1">
          {SHAPES.map((s) => {
            const Icon = SHAPE_ICONS[s.id];
            return (
              <button key={s.id} type="button" onClick={() => added(`Added a shape: ${s.label}`, (d) => addShape(d, s.id, at()))}
                className="flex flex-col items-center gap-1 rounded-md px-1 py-2 text-xs hover:bg-raised focus-visible:bg-raised">
                <Icon aria-hidden size={22} />
                {s.label}
              </button>
            );
          })}
        </div>
      </section>

      <section aria-labelledby="progress-head">
        <h3 id="progress-head" className="mb-2 text-sm font-semibold text-muted">Progress bar</h3>
        <p className="mb-2 text-sm text-muted">A bar along the edge that fills up as the clip plays.</p>
        {progress ? (
          <Button size="sm" onClick={() => store.getState().select([progress.id])}>Change the progress bar</Button>
        ) : (
          <Button size="sm" onClick={() => added("Added a progress bar", (d) => addProgress(d))}>Add a progress bar</Button>
        )}
      </section>

      <section aria-labelledby="images-head">
        <h3 id="images-head" className="mb-2 text-sm font-semibold text-muted">My pictures</h3>
        <p className="mb-3 text-sm text-muted">PNG, JPG or WebP. Use pictures you own or have permission to use.</p>
        <input
          ref={input}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          className="sr-only"
          tabIndex={-1}
          aria-hidden
          onChange={async (e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            setBusy(true);
            const a = await importFile(projectId, "image", f);
            setBusy(false);
            if (a) added("Added a picture", (d) => addImage(d, a.id, a.name, at()));
          }}
        />
        <Button size="sm" icon={Upload} onClick={() => input.current?.click()} disabled={busy}>{busy ? "Adding…" : "Add a picture"}</Button>
        {lib.images.length > 0 && (
          <ul className="mt-3 grid grid-cols-3 gap-2">
            {lib.images.map((a) => (
              <li key={a.id} className="group relative">
                <button type="button" title={`Add ${a.name}`} aria-label={`Add ${a.name}`} onClick={() => added("Added a picture", (d) => addImage(d, a.id, a.name, at()))}
                  className="checker block aspect-square w-full overflow-hidden rounded-md border border-line hover:border-control-edge">
                  <img src={a.url} alt="" loading="lazy" className="h-full w-full object-contain" />
                </button>
                <IconButton size="sm" label={`Remove ${a.name}`} icon={Trash2} className="absolute right-0.5 top-0.5 bg-panel/90 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100"
                  onClick={() => void remove(a.id, a.name)} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
