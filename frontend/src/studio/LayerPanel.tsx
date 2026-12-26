// The inspector for a text, sticker, picture, shape or progress bar: what it says, how it looks, where it
// sits, how it comes and goes, and when. Every number has a slider and a typed value; double-click a
// label to put it back.
import { ArrowDown, ArrowUp, Copy, Trash2 } from "lucide-react";
import type { RegistryEntry } from "../api/client";
import { LAYER, LAYER_SWATCHES } from "../content/colors";
import { formatClock } from "./geometry";
import { Button, ColorPicker, IconButton, Segmented, Select, Slider, TextArea, Toggle } from "../ui";
import type { Doc, ImageItem, OverlayItem, ProgressItem, ShapeItem, StickerItem, TextItem, TextStyle } from "./doc";
import { useLibrary } from "./library";
import { duplicateLayer, findLayer, fontAsset, layerLabel, MIN_LAYER, removeLayers, reorderLayer, SHAPES, STYLE_DEFAULT, updateLayer } from "./overlay-ops";
import { Section } from "./Inspector";
import type { EditorStore } from "./store";

const KIND: Record<OverlayItem["type"], string> = { text: "Text", sticker: "Sticker", image: "Picture", shape: "Shape", progress: "Progress bar" };
const r = (v: number, d = 3) => Math.round(v * 10 ** d) / 10 ** d;

