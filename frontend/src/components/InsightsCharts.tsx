// The Insights charts (brief section 11), drawn by the dataviz rules: one chart per question, thin marks, a
// labelled axis, colours from the validated --viz tokens (above your usual / below it / about the same), a text
// label beside every colour, and a table for every chart. Values come from the server; nothing here invents one.
import { useState } from "react";
import type { BestTimesPlatform, InsightFinding, InsightOption, PlatformId } from "../api/client";
import { Tooltip } from "../ui";
import { PlatformDot } from "./PlanParts";
import { effectLabel, ratioPos, sureWords } from "../insightsFormat";

export { count, effectLabel, ratioPos, signed, sureWords } from "../insightsFormat";

type Option = InsightOption;
type Finding = InsightFinding;
type TimesPlatform = BestTimesPlatform;

function tone(effect: number, soft: boolean): string {
  if (Math.abs(effect) < 0.05) return "bg-viz-mid";
  if (effect > 0) return soft ? "bg-viz-up-soft" : "bg-viz-up";
  return soft ? "bg-viz-down-soft" : "bg-viz-down";
}

const TICKS: { ratio: number; label: string }[] = [
  { ratio: 0.5, label: "½×" },
  { ratio: 0.75, label: "" },
  { ratio: 1, label: "your usual" },
  { ratio: 1.5, label: "" },
  { ratio: 2, label: "2×" },
];

/** One finding: each value of a fact against your usual, as a table whose third column is a bar from the middle
 * (your usual) to the left (below) or right (above), on a doubling scale. */
export function FindingChart({ finding }: { finding: Finding }) {
  return (
    <table className="w-full border-collapse text-sm">
      <caption className="sr-only">
        {finding.title}: each option against your usual. {finding.summary}
      </caption>
      <thead>
        <tr className="text-left text-xs text-muted">
          <th scope="col" className="w-[36%] pb-1 font-medium">
            {finding.title}
          </th>
          <th scope="col" className="w-12 pb-1 text-right font-medium">
            Posts
          </th>
          <th scope="col" className="pb-1 pl-3 font-medium">
            <span className="sr-only">Against your usual</span>
            <span aria-hidden className="relative block h-4">
              {TICKS.filter((t) => t.label).map((t) => (
                <span key={t.label} className="absolute -translate-x-1/2 whitespace-nowrap tabular-nums" style={{ left: `${ratioPos(t.ratio)}%` }}>
                  {t.label}
                </span>
              ))}
            </span>
          </th>
        </tr>
      </thead>
      <tbody>
        {finding.options.map((o) => (
          <EffectRow key={o.value} option={o} />
        ))}
      </tbody>
    </table>
  );
}

function EffectRow({ option: o }: { option: Option }) {
  const ratio = 1 + o.effect;
  const end = ratioPos(ratio);
  const left = Math.min(50, end);
  const width = Math.abs(end - 50);
  const up = o.effect >= 0;
  const near = Math.abs(o.effect) < 0.05; // "about usual": written over the middle line, no bar
  const soft = o.posts < 8 || o.confidence === "low";
  const words = `${o.value}: ${o.effect_words}, from ${o.posts} post${o.posts === 1 ? "" : "s"} (${sureWords(o).toLowerCase()}).`;
  return (
    <tr className="border-t border-line/60 hover:bg-raised/40">
      <th scope="row" className="py-2 pr-2 text-left font-normal">
        <span className="block text-paper">{o.value}</span>
        <span className="block text-xs text-muted">{sureWords(o)}</span>
      </th>
      <td className="py-2 text-right align-middle tabular-nums text-muted">{o.posts}</td>
      <td className="py-2 pl-3 align-middle">
        <Tooltip content={words} delay={150} className="block">
          <span className="relative block h-7" aria-label={words} role="img">
            {TICKS.map((t) => (
              <span
                key={t.ratio}
                aria-hidden
                className={`absolute inset-y-0 w-px ${t.ratio === 1 ? "bg-viz-axis" : "bg-viz-grid"}`}
                style={{ left: `${ratioPos(t.ratio)}%` }}
              />
            ))}
            {!near && width > 0.2 && (
              <span
                aria-hidden
                className={`absolute top-1/2 h-3 -translate-y-1/2 ${tone(o.effect, soft)} ${up ? "rounded-r" : "rounded-l"}`}
                style={{ left: `${left}%`, width: `${width}%` }}
              />
            )}
            <span
              aria-hidden
              className={`absolute top-1/2 text-xs font-semibold whitespace-nowrap tabular-nums text-paper ${
                near ? "translate-x-[-50%] translate-y-[-50%] rounded bg-panel px-1" : up ? "translate-y-[-50%] pl-1.5" : "translate-x-[-100%] translate-y-[-50%] pr-1.5"
              }`}
              style={{ left: `${near ? 50 : end}%` }}
            >
              {effectLabel(o.effect)}
            </span>
          </span>
        </Tooltip>
      </td>
    </tr>
  );
}

