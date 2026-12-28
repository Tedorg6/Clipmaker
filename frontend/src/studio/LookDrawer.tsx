// The Look drawer: ten looks with thumbnails of the current frame, their strength, the adjustments, a button
// that shows the picture without any of it while held, and one that puts the same look on every piece.
// Hovering over a look shows it on the preview straight away (a peek, not saved).
import { useEffect, useMemo, useRef, useState } from "react";
import type { RegistryEntry } from "../api/client";
import { Button, rovingKeys, Slider } from "../ui";
import { mainTrack } from "./doc";
import { applyLook, COLOUR_ADJUST, DETAIL_ADJUST, type RGB } from "./grade";
import { lookToAll, resetAdjust, setAdjust, setLook, setStrength, targetPieces } from "./look-ops";
import type { PreviewEngine } from "./preview/engine";
import { peek, useEditor, type EditorStore } from "./store";
import { DrawerEmpty } from "./DrawerEmpty";

const TW = 72;
const TH = 96;

function useThumbs(engine: PreviewEngine | null, looks: RegistryEntry[], key: string): Record<string, string> {
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  useEffect(() => {
    if (!engine) return;
    let timer = 0;
    const make = () => {
      const base = engine.grab(TW, TH);
      if (!base) return;
      const out: Record<string, string> = {};
      const c = document.createElement("canvas");
      c.width = TW;
      c.height = TH;
      const ctx = c.getContext("2d")!;
      for (const id of ["none", ...looks.map((l) => l.id)]) {
        const img = new ImageData(new Uint8ClampedArray(base.data), TW, TH);
        if (id !== "none") {
          const d = img.data;
          for (let i = 0; i < d.length; i += 4) {
            const c3 = applyLook([d[i] / 255, d[i + 1] / 255, d[i + 2] / 255] as RGB, id, 1);
            d[i] = c3[0] * 255;
            d[i + 1] = c3[1] * 255;
            d[i + 2] = c3[2] * 255;
          }
        }
        ctx.putImageData(img, 0, 0);
        out[id] = c.toDataURL("image/jpeg", 0.85);
      }
      setThumbs(out);
    };
    // Again when the playhead rests somewhere new: the thumbnails show the frame you are looking at.
    let last = -1;
    const off = engine.subscribe((t, playing) => {
      if (playing || Math.abs(t - last) < 1e-3) return;
      last = t;
      window.clearTimeout(timer);
      timer = window.setTimeout(make, 250);
    });
    return () => {
      off();
      window.clearTimeout(timer);
    };
  }, [engine, looks, key]);
  return thumbs;
}