export default function LayerPanel({ store, doc, item, fonts, animations, projectId }: {
  store: EditorStore; doc: Doc; item: OverlayItem; fonts: RegistryEntry[]; animations: RegistryEntry[]; projectId: number;
}) {
  const edit = store.getState().edit;
  const end = () => store.getState().endGroup();
  const locked = findLayer(doc, item.id)?.track.locked ?? false;
  /** Change this layer; `key` names the control, so a slider drag is one undo step. */
  const set = <T extends OverlayItem>(label: string, recipe: (it: T) => void, key?: string) =>
    edit(label, (d) => updateLayer<T>(d, item.id, recipe), key ? `${item.id}-${key}` : undefined);
  const lib = useLibrary(projectId);

  return (
    <div>
      <Section
        title={KIND[item.type]}
        aside={
          <div className="flex items-center">
            <IconButton size="sm" label="Bring forward" icon={ArrowUp} disabled={locked} onClick={() => edit("Brought a layer forward", (d) => reorderLayer(d, item.id, 1))} />
            <IconButton size="sm" label="Send backward" icon={ArrowDown} disabled={locked} onClick={() => edit("Sent a layer backward", (d) => reorderLayer(d, item.id, -1))} />
            <IconButton size="sm" label="Duplicate" shortcut="Ctrl+D" icon={Copy} disabled={locked} onClick={() => edit("Duplicated a layer", (d) => {
              const id = duplicateLayer(d, item.id);
              if (id) store.getState().select([id]);
            })} />
            <IconButton size="sm" label="Delete" shortcut="Delete" icon={Trash2} disabled={locked} onClick={() => {
              edit("Deleted a layer", (d) => void removeLayers(d, [item.id]));
              store.getState().select([]);
            }} />
          </div>
        }
      >
        {locked && <p className="text-sm text-muted">This layer's track is locked. Unlock it on the timeline to change it.</p>}
        {item.type === "text" && <TextContent item={item} set={set} end={end} fonts={fonts} libFonts={lib.fonts.map((f) => ({ id: f.id, family: f.family || f.name }))} doc={doc} store={store} />}
        {item.type === "sticker" && <StickerContent item={item} set={set} end={end} />}
        {item.type === "image" && <ImageContent item={item} set={set} end={end} doc={doc} />}
        {item.type === "shape" && <ShapeContent item={item} set={set} end={end} />}
        {item.type === "progress" && <ProgressContent item={item} set={set} end={end} />}
      </Section>
      {item.type === "text" && <TextStyleSection item={item} set={set} end={end} />}
      {item.type !== "progress" && <PositionSection item={item} set={set} end={end} />}
      {item.type !== "progress" && <AnimationSection item={item} set={set} end={end} animations={animations} />}
      <TimingSection item={item} set={set} end={end} duration={doc.duration} />
    </div>
  );
}

type Setter = <T extends OverlayItem>(label: string, recipe: (it: T) => void, key?: string) => void;

// --- what it is ------------------------------------------------------------------------------------------

function TextContent({ item, set, end, fonts, libFonts, doc, store }: {
  item: TextItem; set: Setter; end: () => void; fonts: RegistryEntry[]; libFonts: { id: number; family: string }[]; doc: Doc; store: EditorStore;
}) {
  const st = item.style;
  const imported = Object.entries(doc.assets).filter(([, a]) => a.kind === "font");
  const chooseFont = (value: string) => {
    if (value.startsWith("lib:")) {
      const id = Number(value.slice(4));
      const fam = libFonts.find((f) => f.id === id)?.family ?? "Imported font";
      store.getState().edit("Changed the font", (d) => {
        const key = fontAsset(d, id, fam);
        updateLayer<TextItem>(d, item.id, (it) => void (it.style.font = key));
      });
    } else set<TextItem>("Changed the font", (it) => void (it.style.font = value));
  };
  const current = imported.find(([k]) => k === st.font);
  return (
    <>
      <div>
        <label htmlFor={`text-${item.id}`} className="mb-1.5 block text-sm font-semibold">Words</label>
        <TextArea
          id={`text-${item.id}`}
          value={item.text}
          maxLength={500}
          rows={Math.min(5, item.text.split("\n").length + 1)}
          onChange={(e) => e.target.value.trim() && set<TextItem>("Changed a text", (it) => void (it.text = e.target.value), "text")}
          onBlur={end}
        />
        <p className="mt-1 text-xs text-muted">Double-click the text on the preview to type there.</p>
      </div>
      <div>
        <label htmlFor={`font-${item.id}`} className="mb-1.5 block text-sm font-semibold">Font</label>
        <Select id={`font-${item.id}`} value={current ? `lib:${doc.assets[current[0]].libraryId}` : st.font} onChange={(e) => chooseFont(e.target.value)}>
          {fonts.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          {libFonts.length > 0 && (
            <optgroup label="My fonts">
              {libFonts.map((f) => <option key={f.id} value={`lib:${f.id}`}>{f.family}</option>)}
            </optgroup>
          )}
        </Select>
      </div>
      <Slider label="Size" value={st.size} min={16} max={300} step={1} defaultValue={STYLE_DEFAULT.size} unit="px"
        onChange={(v) => set<TextItem>("Changed the text size", (it) => void (it.style.size = v), "size")} onCommit={end} />
      <Toggle label="Capital letters" checked={st.uppercase} onChange={(v) => set<TextItem>(v ? "Text in capitals" : "Text in normal letters", (it) => void (it.style.uppercase = v))} />
    </>
  );
}

function StickerContent({ item, set, end }: { item: StickerItem; set: Setter; end: () => void }) {
  return (
    <Slider label="Size" value={item.size} min={40} max={1200} step={4} defaultValue={240} unit="px"
      onChange={(v) => set<StickerItem>("Resized a sticker", (it) => void (it.size = v), "size")} onCommit={end} />
  );
}

function ImageContent({ item, set, end, doc }: { item: ImageItem; set: Setter; end: () => void; doc: Doc }) {
  const a = doc.assets[item.assetId];
  return (
    <>
      {a?.name && <p className="truncate text-sm text-muted">{a.name}</p>}
      <Slider label="Width" value={item.width} min={40} max={Math.max(2000, doc.canvas.width * 2)} step={4} defaultValue={432} unit="px"
        onChange={(v) => set<ImageItem>("Resized a picture", (it) => void (it.width = v), "width")} onCommit={end} />
    </>
  );
}

function ShapeContent({ item, set, end }: { item: ShapeItem; set: Setter; end: () => void }) {
  return (
    <>
      <div>
        <label htmlFor={`shape-${item.id}`} className="mb-1.5 block text-sm font-semibold">Shape</label>
        <Select id={`shape-${item.id}`} value={item.shape} onChange={(e) => set<ShapeItem>("Changed the shape", (it) => void (it.shape = e.target.value as ShapeItem["shape"]))}>
          {SHAPES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
        </Select>
      </div>
      <ColorPicker label="Color" value={item.color} swatches={LAYER_SWATCHES} onChange={(c) => set<ShapeItem>("Changed the shape color", (it) => void (it.color = c.toUpperCase()), "color")} />
      <Slider label="Thickness" value={item.thickness} min={2} max={80} step={1} defaultValue={12} unit="px"
        onChange={(v) => set<ShapeItem>("Changed the line thickness", (it) => void (it.thickness = v), "thick")} onCommit={end} />
      <Slider label="Width" value={item.width} min={20} max={2000} step={4} defaultValue={SHAPES.find((s) => s.id === item.shape)?.w}
        unit="px" onChange={(v) => set<ShapeItem>("Resized a shape", (it) => void (it.width = v), "w")} onCommit={end} />
      {item.shape !== "underline" && item.shape !== "highlight" && (
        <Slider label="Height" value={item.height} min={20} max={2000} step={4} defaultValue={SHAPES.find((s) => s.id === item.shape)?.h}
          unit="px" onChange={(v) => set<ShapeItem>("Resized a shape", (it) => void (it.height = v), "h")} onCommit={end} />
      )}
      <Slider label="Draw on" value={item.drawOn} min={0} max={3} step={0.1} defaultValue={0.5} unit="s"
        format={(v) => (v === 0 ? "Off" : `${v.toFixed(1)} s`)}
        onChange={(v) => set<ShapeItem>("Changed how the shape draws on", (it) => void (it.drawOn = v), "draw")} onCommit={end} />
    </>
  );
}

function ProgressContent({ item, set, end }: { item: ProgressItem; set: Setter; end: () => void }) {
  return (
    <>
      <Segmented label="Where" value={item.position} options={[{ value: "top", label: "Top" }, { value: "bottom", label: "Bottom" }]}
        onChange={(v) => set<ProgressItem>(v === "top" ? "Progress bar at the top" : "Progress bar at the bottom", (it) => void (it.position = v))} />
      <ColorPicker label="Bar color" value={item.color} swatches={LAYER_SWATCHES} onChange={(c) => set<ProgressItem>("Changed the bar color", (it) => void (it.color = c.toUpperCase()), "color")} />
      <Slider label="Thickness" value={item.thickness} min={2} max={60} step={1} defaultValue={12} unit="px"
        onChange={(v) => set<ProgressItem>("Changed the bar thickness", (it) => void (it.thickness = v), "thick")} onCommit={end} />
      <ColorPicker label="Track color" value={item.trackColor} swatches={LAYER_SWATCHES} onChange={(c) => set<ProgressItem>("Changed the track color", (it) => void (it.trackColor = c.toUpperCase()), "track")} />
      <Slider label="Track opacity" value={Math.round(item.trackOpacity * 100)} min={0} max={100} step={5} defaultValue={25} unit="%"
        onChange={(v) => set<ProgressItem>("Changed the track opacity", (it) => void (it.trackOpacity = v / 100), "trackop")} onCommit={end} />
    </>
  );
}

// --- how text looks -----------------------------------------------------------------------------------------

function TextStyleSection({ item, set, end }: { item: TextItem; set: Setter; end: () => void }) {
  const st = item.style;
  const style = (label: string, patch: (s: TextStyle) => void, key?: string) => set<TextItem>(label, (it) => patch(it.style), key);
  return (
    <>
      <Section title="Style">
        <ColorPicker label={st.fill2 ? "Top color" : "Color"} value={st.fill} swatches={LAYER_SWATCHES} onChange={(c) => style("Changed the text color", (s) => void (s.fill = c.toUpperCase()), "fill")} />
        <Toggle label="Gradient" checked={!!st.fill2} onChange={(v) => style(v ? "Added a gradient" : "Removed the gradient", (s) => void (s.fill2 = v ? (s.fill.toUpperCase() === LAYER.yellow ? LAYER.white : LAYER.yellow) : null))} />
        {st.fill2 && <ColorPicker label="Bottom color" value={st.fill2} swatches={LAYER_SWATCHES} onChange={(c) => style("Changed the gradient", (s) => void (s.fill2 = c.toUpperCase()), "fill2")} />}
        <Slider label="Outline" value={st.stroke.width} min={0} max={20} step={0.5} defaultValue={0} unit="px"
          onChange={(v) => style("Changed the outline", (s) => void (s.stroke.width = v), "stroke")} onCommit={end} />
        {st.stroke.width > 0 && <ColorPicker label="Outline color" value={st.stroke.color} swatches={LAYER_SWATCHES} onChange={(c) => style("Changed the outline color", (s) => void (s.stroke.color = c.toUpperCase()), "strokec")} />}
        <Slider label="Letter spacing" value={st.letterSpacing} min={-10} max={40} step={0.5} defaultValue={0} unit="px"
          onChange={(v) => style("Changed the letter spacing", (s) => void (s.letterSpacing = v), "ls")} onCommit={end} />
        <Slider label="Line height" value={st.lineHeight} min={0.8} max={2.5} step={0.05} defaultValue={1.1}
          onChange={(v) => style("Changed the line height", (s) => void (s.lineHeight = v), "lh")} onCommit={end} />
        <Segmented label="Align" value={st.align} options={[{ value: "left", label: "Left" }, { value: "center", label: "Middle" }, { value: "right", label: "Right" }]}
          onChange={(v) => style("Changed the alignment", (s) => void (s.align = v))} />
        <Slider label="Wrap width" value={Math.round(st.width * 100)} min={20} max={100} step={1} defaultValue={84} unit="%"
          onChange={(v) => style("Changed where the text wraps", (s) => void (s.width = v / 100), "width")} onCommit={end} />
      </Section>
      <Section title="Shadow and box">
        <Toggle label="Shadow" checked={!!st.shadow} onChange={(v) => style(v ? "Added a shadow" : "Removed the shadow", (s) => void (s.shadow = v ? { color: LAYER.black, opacity: 0.6, x: 0, y: 6 } : null))} />
        {st.shadow && (
          <>
            <ColorPicker label="Shadow color" value={st.shadow.color} swatches={LAYER_SWATCHES} onChange={(c) => style("Changed the shadow color", (s) => void (s.shadow && (s.shadow.color = c.toUpperCase())), "shc")} />
            <Slider label="Shadow opacity" value={Math.round(st.shadow.opacity * 100)} min={0} max={100} step={5} defaultValue={60} unit="%"
              onChange={(v) => style("Changed the shadow", (s) => void (s.shadow && (s.shadow.opacity = v / 100)), "sho")} onCommit={end} />
            <Slider label="Shadow across" value={st.shadow.x} min={-40} max={40} step={1} defaultValue={0} unit="px"
              onChange={(v) => style("Moved the shadow", (s) => void (s.shadow && (s.shadow.x = v)), "shx")} onCommit={end} />
            <Slider label="Shadow down" value={st.shadow.y} min={-40} max={40} step={1} defaultValue={6} unit="px"
              onChange={(v) => style("Moved the shadow", (s) => void (s.shadow && (s.shadow.y = v)), "shy")} onCommit={end} />
          </>
        )}
        <Toggle label="Box behind the text" checked={!!st.box} onChange={(v) => style(v ? "Added a box" : "Removed the box", (s) => void (s.box = v ? { color: LAYER.ink, opacity: 0.8, padding: 22, radius: 14, tail: false } : null))} />
        {st.box && (
          <>
            <ColorPicker label="Box color" value={st.box.color} swatches={LAYER_SWATCHES} onChange={(c) => style("Changed the box color", (s) => void (s.box && (s.box.color = c.toUpperCase())), "bc")} />
            <Slider label="Box opacity" value={Math.round(st.box.opacity * 100)} min={0} max={100} step={5} defaultValue={80} unit="%"
              onChange={(v) => style("Changed the box", (s) => void (s.box && (s.box.opacity = v / 100)), "bo")} onCommit={end} />
            <Slider label="Padding" value={st.box.padding} min={0} max={120} step={1} defaultValue={22} unit="px"
              onChange={(v) => style("Changed the box padding", (s) => void (s.box && (s.box.padding = v)), "bp")} onCommit={end} />
            <Slider label="Rounded corners" value={st.box.radius} min={0} max={120} step={1} defaultValue={14} unit="px"
              onChange={(v) => style("Changed the box corners", (s) => void (s.box && (s.box.radius = v)), "br")} onCommit={end} />
            <Toggle label="Speech bubble point" checked={st.box.tail} onChange={(v) => style(v ? "Added a bubble point" : "Removed the bubble point", (s) => void (s.box && (s.box.tail = v)))} />
          </>
        )}
      </Section>
    </>
  );
}

// --- where, how it moves, when -------------------------------------------------------------------------------

function PositionSection({ item, set, end }: { item: OverlayItem; set: Setter; end: () => void }) {
  const t = item.transform;
  return (
    <Section title="Position">
      <Slider label="Across" value={r(t.x * 100, 1)} min={-20} max={120} step={0.5} defaultValue={50} unit="%"
        onChange={(v) => set("Moved a layer", (it) => void (it.transform.x = r(v / 100, 4)), "x")} onCommit={end} />
      <Slider label="Down" value={r(t.y * 100, 1)} min={-20} max={120} step={0.5} defaultValue={50} unit="%"
        onChange={(v) => set("Moved a layer", (it) => void (it.transform.y = r(v / 100, 4)), "y")} onCommit={end} />
      <Slider label="Scale" value={Math.round(t.scale * 100)} min={5} max={500} step={1} defaultValue={100} unit="%"
        onChange={(v) => set("Resized a layer", (it) => void (it.transform.scale = v / 100), "scale")} onCommit={end} />
      <Slider label="Turn" value={t.rotation} min={-180} max={180} step={1} defaultValue={0} unit="°"
        onChange={(v) => set("Turned a layer", (it) => void (it.transform.rotation = v), "rot")} onCommit={end} />
      <Slider label="Opacity" value={Math.round(t.opacity * 100)} min={0} max={100} step={1} defaultValue={100} unit="%"
        onChange={(v) => set("Changed the opacity", (it) => void (it.transform.opacity = v / 100), "op")} onCommit={end} />
    </Section>
  );
}

const SLOT_LABEL = { in: "Coming in", out: "Going out", loop: "While showing" } as const;

function AnimationSection({ item, set, end, animations }: { item: OverlayItem; set: Setter; end: () => void; animations: RegistryEntry[] }) {
  return (
    <Section title="Animation">
      {(["in", "out", "loop"] as const).map((slot) => {
        const list = animations.filter((a) => a.slot === slot && (a.id !== "typewriter" || item.type === "text"));
        const cur = item.animation[slot];
        const entry = cur ? animations.find((a) => a.id === cur.id) : undefined;
        const fallback = (id: string) => Number(animations.find((a) => a.id === id)?.settings?.[0]?.default ?? 0.4);
        return (
          <div key={slot} className="space-y-3">
            <div>
              <label htmlFor={`anim-${slot}-${item.id}`} className="mb-1.5 block text-sm font-semibold">{SLOT_LABEL[slot]}</label>
              <Select id={`anim-${slot}-${item.id}`} value={cur?.id ?? ""} onChange={(e) => {
                const id = e.target.value;
                set(id ? `${SLOT_LABEL[slot]}: ${animations.find((a) => a.id === id)?.name}` : `No animation ${SLOT_LABEL[slot].toLowerCase()}`, (it) => {
                  it.animation[slot] = id ? { id, duration: id === "typewriter" ? 1 : fallback(id) } : null;
                });
              }}>
                <option value="">None</option>
                {list.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </Select>
              {entry?.description && <p className="mt-1 text-xs text-muted">{entry.description}</p>}
            </div>
            {cur && (
              <Slider label={slot === "loop" ? "One cycle" : "Length"} value={cur.duration} min={0.1} max={slot === "loop" ? 4 : 3} step={0.05}
                defaultValue={cur.id === "typewriter" ? 1 : fallback(cur.id)} unit="s"
                onChange={(v) => set("Changed the animation speed", (it) => void (it.animation[slot] && (it.animation[slot]!.duration = v)), `anim-${slot}`)} onCommit={end} />
            )}
          </div>
        );
      })}
    </Section>
  );
}

function TimingSection({ item, set, end, duration }: { item: OverlayItem; set: Setter; end: () => void; duration: number }) {
  const maxLen = Math.max(MIN_LAYER, duration - item.start);
  return (
    <Section title="Timing">
      <Slider label="Starts at" value={r(item.start, 2)} min={0} max={r(Math.max(0, duration - MIN_LAYER), 2)} step={0.05} format={(v) => formatClock(v)}
        onChange={(v) => set("Moved a layer in time", (it) => {
          it.start = r(Math.min(v, duration - MIN_LAYER));
          it.duration = r(Math.min(it.duration, duration - it.start));
        }, "start")} onCommit={end} />
      <Slider label="Shows for" value={r(Math.min(item.duration, maxLen), 2)} min={MIN_LAYER} max={r(maxLen, 2)} step={0.05} unit="s"
        onChange={(v) => set("Changed how long a layer shows", (it) => void (it.duration = r(Math.min(v, duration - it.start))), "dur")} onCommit={end} />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => set("Showed a layer for the whole clip", (it) => {
          it.start = 0;
          it.duration = r(duration);
        })}>Whole clip</Button>
      </div>
      <p className="text-xs text-muted">Shown on the timeline as “{layerLabel(item)}”.</p>
    </Section>
  );
}