// --- best times ---------------------------------------------------------------------------------------------------

const BINS: { min: number; cls: string; label: string }[] = [
  { min: 2, cls: "bg-viz-up", label: "2× or more" },
  { min: 1.25, cls: "bg-viz-up-soft", label: "Above" },
  { min: 0.8, cls: "bg-viz-mid", label: "About usual" },
  { min: 0.5, cls: "bg-viz-down-soft", label: "Below" },
  { min: 0, cls: "bg-viz-down", label: "½× or less" },
];

function bin(score: number) {
  return BINS.find((b) => score >= b.min) ?? BINS[BINS.length - 1];
}

/** Which days and times of day did best on one platform: 7 days across, 4-hour blocks down, each cell coloured by
 * the median "× your usual" of the posts that went out then. Empty cells had no posts. */
export function BestTimesGrid({ data, days, blocks }: { data: TimesPlatform; days: string[]; blocks: string[] }) {
  const [asTable, setAsTable] = useState(false);
  const at = new Map(data.cells.map((c) => [`${c.day} ${c.block}`, c]));
  return (
    <figure className="min-w-0">
      <figcaption className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1">
        <PlatformDot id={data.platform as PlatformId} />
        <span className="font-semibold text-paper">{data.name}</span>
        <span className="text-sm text-muted">
          {data.posts} post{data.posts === 1 ? "" : "s"} compared
        </span>
        <button type="button" onClick={() => setAsTable((v) => !v)} className="ml-auto text-sm text-muted underline underline-offset-2 hover:text-paper">
          {asTable ? "Show as a chart" : "Show as a table"}
        </button>
      </figcaption>
      {asTable ? (
        <table className="w-full text-sm">
          <caption className="sr-only">Best times on {data.name}</caption>
          <thead>
            <tr className="text-left text-xs text-muted">
              <th scope="col" className="pb-1 font-medium">
                When
              </th>
              <th scope="col" className="pb-1 text-right font-medium">
                Posts
              </th>
              <th scope="col" className="pb-1 pl-3 font-medium">
                Against your usual
              </th>
            </tr>
          </thead>
          <tbody>
            {data.cells.map((c) => (
              <tr key={`${c.day} ${c.block}`} className="border-t border-line/60">
                <th scope="row" className="py-1.5 text-left font-normal">
                  {days[c.day]} {blocks[c.block]}
                </th>
                <td className="py-1.5 text-right tabular-nums text-muted">{c.posts}</td>
                <td className="py-1.5 pl-3">{c.score_words}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div role="grid" aria-label={`Best times on ${data.name}`} className="grid grid-cols-[auto_repeat(7,minmax(0,1fr))] gap-0.5 text-xs">
          <div role="row" className="contents">
            <span role="columnheader">
              <span className="sr-only">Time of day</span>
            </span>
            {days.map((d) => (
              <span key={d} role="columnheader" className="pb-1 text-center text-muted">
                {d}
              </span>
            ))}
          </div>
          {blocks.map((b, bi) => (
            <div key={b} role="row" className="contents">
              <span role="rowheader" className="flex items-center justify-end pr-2 whitespace-nowrap text-muted tabular-nums">
                {b.replace(" to ", "–")}
              </span>
              {days.map((d, di) => {
                const c = at.get(`${di} ${bi}`);
                if (!c)
                  return (
                    <span key={d} role="gridcell" aria-label={`${d} ${b}: no posts`} className="h-7 rounded border border-viz-grid" />
                  );
                return (
                  <span key={d} role="gridcell" className="flex">
                    <Tooltip content={c.words} delay={100} className="flex w-full">
                      <span tabIndex={0} aria-label={c.words} className={`block h-7 w-full rounded ${bin(c.score).cls} outline-offset-1 hover:brightness-110`} />
                    </Tooltip>
                  </span>
                );
              })}
            </div>
          ))}
        </div>
      )}
      <p className="mt-3 text-sm text-paper">{data.best_words}</p>
    </figure>
  );
}

/** The key to the best-times colours, shared by every platform's grid. */
export function BestTimesLegend() {
  return (
    <ul aria-label="Colour key" className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-muted">
      {[...BINS].reverse().map((b) => (
        <li key={b.label} className="flex items-center gap-1.5">
          <span aria-hidden className={`h-3 w-5 rounded-sm ${b.cls}`} />
          {b.label}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <span aria-hidden className="h-3 w-5 rounded-sm border border-viz-grid" />
        No posts
      </li>
    </ul>
  );
}
