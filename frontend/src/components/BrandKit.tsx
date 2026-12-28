// The brand kit, in Settings: my colors, fonts and logo. Every color and font picker in the editor offers them
// first; templates' intro and outro cards and cover titles use them; Apply to all can put them on every clip.
import { useEffect, useRef, useState } from "react";
import { Plus, Trash2, Upload, X } from "lucide-react";
import { api, toFriendly, type BrandKitOut, type FriendlyError, type RegistryEntry } from "../api/client";
import { reloadBrandKit, setBrandKit, useBrandKit } from "../hooks/useBrandKit";
import { CAPTION_HIGHLIGHT_DEFAULT, VIDEO_WHITE } from "../content/colors";
import { Button, ErrorPanel, IconButton, Input, Select, Spinner, toast } from "../ui";

const MAX_COLORS = 8;
const MAX_FONTS = 4;
const HEX = /^#[0-9a-f]{6}$/i;

/** Load a font file for showing its name in it. */
function useFace(key: string, url: string | null): string | null {
  const [face, setFace] = useState<string | null>(null);
  useEffect(() => {
    if (!url) return;
    const name = `cmbrand-${key.replace(/\W/g, "-")}`;
    let live = true;
    new FontFace(name, `url(${url})`).load().then((f) => {
      document.fonts.add(f);
      if (live) setFace(name);
    }).catch(() => undefined);
    return () => {
      live = false;
    };
  }, [key, url]);
  return face;
}

function FontRow({ family, fontKey, url, onRemove }: { family: string; fontKey: string; url: string | null; onRemove: () => void }) {
  const face = useFace(fontKey, url);
  return (
    <li className="flex items-center gap-3 rounded-md border border-line px-3 py-2">
      <span className="min-w-0 flex-1 truncate text-lg" style={face ? { fontFamily: face } : undefined}>{family}</span>
      <IconButton size="sm" label={`Remove ${family}`} icon={Trash2} onClick={onRemove} />
    </li>
  );
}