export default function LookDrawer({ store, engine, registry }: { store: EditorStore; engine: PreviewEngine | null; registry: RegistryEntry[] }) {
  const doc = useEditor(store, (s) => s.doc);
  const selection = useEditor(store, (s) => s.selection);
  const [time, setTime] = useState(0);
  useEffect(() => engine?.subscribe((t, playing) => !playing && setTime(t)), [engine]);
  const looks = useMemo(() => registry.filter((e) => e.kind === "look"), [registry]);
  const adjustments = useMemo(() => new Map(registry.filter((e) => e.kind === "adjust").map((e) => [e.id, e])), [registry]);
  const pieces = targetPieces(doc, selection, time);
  const ids = pieces.map((p) => p.id);
  const first = pieces[0];
  const thumbs = useThumbs(engine, looks, ids.join(","));
  const [holding, setHolding] = useState(false);
  const holdRef = useRef(false);
  const edit = store.getState().edit;
  const end = () => store.getState().endGroup();
  const all = mainTrack(doc).items;
  const which = pieces.length > 1 ? `the ${pieces.length} selected pieces`
    : all.length > 1 ? `piece ${all.findIndex((i) => i.id === first?.id) + 1} of ${all.length}` : "the clip";

  const hold = (on: boolean) => {
    if (holdRef.current === on) return;
    holdRef.current = on;
    setHolding(on);
    engine?.setOriginal(on);
  };
  useEffect(() => () => engine?.setOriginal(false), [engine]);

  if (!first) return null;
  const current = first.look?.id ?? null;
  const choices = [{ id: "none", name: "None", description: "The picture as it was filmed." } as RegistryEntry, ...looks];
  const choose = (id: string) => {
    peek(store, null);
    const name = looks.find((l) => l.id === id)?.name;
    edit(id === "none" ? "Took the look off" : `Applied the ${name} look`, (d) => setLook(d, ids, id === "none" ? null : id));
  };
  const adjust = (first.adjust ?? {}) as Record<string, number>;
  const slider = (key: string) => {
    const entry = adjustments.get(key);
    if (!entry) return null;
    const low = entry.settings?.[0]?.min ?? -100;
    return (
      <Slider
        key={key}
        label={entry.name}
        value={Math.round((adjust[key] ?? 0) * 100)}
        min={low}
        max={100}
        defaultValue={0}
        onChange={(v) => edit(`Changed the ${entry.name.toLowerCase()}`, (d) => setAdjust(d, ids, key, v / 100), `adjust-${key}`)}
        onCommit={end}
      />
    );
  };

  return (
    <div className="px-4 pb-6 pt-3">
      {!all.some((p) => p.look || Object.values(p.adjust ?? {}).some((v) => v)) && looks.length > 0 && (
        <div className="mb-3">
          <DrawerEmpty title="No look yet." action={`Try ${(looks.find((l) => l.id === "warm") ?? looks[0]).name}`} onAction={() => choose((looks.find((l) => l.id === "warm") ?? looks[0]).id)}>
            Point at a look to see it on the preview.
          </DrawerEmpty>
        </div>
      )}
      {all.length > 1 && <p className="mb-3 text-sm text-muted">For {which}.</p>}
      <div role="radiogroup" aria-label="Look" className="grid grid-cols-4 gap-2" onMouseLeave={() => peek(store, null)}>
        {choices.map((l) => {
          const on = (current ?? "none") === l.id;
          return (
            <button
              key={l.id}
              type="button"
              role="radio"
              aria-checked={on}
              tabIndex={on ? 0 : -1}
              onKeyDown={(e) => rovingKeys(e, choices.map((c) => c.id), current ?? "none", choose)}
              title={l.description ?? undefined}
              onMouseEnter={() => peek(store, (d) => setLook(d, ids, l.id === "none" ? null : l.id))}
              onFocus={() => peek(store, (d) => setLook(d, ids, l.id === "none" ? null : l.id))}
              onBlur={() => peek(store, null)}
              onClick={() => choose(l.id)}
              className={`flex flex-col overflow-hidden rounded-md border text-left ${on ? "border-amber ring-2 ring-amber" : "border-line hover:border-control-edge"}`}
            >
              <span aria-hidden className="block aspect-[3/4] w-full bg-black">
                {thumbs[l.id] && <img src={thumbs[l.id]} alt="" className="h-full w-full object-cover" />}
              </span>
              <span className="truncate px-1 py-0.5 text-xs font-semibold">{l.name}</span>
            </button>
          );
        })}
      </div>

      {current && (
        <div className="mt-4">
          <Slider
            label="Strength"
            value={Math.round((first.look?.strength ?? 1) * 100)}
            min={0}
            max={100}
            defaultValue={100}
            unit="%"
            onChange={(v) => edit("Changed the look's strength", (d) => setStrength(d, ids, v / 100), "look-strength")}
            onCommit={end}
          />
        </div>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        {(current || Object.keys(adjust).length > 0) && <Button
          size="sm"
          variant="secondary"
          aria-pressed={holding}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            hold(true);
          }}
          onPointerUp={() => hold(false)}
          onPointerCancel={() => hold(false)}
          onKeyDown={(e) => (e.key === " " || e.key === "Enter") && !e.repeat && hold(true)}
          onKeyUp={() => hold(false)}
          onBlur={() => hold(false)}
        >
          Hold to see the original
        </Button>}
        {all.length > 1 && (
          <Button size="sm" variant="quiet" onClick={() => edit("Used the same look on every piece", (d) => lookToAll(d, first.id))}>
            Use on every piece
          </Button>
        )}
      </div>

      {[["Color", COLOUR_ADJUST], ["Detail", DETAIL_ADJUST]].map(([title, keys]) => {
        const shown = (keys as readonly string[]).filter((k) => adjustments.has(k));
        return shown.length ? (
          <section key={title as string}>
            <h3 className="mb-2 mt-6 text-sm font-semibold">{title as string}</h3>
            <div className="flex flex-col gap-3">{shown.map(slider)}</div>
          </section>
        ) : null;
      })}
      {Object.keys(adjust).length > 0 && (
        <Button size="sm" variant="quiet" className="mt-4" onClick={() => edit("Reset the adjustments", (d) => resetAdjust(d, ids))}>
          Reset the adjustments
        </Button>
      )}
    </div>
  );
}
