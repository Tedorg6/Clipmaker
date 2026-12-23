// Tells the preview, the playhead and the captions where the video is, every frame while playing and
// once after each jump, without re-rendering the whole editor 60 times a second.
export type ClockListener = (time: number, playing: boolean) => void;

export class VideoClock {
  private listeners = new Set<ClockListener>();
  private video: HTMLVideoElement | null = null;
  private raf = 0;
  /** Where playing should stop (seconds into the video), or null to play on. */
  stopAt: number | null = null;

  attach(video: HTMLVideoElement | null): void {
    if (this.video === video) return;
    this.detach();
    this.video = video;
    if (!video) return;
    video.addEventListener("play", this.onPlay);
    video.addEventListener("pause", this.onTick);
    video.addEventListener("seeked", this.onTick);
    video.addEventListener("loadeddata", this.onTick);
    video.addEventListener("ended", this.onTick);
  }

  detach(): void {
    cancelAnimationFrame(this.raf);
    const v = this.video;
    if (!v) return;
    v.removeEventListener("play", this.onPlay);
    v.removeEventListener("pause", this.onTick);
    v.removeEventListener("seeked", this.onTick);
    v.removeEventListener("loadeddata", this.onTick);
    v.removeEventListener("ended", this.onTick);
    this.video = null;
  }

  subscribe(fn: ClockListener): () => void {
    this.listeners.add(fn);
    if (this.video) fn(this.video.currentTime, !this.video.paused);
    return () => {
      this.listeners.delete(fn);
    };
  }

  get time(): number {
    return this.video?.currentTime ?? 0;
  }

  get playing(): boolean {
    return !!this.video && !this.video.paused;
  }

  /** Tell everyone again (after the settings changed while paused). */
  poke(): void {
    this.onTick();
  }

  private emit(): void {
    const v = this.video;
    if (!v) return;
    const playing = !v.paused && !v.ended;
    this.listeners.forEach((fn) => fn(v.currentTime, playing));
  }

  private onPlay = (): void => {
    cancelAnimationFrame(this.raf);
    const loop = () => {
      const v = this.video;
      if (!v) return;
      if (this.stopAt !== null && v.currentTime >= this.stopAt - 0.01) {
        v.pause();
        v.currentTime = this.stopAt;
        this.stopAt = null;
      }
      this.emit();
      if (!v.paused && !v.ended) this.raf = requestAnimationFrame(loop);
    };
    this.raf = requestAnimationFrame(loop);
  };

  private onTick = (): void => {
    this.emit();
  };
}