export function BrandKitSettings() {
  const kit = useBrandKit();
  const [fonts, setFonts] = useState<RegistryEntry[]>([]);
  const [newColor, setNewColor] = useState(CAPTION_HIGHLIGHT_DEFAULT);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const fontFile = useRef<HTMLInputElement>(null);
  const logoFile = useRef<HTMLInputElement>(null);
  useEffect(() => {
    api.registry().then((r) => setFonts(r.filter((e) => e.kind === "font" && !e.hidden))).catch(() => undefined);
    void reloadBrandKit();
  }, []);

  if (!kit) return <Spinner small label="Loading your brand kit" />;

  const run = async (what: string, f: () => Promise<BrandKitOut>, done?: string) => {
    setBusy(what);
    setError(null);
    try {
      setBrandKit(await f());
      if (done) toast(done);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(null);
    }
  };
  const keys = kit.fonts.map((f) => f.key);
  const saveColors = (colors: string[]) => run("colors", () => api.saveBrandKit(colors, keys));
  const saveFonts = (next: string[]) => run("fonts", () => api.saveBrandKit(kit.colors, next));
  const fontUrl = (key: string, url: string | null | undefined) => {
    if (url) return url;
    const f = fonts.find((x) => x.id === key);
    return f?.meta?.file ? `/fonts/${String(f.meta.file)}` : null;
  };

  return (
    <>
      <div>
        <p id="brand-colors" className="mb-2 text-sm font-semibold">My colors</p>
        <ul aria-labelledby="brand-colors" className="flex flex-wrap items-center gap-2">
          {kit.colors.map((c) => (
            <li key={c} className="flex items-center gap-1.5 rounded-full border border-line py-1 pl-1 pr-1.5">
              <span aria-hidden className="h-6 w-6 rounded-full border border-control-edge" style={{ background: c }} />
              <span className="text-sm tabular-nums">{c}</span>
              <button type="button" aria-label={`Remove ${c}`} className="inline-flex h-6 w-6 items-center justify-center rounded-full text-muted hover:bg-raised hover:text-paper"
                onClick={() => void saveColors(kit.colors.filter((x) => x !== c))}>
                <X aria-hidden size={14} />
              </button>
            </li>
          ))}
        </ul>
        {kit.colors.length < MAX_COLORS && (
          <form className="mt-3 flex flex-wrap items-center gap-2" onSubmit={(e) => {
            e.preventDefault();
            const c = newColor.toUpperCase();
            if (HEX.test(c) && !kit.colors.includes(c)) void saveColors([...kit.colors, c]);
          }}>
            <input type="color" aria-label="New color" value={HEX.test(newColor) ? newColor : VIDEO_WHITE} onChange={(e) => setNewColor(e.target.value.toUpperCase())}
              className="h-10 w-12 cursor-pointer rounded-md border border-line bg-transparent p-1" />
            <div className="w-32">
              <Input aria-label="New color, as a hex code" value={newColor} maxLength={7} spellCheck={false} onChange={(e) => setNewColor(e.target.value)} />
            </div>
            <Button type="submit" icon={Plus} busy={busy === "colors"} disabled={!HEX.test(newColor) || kit.colors.includes(newColor.toUpperCase())}>Add color</Button>
          </form>
        )}
        <p className="mt-2 text-sm text-muted">The first color is used for titles and the highlighted caption word, the second for card backgrounds.</p>
      </div>

      <div>
        <p id="brand-fonts" className="mb-2 text-sm font-semibold">My fonts</p>
        {kit.fonts.length > 0 && (
          <ul aria-labelledby="brand-fonts" className="mb-3 flex flex-col gap-2">
            {kit.fonts.map((f) => (
              <FontRow key={f.key} family={f.family} fontKey={f.key} url={fontUrl(f.key, f.url)} onRemove={() => void saveFonts(keys.filter((k) => k !== f.key))} />
            ))}
          </ul>
        )}
        {kit.fonts.length < MAX_FONTS && (
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-56">
            <Select aria-label="A font that comes with ClipMaker" value={pick} onChange={(e) => setPick(e.target.value)}>
              <option value="">Choose a font…</option>
              {fonts.filter((f) => !keys.includes(f.id)).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
            </div>
            <Button icon={Plus} disabled={!pick} busy={busy === "fonts"} onClick={() => {
              void saveFonts([...keys, pick]);
              setPick("");
            }}>Add font</Button>
            <Button icon={Upload} busy={busy === "font-file"} onClick={() => fontFile.current?.click()}>Import a font file</Button>
            <input ref={fontFile} type="file" accept=".ttf,.otf,font/ttf,font/otf" className="sr-only" tabIndex={-1} aria-hidden onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) void run("font-file", () => api.brandFile("font", f), `Added ${f.name}.`);
            }} />
          </div>
        )}
        <p className="mt-2 text-sm text-muted">The first font is used for titles and intro and outro cards. Font files (.ttf or .otf) stay on this computer.</p>
      </div>

      <div>
        <p className="mb-2 text-sm font-semibold">My logo</p>
        <div className="flex flex-wrap items-center gap-4">
          {kit.logo ? (
            <div className="flex h-20 w-32 items-center justify-center rounded-md border border-line bg-[repeating-conic-gradient(var(--raised)_0_25%,transparent_0_50%)] bg-[length:16px_16px] p-2">
              <img src={kit.logo.url} alt={`Your logo, ${kit.logo.name}`} className="max-h-full max-w-full object-contain" />
            </div>
          ) : (
            <p className="text-sm text-muted">No logo yet. A PNG with a see-through background works best.</p>
          )}
          <Button icon={Upload} busy={busy === "logo"} onClick={() => logoFile.current?.click()}>{kit.logo ? "Replace" : "Add a logo"}</Button>
          {kit.logo && <Button variant="quiet" busy={busy === "logo-off"} onClick={() => void run("logo-off", () => api.removeBrandLogo())}>Remove</Button>}
          <input ref={logoFile} type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" tabIndex={-1} aria-hidden onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void run("logo", () => api.brandFile("logo", f), "Logo saved.");
          }} />
        </div>
      </div>
      {error && <ErrorPanel compact error={error} onAction={() => setError(null)} />}
    </>
  );
}
