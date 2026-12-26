// The live preview: one master clock for the timeline, a small pool of <video> elements playing the light
// preview copy, kept in step with the clock, and the WebGL2 compositor drawing what the export will make.
import type { CropPlan } from "../../api/client";
import { frameAt } from "../geometry";
import { itemDuration, itemEnd, mainTrack, type Doc, type VideoItem } from "../doc";
import { frameValues } from "../effects";
import { blurSigma, changesColour, GRAIN_FRAMES, grainAmp, grainNoise, grainSize, lut, LUT_SIZE, sharpenWeight, vignetteAngle } from "../grade";
import { activeAt, sourceTimeAt } from "../ops";
import { Compositor, type Rect, type Target } from "./gl";
import { SoundMixer } from "./sound";
import { dbToGain, fadeGain, type Segment } from "../audio";
import { VIDEO_BLACK } from "../../content/colors";

export type TimeListener = (time: number, playing: boolean) => void;

const POOL = 3;
const PRELOAD = 1.5; // seconds before a cut: get the next clip's video ready
const SEEK_DRIFT = 0.25; // seconds off while playing before a seek (smaller drifts are evened out by speed)

type Slot = { video: HTMLVideoElement; item: string | null; gain: GainNode | null; ready: boolean };

export { dbToGain };

export class PreviewEngine {
  time = 0;
  playing = false;
  /** The preview copy couldn't be played (missing or broken file). */
  failed = false;
  private listeners = new Set<TimeListener>();
  private frameListeners = new Set<(time: number) => void>();
  private slots: Slot[] = [];
  private gl: Compositor | null = null;
  private ctx2d: CanvasRenderingContext2D | null = null;
  private audio: AudioContext | null = null;
  private sound: SoundMixer | null = null;
  private speech: Segment[] = [];
  private raf = 0;
  private last = 0;
  private dirty = true;
  private destroyed = false;
  /** Held down "Before": the pictures without looks, adjustments or effects. */
  private original = false;

  constructor(
    public canvas: HTMLCanvasElement,
    private previewUrl: string,
    private getDoc: () => Doc,
    private getPlan: (it: VideoItem) => CropPlan,
  ) {
    try {
      this.gl = new Compositor(canvas);
    } catch (err) {
      // No WebGL2 (or it failed to start): a plainer preview, cuts and fades only. A canvas that already
      // tried WebGL can't give a 2D context, so a fresh one takes its place.
      if (import.meta.env.DEV) console.warn("The preview is using its plain mode:", err);
      const fresh = document.createElement("canvas");
      for (const a of canvas.getAttributeNames()) fresh.setAttribute(a, canvas.getAttribute(a) ?? "");
      canvas.replaceWith(fresh);
      this.canvas = fresh;
      this.ctx2d = fresh.getContext("2d");
    }
    for (let i = 0; i < POOL; i++) {
      const v = document.createElement("video");
      v.src = previewUrl;
      v.preload = "auto";
      v.muted = true;
      v.playsInline = true;
      v.crossOrigin = "anonymous";
      const slot: Slot = { video: v, item: null, gain: null, ready: false };
      const redraw = () => {
        slot.ready = true;
        this.dirty = true;
      };
      v.addEventListener("loadeddata", () => {
        redraw();
        this.emit(); // listeners learn the preview is ready
      });
      v.addEventListener("seeked", () => {
        redraw();
        this.emit(); // a seek into video not yet loaded made it not ready for a moment: say it is again
        // Seeking isn't frame-exact: draw again once the frame is really on screen.
        v.requestVideoFrameCallback?.(() => (this.dirty = true));
      });
      v.addEventListener("error", () => {
        this.failed = true;
        this.emit();
      });
      this.slots.push(slot);
    }
    this.raf = requestAnimationFrame(this.tick);
  }

  /** For tests: the picture on screen is the one for the current time (no seek under way, nothing to redraw). */
  settled(): boolean {
    const doc = this.getDoc();
    const active = activeAt(doc, this.time);
    if (!active || this.dirty) return !this.dirty;
    const frame = 1 / (doc.canvas.fps * 2);
    return [active.a, ...(active.b ? [active.b] : [])].every((it) => {
      const s = this.slots.find((x) => x.item === it.id);
      return !!s && !s.video.seeking && s.video.readyState >= 2 && Math.abs(s.video.currentTime - sourceTimeAt(it, this.time)) <= frame;
    });
  }

