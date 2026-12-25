import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";
import {
  dragPos,
  dragVelocity,
  flingTarget,
  keyIndex,
  nearest,
  settled,
  step,
  typedIndex,
  valueParts,
  valueWords,
  wheelSteps,
  type Motion,
  type WheelValue,
} from "./physics";
import { tick } from "./tick";

const ROW_H = 44; // at least 44 px, so it's easy to hit on a phone
const RADIUS = 104; // of the cylinder, in px
const STEP_DEG = (2 * Math.asin(ROW_H / 2 / RADIUS) * 180) / Math.PI; // angle between two rows
const HEIGHT = 220;
// Sprocket holes down both edges: small rounded marks every 11 px (four to a row, so they line up with the values).
const SPROCKET_PITCH = ROW_H / 4;
const SPROCKETS = "radial-gradient(2.5px 3.5px, var(--line) 75%, transparent 100%)";

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => matchMedia("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    const mq = matchMedia("(prefers-reduced-motion: reduce)");
    const on = () => setReduced(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return reduced;
}

/**
 * One scroll wheel of values: a 3D cylinder with about five values showing, the chosen one on an amber
 * band with sprocket holes. Mouse wheel, trackpad, drag with momentum, click a value, keys and typing all
 * work. With reduced motion it's a flat list that jumps. For screen readers it's a slider.
 */
export default function LengthWheel({
  values,
  index,
  onChange,
  label,
  min = 0,
  describedBy,
  width = "w-40",
}: {
  values: WheelValue[];
  index: number;
  onChange: (index: number) => void;
  label: string;
  /** Lowest index that can be chosen (the second wheel of a range can't go below the first). */
  min?: number;
  describedBy?: string;
  width?: string;
}) {
  const reduced = useReducedMotion();
  const count = values.length;
  const [pos, setPos] = useState(index);
  const motion = useRef<Motion>({ pos: index, vel: 0, target: index });
  const frame = useRef(0);
  const drag = useRef<{
    startY: number;
    startPos: number;
    points: { t: number; y: number }[];
    moved: boolean;
    id: number;
  } | null>(null);
  const carry = useRef(0);
  const typed = useRef({ text: "", timer: 0 });
  const box = useRef<HTMLDivElement>(null);
  const shown = useRef(index); // the value last reported, so a drag reports each value it passes once
  const latest = useRef({ index, onChange, min, count });
  latest.current = { index, onChange, min, count };

  const run = useCallback(() => {
    cancelAnimationFrame(frame.current);
    let last = performance.now();
    const loop = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      let m = step(motion.current, dt);
      if (settled(m)) m = { pos: m.target, vel: 0, target: m.target };
      motion.current = m;
      setPos(m.pos);
      if (m.vel !== 0 || m.pos !== m.target) frame.current = requestAnimationFrame(loop);
    };
    frame.current = requestAnimationFrame(loop);
  }, []);

  const goTo = useCallback(
    (target: number, vel = motion.current.vel) => {
      motion.current = { pos: motion.current.pos, vel, target };
      if (reduced) {
        motion.current = { pos: target, vel: 0, target };
        setPos(target);
      } else run();
    },
    [reduced, run],
  );

  // A new value from outside (or from a choice here) moves the wheel to it.
  useLayoutEffect(() => {
    shown.current = index;
    if (drag.current) return;
    if (motion.current.target !== index) goTo(index);
  }, [index, goTo]);

  useEffect(() => () => cancelAnimationFrame(frame.current), []);

  const choose = (i: number) => {
    const { index: cur, onChange: change, min: lo, count: n } = latest.current;
    const next = Math.min(n - 1, Math.max(lo, i));
    if (next !== shown.current) tick();
    shown.current = next;
    if (next !== cur) change(next);
    return next;
  };

  // Mouse wheel and trackpad. A native listener, because the page must not scroll while the wheel turns.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = wheelSteps(e.deltaY, e.deltaMode, carry.current);
      carry.current = r.carry;
      if (r.steps) goTo(choose(shown.current + r.steps));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [goTo]);

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    cancelAnimationFrame(frame.current);
    drag.current = {
      startY: e.clientY,
      startPos: motion.current.pos,
      points: [{ t: e.timeStamp, y: e.clientY }],
      moved: false,
      id: e.pointerId,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    const dy = e.clientY - d.startY;
    if (Math.abs(dy) > 4) d.moved = true;
    if (!d.moved) return;
    d.points.push({ t: e.timeStamp, y: e.clientY });
    if (d.points.length > 8) d.points.shift();
    const p = dragPos(d.startPos, dy, ROW_H, count, min);
    motion.current = { pos: p, vel: 0, target: motion.current.target };
    setPos(p);
    choose(nearest(p, count, min));
  };
  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    drag.current = null;
    if (!d.moved) {
      // A click: jump to the value that was clicked.
      const rect = e.currentTarget.getBoundingClientRect();
      const dy = e.clientY - (rect.top + rect.height / 2);
      const rows = reduced ? dy / ROW_H : (Math.asin(Math.max(-1, Math.min(1, dy / RADIUS))) * 180) / Math.PI / STEP_DEG;
      goTo(choose(Math.round(motion.current.pos + rows)), 0);
      return;
    }
    // The release counts as a point, so a drag that stopped before letting go doesn't fling.
    const vel = reduced ? 0 : dragVelocity([...d.points, { t: e.timeStamp, y: e.clientY }], ROW_H);
    goTo(choose(flingTarget(motion.current.pos, vel, count, min)), vel);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const next = keyIndex(e.key, shown.current, count, min);
    if (next !== null) {
      e.preventDefault();
      goTo(choose(next));
      return;
    }
    if (e.key.length === 1 && /[\d.,a-z ]/i.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const t = typed.current;
      clearTimeout(t.timer);
      t.text += e.key;
      t.timer = window.setTimeout(() => (t.text = ""), 900);
      const i = typedIndex(t.text, values, min);
      if (i >= 0) goTo(choose(i));
    }
  };

  const value = values[index];
  // A fixed set of rows, recycled as the wheel turns: each value takes the slot (index mod 7), and no two
  // values that can show at once share one, so React only moves and relabels the same seven elements.
  const rows = (ink: boolean) => {
    const out = [];
    for (let i = Math.max(0, Math.ceil(pos - 2.65)); i <= Math.min(count - 1, Math.floor(pos + 2.65)); i++) {
      const off = i - pos;
      if (ink && Math.abs(off) >= 1) continue; // the ink copy only shows where a row crosses the band
      const closeness = Math.max(0, 1 - Math.abs(off)); // 1 on the band, 0 a row away
      const scale = 1 + 0.22 * closeness;
      const style: CSSProperties = reduced
        ? { transform: `translateY(${off * ROW_H}px) scale(${scale})` }
        : { transform: `rotateX(${-off * STEP_DEG}deg) translateZ(${RADIUS}px) scale(${scale})`, backfaceVisibility: "hidden" };
      const { number, unit } = valueParts(values[i]);
      const blocked = i < min;
      out.push(
        <div
          key={`slot-${i % 7}`}
          className={`absolute inset-x-0 top-1/2 flex items-baseline justify-center gap-1 ${
            ink ? "text-amber-ink" : blocked ? "text-muted opacity-40" : closeness > 0.5 ? "text-paper" : "text-muted"
          }`}
          style={{ height: ROW_H, marginTop: -ROW_H / 2, lineHeight: `${ROW_H}px`, ...style }}
        >
          <span className="tabular font-display text-2xl font-semibold" style={{ fontStretch: "75%" }}>
            {number}
          </span>
          {unit && <span className="text-sm font-semibold">{unit}</span>}
        </div>,
      );
    }
    return out;
  };

  const cylinder: CSSProperties = reduced ? {} : { transformStyle: "preserve-3d", transform: `translateZ(${-RADIUS}px)` };
  const band = `calc(50% - ${ROW_H / 2}px)`;

  return (
    <div
      ref={box}
      role="slider"
      tabIndex={0}
      aria-label={label}
      aria-orientation="vertical"
      aria-valuemin={min}
      aria-valuemax={count - 1}
      aria-valuenow={index}
      aria-valuetext={valueWords(value)}
      aria-describedby={describedBy}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onKeyDown={onKeyDown}
      className={`relative shrink-0 cursor-grab touch-none select-none overflow-hidden rounded-lg bg-panel active:cursor-grabbing ${width}`}
      style={{ height: HEIGHT }}
    >
      {/* The amber selection band. */}
      <div aria-hidden className="absolute inset-x-4 rounded-md bg-amber-fill" style={{ top: band, height: ROW_H }} />
      {/* Values in two layers: plain everywhere, and dark ink only where they cross the band. Sprocket holes
          run down both edges and move with the values, like film through a viewer. */}
      <div
        aria-hidden
        className="absolute inset-0"
        style={{
          perspective: reduced ? undefined : "700px",
          maskImage: "linear-gradient(to bottom, transparent 5%, black 32%, black 68%, transparent 95%)",
        }}
      >
        {["left-1.5", "right-1.5"].map((side) => (
          <div
            key={side}
            className={`absolute inset-y-0 w-1.5 ${side}`}
            style={{ backgroundImage: SPROCKETS, backgroundSize: `100% ${SPROCKET_PITCH}px`, backgroundPositionY: `${-pos * ROW_H}px` }}
          />
        ))}
        <div className="absolute inset-0" style={cylinder}>
          {rows(false)}
        </div>
      </div>
      <div
        aria-hidden
        className="absolute inset-0"
        style={{
          perspective: reduced ? undefined : "700px",
          clipPath: `inset(${band} 0 ${band} 0)`,
        }}
      >
        <div className="absolute inset-0" style={cylinder}>
          {rows(true)}
        </div>
      </div>
    </div>
  );
}
