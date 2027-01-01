// The logo watermark, in Settings (third brief, 5.4): the brand kit's logo on exported clips, where it sits, how big,
// how see-through, how far from the edges, with a live preview drawn by the same maths as the export
// (watermark.ts). A switch per platform: off for TikTok by default, whose rules don't allow it. ClipMaker never puts
// its own name or logo on a video.
import { useEffect, useRef, useState } from "react";
import { api, toFriendly, type FriendlyError, type WatermarkOut, type WatermarkSettings as Saved } from "../api/client";
import { useBrandKit } from "../hooks/useBrandKit";
import { ErrorPanel, Slider, Spinner, Toggle, toast } from "../ui";
import { place, POSITION_LABELS, POSITIONS, type Position } from "../watermark";
import { SAMPLE_FRAME } from "../content/colors";

type Platform = "youtube" | "instagram" | "facebook" | "tiktok";
type W = { enabled: boolean; position: Position; size: number; opacity: number; margin: number; downloads: boolean; platforms: Record<Platform, boolean> };

const DEFAULTS: W = { enabled: false, position: "top-right", size: 0.16, opacity: 0.85, margin: 0.05, downloads: true,
  platforms: { youtube: true, instagram: true, facebook: true, tiktok: false } };
const PLATFORM_NAMES: [Platform, string][] = [["youtube", "YouTube Shorts"], ["instagram", "Instagram Reels"], ["facebook", "Facebook Reels"], ["tiktok", "TikTok"]];

const full = (s: Saved): W => ({ ...DEFAULTS, ...s, platforms: { ...DEFAULTS.platforms, ...(s.platforms ?? {}) } } as W);
const pct = (v: number) => `${Math.round(v * 100)}%`;

/** A 9:16 clip with the logo where the export puts it, and the safe margin drawn in. */
function Preview({ w, logo }: { w: W; logo: { url: string; width: number; height: number } }) {
  const W_ = 180;
  const H_ = 320;
  const p = place(w.position, w.size, w.margin, logo.width, logo.height, W_, H_);
  const m = w.margin * W_;
  return (
    <figure className="shrink-0">
      <div
        className="relative overflow-hidden rounded-lg border border-line"
        style={{ width: W_, height: H_, backgroundImage: SAMPLE_FRAME }}
        role="img"
        aria-label={`Preview: your logo at the ${POSITION_LABELS[w.position].toLowerCase()} of a tall clip, ${pct(w.size)} of its width, ${pct(w.opacity)} opaque`}
      >
        {m > 0 && <div aria-hidden className="absolute rounded-sm border border-dashed border-white/40" style={{ left: m, top: m, right: m, bottom: m }} />}
        <img
          src={logo.url}
          alt=""
          className="absolute max-w-none"
          style={{ width: p.width, left: p.x * W_, top: p.y * H_, transform: "translate(-50%, -50%)", opacity: w.opacity }}
        />
      </div>
      <figcaption className="mt-2 max-w-[180px] text-xs text-muted">The dashed line is the safe margin. The logo stays inside it.</figcaption>
    </figure>
  );
}

export function WatermarkSettings() {
  const kit = useBrandKit();
  const [w, setW] = useState<W | null>(null);
  const [out, setOut] = useState<WatermarkOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    api.watermark().then((r) => {
      setOut(r);
      setW(full(r.settings));
    }, (e) => setError(toFriendly(e)));
    return () => window.clearTimeout(timer.current);
  }, []);

  if (error && !w) return <ErrorPanel compact error={error} onAction={() => setError(null)} />;
  if (!w || !out || !kit) return <Spinner small label="Loading the watermark settings" />;

  const save = (next: W, said?: string, wait = 0) => {
    setW(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      api.saveWatermark(next).then(() => said && toast(said), (e) => setError(toFriendly(e)));
    }, wait);
  };
  const logo = kit.logo;

  return (
    <div className="space-y-5">
      <Toggle
        label="Put my logo on exported clips"
        checked={w.enabled && !!logo}
        disabled={!logo}
        hint={logo ? "It goes on when the clip is made into a file. Your edit stays as it is." : "Add a logo to your brand kit above first."}
        onChange={(v) => save({ ...w, enabled: v }, v ? "Saved. Your logo goes on exported clips." : "Saved. No logo on exported clips.")}
      />
      {logo && w.enabled && (
        <>
          <div className="flex flex-col gap-6 sm:flex-row">
            <Preview w={w} logo={logo} />
            <div className="min-w-0 flex-1 space-y-5">
              <fieldset>
                <legend className="mb-2 text-sm font-semibold">Where it goes</legend>
                <div className="grid w-max grid-cols-3 gap-1.5">
                  {POSITIONS.map((pos) => (
                    <label key={pos} title={POSITION_LABELS[pos]} className="relative flex h-10 w-14 cursor-pointer items-center justify-center rounded-md border border-line bg-panel-2 has-[:checked]:border-amber has-[:checked]:bg-amber/20 has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-amber">
                      <input type="radio" name="watermark-position" value={pos} checked={w.position === pos} className="absolute inset-0 cursor-pointer opacity-0" onChange={() => save({ ...w, position: pos }, undefined, 300)} />
                      <span className="sr-only">{POSITION_LABELS[pos]}</span>
                      <span aria-hidden className={`block h-2 w-3 rounded-sm ${w.position === pos ? "bg-amber" : "bg-muted/60"}`} />
                    </label>
                  ))}
                </div>
              </fieldset>
              <Slider label="Size" value={Math.round(w.size * 100)} min={5} max={40} unit="%" format={(v) => `${v} percent`} onChange={(v) => save({ ...w, size: v / 100 }, undefined, 400)} />
              <Slider label="Opacity" value={Math.round(w.opacity * 100)} min={10} max={100} step={5} unit="%" format={(v) => `${v} percent`} onChange={(v) => save({ ...w, opacity: v / 100 }, undefined, 400)} />
              <Slider label="Safe margin" value={Math.round(w.margin * 100)} min={0} max={20} unit="%" format={(v) => `${v} percent`} onChange={(v) => save({ ...w, margin: v / 100 }, undefined, 400)} />
              <p className="text-sm text-muted">Size and margin are shares of the clip's width. A margin of 5% or more keeps the logo clear of the app's own buttons.</p>
            </div>
          </div>
          <fieldset className="space-y-3">
            <legend className="mb-1 text-sm font-semibold">Use it for</legend>
            <Toggle label="Clips you export or download" checked={w.downloads} onChange={(v) => save({ ...w, downloads: v })} />
            {PLATFORM_NAMES.map(([id, name]) => (
              <Toggle
                key={id}
                label={name}
                checked={w.platforms[id]}
                hint={id === "tiktok" ? <>{out.tiktok_rule} <a className="underline underline-offset-2" href={out.tiktok_source} target="_blank" rel="noreferrer noopener">TikTok's guidelines</a></> : undefined}
                onChange={(v) => save({ ...w, platforms: { ...w.platforms, [id]: v } })}
              />
            ))}
            <p className="text-sm text-muted">The platform switches apply to clips ClipMaker gets ready for that platform. ClipMaker never adds its own name or logo.</p>
          </fieldset>
        </>
      )}
      {error && <ErrorPanel compact error={error} onAction={() => setError(null)} />}
    </div>
  );
}
