// What fills the frame around a whole picture (Whole picture layout): the video blurred, a colour, a gradient
// from one colour to another, or a picture of my own from the project's imported files.
import { useRef } from "react";
import { ImagePlus } from "lucide-react";
import { CAPTION_TEXT_COLORS, GRADIENT_TOP, VIDEO_BLACK } from "../content/colors";
import { Button, ColorPicker, Segmented } from "../ui";
import type { Doc } from "./doc";
import { importFile, useLibrary } from "./library";
import { libraryAsset } from "./motion-ops";
import type { EditorStore } from "./store";

const SWATCHES = [{ value: VIDEO_BLACK, label: "Black" }, { value: GRADIENT_TOP, label: "Slate" }, ...CAPTION_TEXT_COLORS.filter((c) => c.value.toUpperCase() !== VIDEO_BLACK)];
const KINDS = [
  { value: "blur", label: "Blurred video" },
  { value: "color", label: "Color" },
  { value: "gradient", label: "Gradient" },
  { value: "image", label: "Picture" },
] as const;
type Kind = (typeof KINDS)[number]["value"];

export default function BackgroundFields({ store, doc, projectId }: { store: EditorStore; doc: Doc; projectId: number }) {
  const edit = store.getState().edit;
  const bg = doc.canvas.background;
  const lib = useLibrary(projectId);
  const file = useRef<HTMLInputElement>(null);
  const chosen = bg.type === "image" && bg.assetId ? doc.assets[bg.assetId]?.libraryId ?? null : null;
  const usePicture = (id: number, name: string) =>
    edit("Background: a picture", (d) => {
      d.canvas.background.type = "image";
      d.canvas.background.assetId = libraryAsset(d, "image", id, name);
    });

  return (
    <>
      <Segmented<Kind>
        label="Fill with"
        wrap
        size="sm"
        value={bg.type}
        options={KINDS.map((k) => ({ value: k.value, label: k.label }))}
        onChange={(v) => {
          if (v === "image") {
            const first = lib.images[0];
            if (bg.assetId && doc.assets[bg.assetId]?.kind === "image") edit("Background: a picture", (d) => void (d.canvas.background.type = "image"));
            else if (first) usePicture(first.id, first.name);
            else file.current?.click();
            return;
          }
          edit(`Background: ${KINDS.find((k) => k.value === v)!.label.toLowerCase()}`, (d) => {
            const b = d.canvas.background;
            b.type = v;
            // A gradient from a colour to itself is just a colour: start from slate into black.
            if (v === "gradient" && b.color.toUpperCase() === b.color2.toUpperCase()) [b.color, b.color2] = [GRADIENT_TOP, VIDEO_BLACK];
          });
        }}
      />
      {(bg.type === "color" || bg.type === "gradient") && (
        <ColorPicker label={bg.type === "gradient" ? "Top color" : "Background color"} value={bg.color} swatches={SWATCHES}
          onChange={(c) => edit("Changed the background color", (d) => void (d.canvas.background.color = c.toUpperCase()), "bg-color")} />
      )}
      {bg.type === "gradient" && (
        <ColorPicker label="Bottom color" value={bg.color2} swatches={SWATCHES}
          onChange={(c) => edit("Changed the background color", (d) => void (d.canvas.background.color2 = c.toUpperCase()), "bg-color2")} />
      )}
      {bg.type === "image" && (
        <div className="space-y-2">
          {lib.images.length > 0 && (
            <div role="radiogroup" aria-label="Background picture" className="grid grid-cols-4 gap-2">
              {lib.images.map((a) => (
                <button key={a.id} type="button" role="radio" aria-checked={chosen === a.id} aria-label={a.name} title={a.name} onClick={() => usePicture(a.id, a.name)}
                  className={`aspect-square overflow-hidden rounded-md border-2 bg-bay ${chosen === a.id ? "border-amber" : "border-line hover:border-control-edge"}`}>
                  <img src={a.url} alt="" className="h-full w-full object-cover" />
                </button>
              ))}
            </div>
          )}
          <Button size="sm" icon={ImagePlus} onClick={() => file.current?.click()}>Choose a picture…</Button>
          <p className="text-sm text-muted">Fills the frame and is cut to fit. Use pictures you own or may use.</p>
        </div>
      )}
      <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" aria-hidden tabIndex={-1}
        onChange={async (e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f) return;
          const a = await importFile(projectId, "image", f);
          if (a) usePicture(a.id, a.name);
        }} />
    </>
  );
}
