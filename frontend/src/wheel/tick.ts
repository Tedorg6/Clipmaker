/** The wheel's optional tick (and a tiny vibration on phones). Off unless switched on in Settings. */

const KEY = "clipmaker-wheel-sound";
let ctx: AudioContext | null = null;
let lastTick = 0;

export function wheelSoundOn(): boolean {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

export function setWheelSound(on: boolean): void {
  try {
    localStorage.setItem(KEY, on ? "on" : "off");
  } catch {
    // private browsing without storage: the switch just won't be remembered
  }
}

/** A short, quiet click. Ticks closer than 25 ms apart are skipped so a fast spin doesn't buzz. */
export function tick(): void {
  if (!wheelSoundOn()) return;
  const now = performance.now();
  if (now - lastTick < 25) return;
  lastTick = now;
  try {
    ctx ??= new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
    const t = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(1800, t);
    osc.frequency.exponentialRampToValueAtTime(900, t + 0.02);
    gain.gain.setValueAtTime(0.06, t);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.025);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t);
    osc.stop(t + 0.03);
  } catch {
    // no sound available: nothing to do
  }
  if ("vibrate" in navigator && matchMedia("(pointer: coarse)").matches) navigator.vibrate(4);
}
