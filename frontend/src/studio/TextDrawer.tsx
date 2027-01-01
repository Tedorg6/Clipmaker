// The Text drawer: text presets to add at the playhead, and fonts you import yourself.
import { useEffect, useRef, useState } from "react";
import { Trash2, Upload } from "lucide-react";
import { api, toFriendly, type RegistryEntry } from "../api/client";
import { Button, IconButton, toast } from "../ui";
import { bank, type FontRef } from "./assets";
import { importFile, refreshLibrary, useLibrary } from "./library";
import { addText, allLayers, hookWords, TEXT_PRESETS } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import { useEditor, type EditorStore } from "./store";
import { DrawerEmpty } from "./DrawerEmpty";
import { selectAdded } from "./keys";

/** Load a font for showing samples in the interface; re-renders when it arrives. */
export function useFontFace(ref: FontRef | null): string | null {
  const [, bump] = useState(0);
  useEffect(() => bank.onChange(() => bump((n) => n + 1)), []);
  return ref ? bank.face(ref) : null;
}

export function builtinRef(fonts: RegistryEntry[], id: string): FontRef | null {
  const f = fonts.find((x) => x.id === id);
  if (!f) return null;
  const file = String(f.meta?.file);
  return { key: file, family: String(f.meta?.family), url: `/fonts/${file}`, metricsUrl: `/api/fonts/${file}/metrics` };
}

function PresetButton({ preset, fonts, onAdd }: { preset: (typeof TEXT_PRESETS)[number]; fonts: RegistryEntry[]; onAdd: () => void }) {
  const sample = preset.make(0, 10);
  const st = sample.style;
  const face = useFontFace(builtinRef(fonts, st.font));
  const line = sample.text.split("\n")[0];
  return (
    <button
      type="button"
      onClick={onAdd}
      title={preset.help}
      className="group flex flex-col overflow-hidden rounded-md border border-line text-left hover:border-control-edge focus-visible:border-amber"
    >
      <span aria-hidden className="flex h-16 items-center justify-center overflow-hidden bg-black px-2">
        <span
          className="max-w-full truncate leading-tight"
          style={{
            fontFamily: face ? `"${face}"` : undefined,
            fontSize: Math.max(12, Math.min(22, st.size / 5)),
            color: st.fill,
            textTransform: st.uppercase ? "uppercase" : undefined,
            background: st.box ? st.box.color : undefined,
            borderRadius: st.box ? Math.min(10, st.box.radius / 3) : undefined,
            padding: st.box ? "2px 8px" : undefined,
            // Under the letters, as the preview and the export draw outlines; on top it would eat into small type.
            WebkitTextStroke: st.stroke.width ? `2px ${st.stroke.color}` : undefined,
            paintOrder: "stroke fill",
          }}
        >
          {line}
        </span>
      </span>
      <span className="px-2 py-1.5 text-sm font-medium">{preset.label}</span>
    </button>
  );
}

export default function TextDrawer({ store, engine, fonts, projectId }: { store: EditorStore; engine: PreviewEngine | null; fonts: RegistryEntry[]; projectId: number }) {
  const lib = useLibrary(projectId);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const hasText = useEditor(store, (s) => allLayers(s.doc).some((l) => l.type === "text"));
  const hook = TEXT_PRESETS.findIndex((p) => p.id === "hook");
  const add = (i: number) => {
    const at = engine?.time ?? store.getState().playhead;
    let id = "";
    const p = TEXT_PRESETS[i];
    store.getState().edit(`Added a text: ${p.label}`, (d) => void (id = addText(d, p, at, hookWords(p, store.getState().title))));
    selectAdded(store, engine, id ? [id] : []);
  };
  const remove = async (id: number, name: string) => {
    try {
      const refused = await api.deleteAsset(id);
      if (refused && refused.used_by.length) {
        toast(`“${name}” is used by ${refused.used_by.length === 1 ? "a clip" : `${refused.used_by.length} clips`}. Choose another font there first.`);
        return;
      }
      await refreshLibrary(projectId);
    } catch (e) {
      toast(toFriendly(e).title);
    }
  };
  return (
    <div className="space-y-5 px-4 pb-6 pt-3">
      {!hasText && hook >= 0 && (
        <DrawerEmpty title="No text on this clip yet." action="Add a hook" onAction={() => add(hook)}>A hook puts big words on the first 3 seconds.</DrawerEmpty>
      )}
      <section aria-labelledby="text-presets">
        <h3 id="text-presets" className="mb-2 text-sm font-semibold text-muted">Add at the playhead <span className="font-normal">(T)</span></h3>
        <div className="grid grid-cols-2 gap-2">
          {TEXT_PRESETS.map((p, i) => <PresetButton key={p.id} preset={p} fonts={fonts} onAdd={() => add(i)} />)}
        </div>
      </section>
      <section aria-labelledby="my-fonts">
        <h3 id="my-fonts" className="mb-2 text-sm font-semibold text-muted">My fonts</h3>
        <p className="mb-3 text-sm text-muted">Add a TTF or OTF font, then pick it under Text in the inspector. Use fonts whose license allows them in videos you publish.</p>
        <input
          ref={input}
          type="file"
          accept=".ttf,.otf,font/ttf,font/otf"
          className="sr-only"
          tabIndex={-1}
          aria-hidden
          onChange={async (e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            setBusy(true);
            const a = await importFile(projectId, "font", f);
            setBusy(false);
            if (a) toast(`Added the font “${a.family || a.name}”.`);
          }}
        />
        <Button size="sm" icon={Upload} onClick={() => input.current?.click()} disabled={busy}>{busy ? "Adding…" : "Add a font"}</Button>
        {lib.fonts.length > 0 && (
          <ul className="mt-3 divide-y divide-line rounded-md border border-line">
            {lib.fonts.map((f) => (
              <li key={f.id} className="flex items-center gap-2 px-3 py-2">
                <FontName id={f.id} family={f.family || f.name} />
                <IconButton size="sm" label={`Remove ${f.family || f.name}`} icon={Trash2} onClick={() => void remove(f.id, f.family || f.name)} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function FontName({ id, family }: { id: number; family: string }) {
  const face = useFontFace({ key: `asset-${id}`, family, url: `/api/assets/${id}/file`, metricsUrl: `/api/assets/${id}/metrics` });
  return <span className="min-w-0 flex-1 truncate text-base" style={{ fontFamily: face ? `"${face}"` : undefined }}>{family}</span>;
}
