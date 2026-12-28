// The Effects drawer: the effects to add at the playhead (hovering shows one on the preview at once), and the
// ones on this piece with their settings. Advanced mode can also reorder them (drawn from the top down) and
// switch them off without losing their settings.
import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import type { RegistryEntry } from "../api/client";
import { IconButton, Segmented, Slider, Switch } from "../ui";
import { itemDuration, mainTrack } from "./doc";
import { addEffect, moveEffect, removeEffect, targetPieces, updateEffect } from "./look-ops";
import type { PreviewEngine } from "./preview/engine";
import { peek, useEditor, type EditorStore } from "./store";
import { DrawerEmpty } from "./DrawerEmpty";

export default function EffectsDrawer({ store, engine, registry, advanced }: {
  store: EditorStore; engine: PreviewEngine | null; registry: RegistryEntry[]; advanced: boolean;
}) {
  const doc = useEditor(store, (s) => s.doc);
  const selection = useEditor(store, (s) => s.selection);
  const [time, setTime] = useState(0);
  useEffect(() => engine?.subscribe((t, playing) => !playing && setTime(t)), [engine]);
  const effects = useMemo(() => registry.filter((e) => e.kind === "effect"), [registry]);
  const byId = useMemo(() => new Map(effects.map((e) => [e.id, e])), [effects]);
  const pieces = targetPieces(doc, selection, time);
  const ids = pieces.map((p) => p.id);
  const one = pieces.length === 1 ? pieces[0] : null;
  const edit = store.getState().edit;
  const end = () => store.getState().endGroup();
  const all = mainTrack(doc).items;
  const which = pieces.length > 1 ? `the ${pieces.length} selected pieces`
    : all.length > 1 ? `piece ${all.findIndex((i) => i.id === one?.id) + 1} of ${all.length}` : "the clip";

  return (
    <div className="px-4 pb-6 pt-3">
      {!all.some((p) => p.effects?.length) && effects.length > 0 && (
        <div className="mb-3">
          <DrawerEmpty title="No effects yet." action={`Add ${(byId.get("shake") ?? effects[0]).name}`} onAction={() => {
            const e = byId.get("shake") ?? effects[0];
            edit(`Added the ${e.name} effect`, (d) => addEffect(d, ids, e.id, time));
          }}>
            Point at one to see it on the preview.
          </DrawerEmpty>
        </div>
      )}
      <p className="mb-3 text-sm text-muted">Added at the playhead{all.length > 1 ? `, to ${which}` : ""}.</p>
      <div className="grid grid-cols-2 gap-2" onMouseLeave={() => peek(store, null)}>
        {effects.map((e) => (
          <button
            key={e.id}
            type="button"
            title={e.description ?? undefined}
            onMouseEnter={() => peek(store, (d) => addEffect(d, ids, e.id, time))}
            onFocus={() => peek(store, (d) => addEffect(d, ids, e.id, time))}
            onBlur={() => peek(store, null)}
            onClick={() => {
              peek(store, null);
              edit(`Added the ${e.name} effect`, (d) => addEffect(d, ids, e.id, time));
            }}
            className="flex flex-col justify-start rounded-md border border-line px-3 py-2 text-left hover:border-control-edge focus-visible:border-amber"
          >
            <span className="block text-sm font-semibold">{e.name}</span>
            <span className="block text-xs leading-snug text-muted">{e.description}</span>
          </button>
        ))}
      </div>

      {one && (one.effects ?? []).length > 0 && (
        <>
          <h3 className="mb-2 mt-6 text-sm font-semibold">On this piece{advanced ? ", drawn from the top down" : ""}</h3>
          <ol className="flex flex-col gap-3">
            {(one.effects ?? []).map((fx, k) => {
              const entry = byId.get(fx.id);
              const name = entry?.name ?? fx.id;
              const piece = itemDuration(one);
              const set = (label: string, change: Parameters<typeof updateEffect>[3], group?: string) =>
                edit(label, (d) => updateEffect(d, one.id, k, change), group);
              return (
                <li key={k} className={`rounded-md border border-line p-3 ${fx.enabled === false ? "opacity-60" : ""}`}>
                  <div className="mb-2 flex items-center gap-1">
                    <span className="min-w-0 flex-1 truncate text-sm font-semibold">{name}</span>
                    {advanced && (
                      <span className="mr-1">
                        <Switch label={`${name} on`} checked={fx.enabled !== false}
                          onChange={(v) => set(v ? `Switched ${name} on` : `Switched ${name} off`, { enabled: v })} />
                      </span>
                    )}
                    {advanced && (
                      <>
                        <IconButton size="sm" label={`Move ${name} up`} icon={ArrowUp} disabled={k === 0}
                          onClick={() => edit(`Moved ${name} up`, (d) => moveEffect(d, one.id, k, -1))} />
                        <IconButton size="sm" label={`Move ${name} down`} icon={ArrowDown} disabled={k === (one.effects ?? []).length - 1}
                          onClick={() => edit(`Moved ${name} down`, (d) => moveEffect(d, one.id, k, 1))} />
                      </>
                    )}
                    <IconButton size="sm" label={`Remove ${name}`} icon={Trash2} onClick={() => edit(`Removed the ${name} effect`, (d) => removeEffect(d, one.id, k))} />
                  </div>
                  <div className="flex flex-col gap-3">
                    <Slider label="Starts at" value={Math.min(fx.start ?? 0, piece)} min={0} max={Math.max(0.1, Math.floor(piece * 10) / 10)} step={0.1}
                      unit=" s" onChange={(v) => set(`Moved the ${name} effect`, { start: v }, `fx-start-${k}`)} onCommit={end} />
                    {(entry?.settings ?? []).map((s) => {
                      const v = fx.params?.[s.key] ?? s.default;
                      if (s.kind === "choice") {
                        return (
                          <Segmented key={s.key} label={s.label} size="sm" value={String(v)}
                            options={(s.choices ?? []).map((c) => ({ value: c, label: c === "in" ? "In" : c === "out" ? "Out" : c }))}
                            onChange={(c) => set(`Changed ${name}'s ${s.label.toLowerCase()}`, { params: { [s.key]: c } })} />
                        );
                      }
                      const isLength = s.key === "length";
                      return (
                        <Slider key={s.key} label={s.label} value={Number(v)} min={s.min ?? 0} max={s.max ?? 1} step={s.step ?? 1}
                          defaultValue={Number(s.default)} format={isLength ? (x) => (x <= 0 ? "to the end of the piece" : `${x} seconds`) : undefined}
                          onChange={(x) => set(`Changed ${name}'s ${s.label.replace(/ \(.*\)/, "").toLowerCase()}`, { params: { [s.key]: x } }, `fx-${s.key}-${k}`)}
                          onCommit={end} />
                      );
                    })}
                  </div>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </div>
  );
}