  /** The videos (for tests and for showing loading). */
  get ready(): boolean {
    return this.slots.some((s) => s.video.readyState >= 2);
  }

  subscribe(fn: TimeListener): () => void {
    this.listeners.add(fn);
    fn(this.time, this.playing);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private emit(): void {
    for (const fn of this.listeners) fn(this.time, this.playing);
  }

  /** Something the picture depends on changed (the document, a framing plan, the size). */
  invalidate(): void {
    this.dirty = true;
  }

  seek(t: number): void {
    this.time = Math.min(Math.max(0, t), this.getDoc().duration);
    this.dirty = true;
    this.sync(true);
    this.emit();
  }

  play(): void {
    const doc = this.getDoc();
    if (this.time >= doc.duration - 0.02) this.time = 0;
    this.startAudio();
    this.playing = true;
    this.last = performance.now();
    this.sync(true);
    this.emit();
  }

  pause(): void {
    this.playing = false;
    for (const s of this.slots) s.video.pause();
    this.sync(true);
    this.emit();
  }

  toggle(): void {
    if (this.playing) this.pause();
    else this.play();
  }

  resize(width: number, height: number): void {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(2, Math.round(width * dpr));
    const h = Math.max(2, Math.round(height * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
      this.dirty = true;
    }
  }

  destroy(): void {
    this.destroyed = true;
    cancelAnimationFrame(this.raf);
    for (const s of this.slots) {
      s.video.pause();
      this.gl?.forget(s.video);
      s.video.removeAttribute("src");
      s.video.load(); // lets the browser drop the decoder and its memory
    }
    this.gl?.dispose();
    this.sound?.destroy();
    void this.audio?.close();
    this.listeners.clear();
    this.frameListeners.clear();
  }

  /** Called after every new picture, with its time: layers drawn over the video follow the same frames. */
  onFrame(fn: (time: number) => void): () => void {
    this.frameListeners.add(fn);
    this.dirty = true;
    return () => this.frameListeners.delete(fn);
  }

  // --- the clock and the videos ----------------------------------------------------------------------

  private tick = (now: number) => {
    if (this.destroyed) return;
    const doc = this.getDoc();
    if (this.playing) {
      this.time += Math.max(0, Math.min(0.25, (now - this.last) / 1000));
      if (this.time >= doc.duration) {
        this.time = doc.duration;
        this.playing = false;
        for (const s of this.slots) s.video.pause();
      }
      this.dirty = true;
      this.sync(false);
      this.emit();
    }
    this.last = now;
    if (this.dirty) {
      this.dirty = false;
      this.draw();
      for (const fn of this.frameListeners) fn(this.time);
    }
    this.raf = requestAnimationFrame(this.tick);
  };

  private slotFor(item: VideoItem, wanted: Set<string>): Slot {
    let s = this.slots.find((x) => x.item === item.id);
    if (!s) {
      s = this.slots.find((x) => !x.item || !wanted.has(x.item)) ?? this.slots[0];
      s.item = item.id;
    }
    return s;
  }

  /** Put each clip on screen (and the next one, just before its cut) on a video, at the right moment. */
  private sync(hard: boolean): void {
    const doc = this.getDoc();
    const active = activeAt(doc, this.time);
    if (!active) return;
    const showing = [active.a, ...(active.b ? [active.b] : [])];
    const items = mainTrack(doc).items;
    const idx = items.findIndex((x) => x.id === showing[showing.length - 1].id);
    const next = items[idx + 1];
    const upcoming = next && next.start - this.time < PRELOAD ? next : undefined;
    const wanted = new Set([...showing, ...(upcoming ? [upcoming] : [])].map((x) => x.id));
    for (const s of this.slots) if (s.item && !wanted.has(s.item)) s.item = null;

    showing.forEach((it) => {
      const s = this.slotFor(it, wanted);
      const v = s.video;
      const want = sourceTimeAt(it, this.time);
      v.playbackRate = it.speed;
      v.preservesPitch = it.keepPitch;
      if (this.playing) {
        const drift = v.currentTime - want;
        if (v.paused || hard || Math.abs(drift) > SEEK_DRIFT) {
          if (Math.abs(drift) > 0.05) v.currentTime = want;
          void v.play().catch(() => undefined);
        } else {
          v.playbackRate = it.speed * (1 - Math.max(-0.1, Math.min(0.1, drift * 2))); // ease back into step
        }
      } else {
        if (!v.paused) v.pause();
        // A new time replaces a seek still under way (currentTime reads the newest asked-for time at once).
        const frame = 1 / (doc.canvas.fps * 2);
        if (Math.abs(v.currentTime - want) > frame) v.currentTime = want;
      }
    });
    if (upcoming) {
      const s = this.slotFor(upcoming, wanted);
      if (s.video.paused && Math.abs(s.video.currentTime - upcoming.sourceIn) > 0.05) s.video.currentTime = upcoming.sourceIn;
    }
    this.mixAudio(active.a, active.b, active.mix);
    this.sound?.update(doc, this.time, this.playing, hard);
  }

  /** When people talk on the timeline (from the server, worked out as the export does): music marked to get
   * quieter under speech follows it. */
  setSpeech(segments: Segment[]): void {
    this.speech = segments;
    if (this.sound) this.sound.speech = segments;
  }

  /** The sound's level now (RMS and peak, 0 to 1), for the meter; null before anything has played. */
  level(): { rms: number; peak: number } | null {
    return this.sound && this.playing ? this.sound.level() : null;
  }

  private startAudio(): void {
    if (this.audio) {
      void this.audio.resume();
      return;
    }
    try {
      this.audio = new AudioContext();
      this.sound = new SoundMixer(this.audio, this.previewUrl);
      this.sound.speech = this.speech;
      for (const s of this.slots) {
        const src = this.audio.createMediaElementSource(s.video);
        s.gain = this.audio.createGain();
        s.gain.gain.value = 0;
        src.connect(s.gain).connect(this.sound.voice);
        s.video.muted = false;
      }
    } catch {
      this.audio = null; // no Web Audio: the preview stays silent rather than failing
    }
  }

  private mixAudio(a: VideoItem, b: VideoItem | undefined, mix: number): void {
    if (!this.audio) return;
    const doc = this.getDoc();
    const muted = mainTrack(doc).muted;
    const now = this.audio.currentTime;
    for (const s of this.slots) {
      let g = 0;
      const it = s.item === a.id ? a : b && s.item === b.id ? b : null;
      if (it && this.playing && !muted && !it.muted) {
        const d = itemDuration(it);
        g = dbToGain(it.volumeDb) * (b ? (it === a ? 1 - mix : mix) : 1) * fadeGain(this.time - it.start, d, it.fadeIn, it.fadeOut);
      }
      s.gain?.gain.setTargetAtTime(g, now, 0.01);
    }
  }

  // --- drawing -----------------------------------------------------------------------------------------

  private draw(): void {
    const doc = this.getDoc();
    const active = activeAt(doc, this.time);
    if (this.gl) {
      const gl = this.gl;
      if (!active) return gl.clear(null);
      const a = this.frame(active.a, "a");
      if (!a) return gl.clear(null, [0, 0, 0]);
      if (active.b && active.transition) {
        const b = this.frame(active.b, "b");
        if (b) {
          const kind = active.transition.id;
          gl.mix(a, b, null, XFADE_OF[kind] ?? "fade", 1 - active.mix, [doc.canvas.width, doc.canvas.height]);
          return;
        }
      }
      gl.draw(a.tex, null, [0, 0, 1, 1]);
    } else if (this.ctx2d && active) {
      this.draw2d(this.ctx2d, active.a, 1);
      if (active.b) this.draw2d(this.ctx2d, active.b, active.mix);
    }
  }

  /** The middle of the picture at this moment, without looks, adjustments or effects, at w x h (cropped, not
   * squashed, to that shape; for the look thumbnails). */
  grab(w: number, h: number): ImageData | null {
    if (!this.gl) return null;
    const was = this.original;
    this.original = true;
    this.draw();
    const c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    const ctx = c.getContext("2d", { willReadFrequently: true });
    const cw = this.canvas.width;
    const ch = this.canvas.height;
    const sw = Math.min(cw, (ch * w) / h);
    const sh = Math.min(ch, (cw * h) / w);
    ctx?.drawImage(this.canvas, (cw - sw) / 2, (ch - sh) / 2, sw, sh, 0, 0, w, h);
    this.original = was;
    this.draw();
    return ctx ? ctx.getImageData(0, 0, w, h) : null;
  }

  /** Show the pictures without looks, adjustments and effects (while "Before" is held). */
  setOriginal(on: boolean): void {
    if (this.original === on) return;
    this.original = on;
    this.dirty = true;
  }

  /** The look, adjustments and effects of a framed clip, in the export's order (backend/timeline/compiler.py):
   * table and sharpening, blur, vignette, grain, then the effects from the top of the list. */
  private style(it: VideoItem, framed: Target, name: string): Target {
    const gl = this.gl!;
    const doc = this.getDoc();
    const EW = doc.canvas.width;
    const EH = doc.canvas.height;
    const W = framed.w;
    const H = framed.h;
    const adjust = (it.adjust ?? {}) as Record<string, number>;
    const look = it.look?.id ?? null;
    const strength = it.look?.strength ?? 0;
    const effects = (it.effects ?? []).filter((e) => e.enabled !== false);
    if (this.original) return framed;
    let cur = framed;
    let flip = 0;
    const next = () => gl.target(`st${flip++ % 2}-${name}`, W, H);
    const colourOn = changesColour(look, strength, adjust);
    const n = sharpenWeight(adjust.sharpness ?? 0);
    if (colourOn || n) {
      const t = next();
      gl.grade(cur, t, colourOn ? lut(look, strength, adjust) : null, LUT_SIZE, n, [1 / EW, 1 / EH]);
      cur = t;
    }
    const sigma = blurSigma(adjust.blur ?? 0, EW);
    if (sigma > 0) gl.blurInPlace(cur, gl.target(`stb-${name}`, W, H), (sigma * W) / EW);
    const angle = vignetteAngle(adjust.vignette ?? 0);
    if (angle > 0) {
      const t = next();
      gl.fx(cur, t, "vignette", angle, [EW, EH]);
      cur = t;
    }
    // Effects and grain change every frame: they are worked out for the frame the export shows at this moment.
    const fps = doc.canvas.fps;
    const frameNo = Math.max(0, Math.floor((this.time - it.start) * fps + 1e-6));
    const local = frameNo / fps;
    const grain = grainAmp(adjust.grain ?? 0);
    if (grain > 0) {
      const [gw, gh] = grainSize(EW, EH);
      const k = frameNo % GRAIN_FRAMES;
      const tex = gl.noise(`${gw}x${gh}@${k}`, gw, gh, () => grainNoise(gw, gh, k));
      const t = next();
      gl.fx(cur, t, "grain", grain, [EW, EH], { tex, w: gw, h: gh });
      cur = t;
    }
    const piece = itemDuration(it);
    for (const e of effects) {
      const v = frameValues(e, piece, EW, EH, local);
      if (!v) continue;
      if (v.rect) {
        const [x, y, sw, sh] = v.rect;
        const t = next();
        gl.clear(t);
        gl.draw(cur.tex, t, [x / EW, y / EH, sw / EW, sh / EH]);
        cur = t;
      } else if (v.sigma !== undefined) {
        if (v.sigma > 0) gl.blurInPlace(cur, gl.target(`stb-${name}`, W, H), (v.sigma * W) / EW);
      } else if (v.mirror) {
        const half = Math.floor(EW / 2);
        const t = next();
        gl.draw(cur.tex, t, [0, 0, 1, 1]);
        gl.draw(cur.tex, t, [(EW - half) / EW, 0, half / EW, 1], [half / EW, 0, -half / EW, 1]);
        cur = t;
      } else {
        const t = next();
        if (v.shift !== undefined) gl.fx(cur, t, "rgbsplit", v.shift, [EW, EH]);
        else if (v.flash !== undefined) gl.fx(cur, t, "flash", v.flash, [EW, EH]);
        else if (v.mono) gl.fx(cur, t, "mono", 0, [EW, EH]);
        else gl.fx(cur, t, "vignette", v.vignette ?? 0, [EW, EH]);
        cur = t;
      }
    }
    return cur;
  }

  /** One clip framed for the canvas, into its own texture, with its look and effects. */
  private frame(it: VideoItem, name: string): Target | null {
    const gl = this.gl!;
    const slot = this.slots.find((s) => s.item === it.id);
    if (!slot) return null;
    const tex = gl.upload(slot.video);
    if (!tex) return null;
    const doc = this.getDoc();
    const W = this.canvas.width;
    const H = this.canvas.height;
    const out = gl.target(`frame-${name}`, W, H);
    gl.clear(out);
    const plan = this.getPlan(it);
    const sw = plan.src_w;
    const sh = plan.src_h;
    const f = frameAt(plan, sourceTimeAt(it, this.time), doc.canvas.width, doc.canvas.height);
    const uv = (x: number, y: number, w: number, h: number): Rect => [x / sw, y / sh, w / sw, h / sh];
    if (f.layout === "track") {
      gl.draw(tex, out, [0, 0, 1, 1], uv(f.x0, f.y0, f.cw, f.ch));
    } else if (f.layout === "split") {
      gl.draw(tex, out, [0, 0, 1, 0.5], uv(...f.top));
      gl.draw(tex, out, [0, 0.5, 1, 0.5], uv(...f.bottom));
    } else {
      // The whole picture over a blurred copy: blurred at a quarter of the size with sigma 10, a little darker.
      const bg = doc.canvas.background;
      if (bg.type === "color") {
        gl.clear(out, hexToRgb(bg.color));
      } else {
        const small = gl.target(`bg-${name}`, W / 4, H / 4);
        const scratch = gl.target(`bg2-${name}`, W / 4, H / 4);
        const canvasAspect = doc.canvas.width / doc.canvas.height;
        const srcAspect = sw / sh;
        const cover: Rect = srcAspect > canvasAspect ? [(1 - canvasAspect / srcAspect) / 2, 0, canvasAspect / srcAspect, 1] : [0, (1 - srcAspect / canvasAspect) / 2, 1, srcAspect / canvasAspect];
        gl.draw(tex, small, [0, 0, 1, 1], cover);
        gl.blurInPlace(small, scratch, (10 * W) / doc.canvas.width);
        gl.draw(small.tex, out, [0, 0, 1, 1], [0, 0, 1, 1], -0.06);
      }
      const canvasAspect = doc.canvas.width / doc.canvas.height;
      const srcAspect = sw / sh;
      const fit: Rect = srcAspect > canvasAspect ? [0, (1 - canvasAspect / srcAspect) / 2, 1, canvasAspect / srcAspect] : [(1 - srcAspect / canvasAspect) / 2, 0, srcAspect / canvasAspect, 1];
      gl.draw(tex, out, fit);
    }
    return this.style(it, out, name);
  }

  private draw2d(ctx: CanvasRenderingContext2D, it: VideoItem, alpha: number): void {
    const slot = this.slots.find((s) => s.item === it.id);
    const v = slot?.video;
    if (!v || v.readyState < 2) return;
    const doc = this.getDoc();
    const plan = this.getPlan(it);
    const f = frameAt(plan, sourceTimeAt(it, this.time), doc.canvas.width, doc.canvas.height);
    const sx = v.videoWidth / plan.src_w;
    const sy = v.videoHeight / plan.src_h;
    const W = this.canvas.width;
    const H = this.canvas.height;
    ctx.globalAlpha = alpha;
    if (f.layout === "track") ctx.drawImage(v, f.x0 * sx, f.y0 * sy, f.cw * sx, f.ch * sy, 0, 0, W, H);
    else if (f.layout === "split") {
      ctx.drawImage(v, f.top[0] * sx, f.top[1] * sy, f.top[2] * sx, f.top[3] * sy, 0, 0, W, H / 2);
      ctx.drawImage(v, f.bottom[0] * sx, f.bottom[1] * sy, f.bottom[2] * sx, f.bottom[3] * sy, 0, H / 2, W, H / 2);
    } else {
      ctx.fillStyle = VIDEO_BLACK;
      ctx.fillRect(0, 0, W, H);
      const k = Math.min(W / v.videoWidth, H / v.videoHeight);
      ctx.drawImage(v, (W - v.videoWidth * k) / 2, (H - v.videoHeight * k) / 2, v.videoWidth * k, v.videoHeight * k);
    }
    ctx.globalAlpha = 1;
  }
}

/** Registry transition ids and the xfade name the export uses (backend/timeline/registry.py). */
export const XFADE_OF: Record<string, string> = {
  crossfade: "fade",
  "dip-black": "fadeblack",
  "dip-white": "fadewhite",
  "slide-left": "slideleft",
  "slide-right": "slideright",
  "slide-up": "slideup",
  "slide-down": "slidedown",
  "smooth-left": "smoothleft",
  "wipe-left": "wipeleft",
  "zoom-in": "zoomin",
  blur: "hblur",
  pixelate: "pixelize",
  "circle-open": "circleopen",
  squeeze: "squeezeh",
};

export function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}

export function lastEnd(doc: Doc): number {
  const items = mainTrack(doc).items;
  return items.length ? itemEnd(items[items.length - 1]) : 0;
}
