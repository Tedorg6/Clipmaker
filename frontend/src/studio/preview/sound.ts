// The preview's sound, beside the pictures: the pieces' own sound (from the engine's <video> elements) goes
// through a voice bus, cleaned up live when Clean up voice is on (a high-pass filter and a compressor, the same
// settings as the export; its noise reduction is heard with "Hear a sample"). Music and sound effects are
// decoded once and scheduled on the audio clock, looping exactly; sound detached from a piece plays from the
// preview copy, at its speed, keeping its pitch. Every item's level (volume, fades, getting quieter under speech)
// is worked out each frame from the same envelope as the export (../audio.ts). The meter reads the master bus.
import { cleanPreview, dbToGain, duckGain, fadeGain, type Segment } from "../audio";
import { audioTracks, soundDuration, type AudioItem, type Doc } from "../doc";

type Player = {
  key: string; // what it was scheduled from: rescheduled when this changes
  gain: GainNode;
  source?: AudioBufferSourceNode;
  media?: HTMLAudioElement;
};

/** Where a document's sound asset can be fetched (null: not a sound this preview can play). */
export function soundUrl(doc: Doc, assetId: string, previewUrl: string): string | null {
  const a = doc.assets[assetId];
  if (!a) return null;
  if (a.source === "project") return previewUrl;
  if (a.source === "library" && a.kind === "audio" && a.libraryId != null) return `/api/assets/${a.libraryId}/file`;
  if (a.source === "builtin" && a.kind === "audio" && a.name?.startsWith("sound:")) return `/api/sounds/${a.name.slice(6)}.wav`;
  return null;
}

export type SwearMode = "leave" | "mute" | "bleep";
const BLEEP_HZ = 1000; // as the export (backend/pipeline/clean.py)
const BLEEP_LEVEL = 0.22;

export class SoundMixer {
  readonly voice: GainNode;
  /** The main track's sound comes in here: swear words are muted on it before the voice bus (brief section 6.5). */
  readonly gate: GainNode;
  private bleep: GainNode;
  swears: { spans: [number, number][]; mode: SwearMode } = { spans: [], mode: "leave" };
  /** Everything is mixed here; sound that isn't voice (an inset video's) joins directly. */
  readonly master: GainNode;
  private analyser: AnalyserNode;
  private highpass: BiquadFilterNode;
  private compressor: DynamicsCompressorNode;
  private cleanOn = false;
  private buffers = new Map<string, Promise<AudioBuffer | null>>();
  private decoded = new Map<string, AudioBuffer | null>();
  private players = new Map<string, Player>();
  private samples = new Float32Array(2048);
  speech: Segment[] = [];

  constructor(
    private ctx: AudioContext,
    private previewUrl: string,
  ) {
    this.master = ctx.createGain();
    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 2048;
    this.master.connect(this.analyser).connect(ctx.destination);
    this.voice = ctx.createGain();
    this.highpass = ctx.createBiquadFilter();
    this.highpass.type = "highpass";
    this.highpass.Q.value = Math.SQRT1_2; // two poles, as the export's highpass=poles=2
    this.compressor = ctx.createDynamicsCompressor();
    this.highpass.connect(this.compressor).connect(this.master);
    this.voice.connect(this.master);
    this.gate = ctx.createGain();
    this.gate.connect(this.voice);
    this.bleep = ctx.createGain();
    this.bleep.gain.value = 0;
    this.bleep.connect(this.master);
    const tone = ctx.createOscillator();
    tone.frequency.value = BLEEP_HZ;
    tone.connect(this.bleep);
    tone.start();
  }

  /** Swear words: the main track's sound off (and the bleep on) while one is said, a moment ahead. */
  private updateSwears(time: number, playing: boolean): void {
    const at = time + 0.02;
    const { spans, mode } = this.swears;
    const inside = mode !== "leave" && spans.some(([a, b]) => at >= a && at < b);
    const now = this.ctx.currentTime;
    this.gate.gain.setTargetAtTime(inside ? 0 : 1, now, 0.004);
    this.bleep.gain.setTargetAtTime(inside && playing && mode === "bleep" ? BLEEP_LEVEL : 0, now, 0.004);
  }

  /** Keep the voice bus's clean-up in step with the document. */
  private setClean(clean: number): void {
    const on = clean > 0;
    if (on) {
      const p = cleanPreview(clean);
      this.highpass.frequency.value = p.highpass;
      this.compressor.threshold.value = p.threshold_db;
      this.compressor.ratio.value = p.ratio;
      this.compressor.attack.value = p.attack;
      this.compressor.release.value = p.release;
      this.compressor.knee.value = p.knee;
    }
    if (on === this.cleanOn) return;
    this.voice.disconnect();
    this.voice.connect(on ? this.highpass : this.master);
    this.cleanOn = on;
  }

  private buffer(url: string): AudioBuffer | null | undefined {
    if (this.decoded.has(url)) return this.decoded.get(url);
    if (!this.buffers.has(url)) {
      const p = fetch(url)
        .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(String(r.status)))))
        .then((b) => this.ctx.decodeAudioData(b))
        .catch(() => null)
        .then((buf) => {
          this.decoded.set(url, buf);
          return buf;
        });
      this.buffers.set(url, p);
    }
    return undefined; // still loading: scheduled on a later frame
  }

  /** Called every frame by the engine with the timeline time. */
  update(doc: Doc, time: number, playing: boolean, hard: boolean): void {
    this.setClean(doc.voice.clean);
    this.updateSwears(time, playing);
    const now = this.ctx.currentTime;
    const live = new Set<string>();
    for (const track of audioTracks(doc)) {
      if (track.muted || track.hidden) continue;
      for (const it of track.items) {
        if (it.muted) continue;
        const end = it.start + soundDuration(it);
        const url = soundUrl(doc, it.assetId, this.previewUrl);
        if (!url || end <= time) continue;
        const id = `${track.id}/${it.id}`;
        live.add(id);
        const bus = track.role === "voice" ? this.voice : this.master;
        const key = [url, it.start, it.sourceIn, it.sourceOut, it.speed, it.loop, it.length, track.role].join("|");
        let p = this.players.get(id);
        if (p && (p.key !== key || (hard && playing) || !playing)) {
          this.stop(p);
          p = undefined;
          this.players.delete(id);
        }
        if (!playing) continue;
        if (!p) {
          const made = this.start(it, url, key, bus, time, now);
          if (!made) continue;
          p = made;
          this.players.set(id, p);
        }
        // The level: volume, fades and getting quieter under speech, a moment ahead (smoothed over 10 ms).
        const at = time + 0.02;
        let g = 0;
        if (at >= it.start && at < end) {
          g = dbToGain(it.volumeDb) * fadeGain(at - it.start, end - it.start, it.fadeIn, it.fadeOut);
          if (it.duck.enabled) g *= duckGain(at, this.speech, it.duck.amountDb);
        }
        p.gain.gain.setTargetAtTime(g, now, 0.01);
        if (p.media) this.follow(p.media, it, time);
      }
    }
    for (const [id, p] of this.players) {
      if (!live.has(id)) {
        this.stop(p);
        this.players.delete(id);
      }
    }
  }

  private start(it: AudioItem, url: string, key: string, bus: AudioNode, time: number, now: number): Player | null {
    const gain = this.ctx.createGain();
    gain.gain.value = 0;
    gain.connect(bus);
    if (url === this.previewUrl) {
      // Detached sound: the preview copy's sound through its own element (long videos aren't decoded whole).
      const media = new Audio(url);
      media.crossOrigin = "anonymous";
      media.preservesPitch = true;
      this.ctx.createMediaElementSource(media).connect(gain);
      const p: Player = { key, gain, media };
      this.follow(media, it, time);
      return p;
    }
    const buf = this.buffer(url);
    if (!buf) {
      gain.disconnect();
      return null;
    }
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.playbackRate.value = it.speed;
    const unit = it.sourceOut - it.sourceIn;
    const into = Math.max(0, time - it.start) * it.speed; // seconds of the file already played
    const when = now + Math.max(0, it.start - time);
    const left = soundDuration(it) - Math.max(0, time - it.start);
    if (it.loop) {
      src.loop = true;
      src.loopStart = it.sourceIn;
      src.loopEnd = it.sourceOut;
      src.start(when, it.sourceIn + (into % unit));
    } else {
      src.start(when, it.sourceIn + into, Math.max(0, unit - into));
    }
    src.stop(when + left);
    src.connect(gain);
    return { key, gain, source: src };
  }

  /** Keep a detached sound's element at its place (like the engine's videos). */
  private follow(media: HTMLAudioElement, it: AudioItem, time: number): void {
    const inside = time >= it.start && time < it.start + soundDuration(it);
    if (!inside) {
      if (!media.paused) media.pause();
      return;
    }
    const want = it.sourceIn + (time - it.start) * it.speed;
    media.playbackRate = it.speed;
    if (media.paused || Math.abs(media.currentTime - want) > 0.25) {
      if (Math.abs(media.currentTime - want) > 0.05) media.currentTime = want;
      void media.play().catch(() => undefined);
    }
  }

  private stop(p: Player): void {
    try {
      p.source?.stop();
    } catch {
      // never started
    }
    p.source?.disconnect();
    if (p.media) {
      p.media.pause();
      p.media.removeAttribute("src");
      p.media.load();
    }
    p.gain.disconnect();
  }

  /** The master bus's level now: RMS and peak, 0 to 1. */
  level(): { rms: number; peak: number } {
    this.analyser.getFloatTimeDomainData(this.samples);
    let sum = 0;
    let peak = 0;
    for (const v of this.samples) {
      sum += v * v;
      peak = Math.max(peak, Math.abs(v));
    }
    return { rms: Math.sqrt(sum / this.samples.length), peak };
  }

  destroy(): void {
    for (const p of this.players.values()) this.stop(p);
    this.players.clear();
  }
}
