// What ClipMaker is learning from the user's posts (brief section 12): each learned rule with its reason and
// evidence, where it is used, and a switch to turn it off; the Try new things share; and what changed this week.
// All numbers come from the server, which labels them as estimates.
import { useCallback, useEffect, useState } from "react";
import { api, type LearnRule, type Learned } from "../api/client";
import { Slider, Switch, toast } from "../ui";

const SURE_TONE: Record<string, string> = {
  Clear: "text-paper",
  Likely: "text-paper",
  Unclear: "text-muted",
  "Early signal": "text-muted",
};

export function LearningPanel({ version, phone }: { version: number; phone: boolean }) {
  const [data, setData] = useState<Learned | null>(null);
  const [share, setShare] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.learned());
    } catch {
      setData(null);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load, version]);

  const change = async (body: { rule?: string; on?: boolean; explore?: number }, done: string) => {
    try {
      setData(await api.setLearned(body));
      toast(done);
    } catch {
      toast("That didn't save. Try again.");
      void load();
    }
  };

  if (!data) return null;
  const explore = share ?? Math.round(data.explore * 100);
  return (
    <section aria-labelledby="learning-title" className="mb-10">
      <h2 id="learning-title" className="font-display mb-1 text-lg font-semibold">
        What ClipMaker is learning
      </h2>
      <p className="mb-4 max-w-prose text-sm text-muted">
        {data.message ||
          "From your own posts' numbers, on this computer. The figures are estimates that firm up as you post more, never promises."}
      </p>
      {data.scored > 0 && (
        <>
          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg bg-panel p-5">
              <h3 className="font-semibold text-paper">What changed this week</h3>
              {data.changes_since && <p className="mt-0.5 text-xs text-muted">{data.changes_since}</p>}
              <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm">
                {data.changes.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-lg bg-panel p-5">
              <h3 className="font-semibold text-paper">Try new things</h3>
              {phone ? (
                <p className="mt-2 text-sm">{data.explore_words}</p>
              ) : (
                <>
                  <div className="mt-3 max-w-sm">
                    <Slider
                      label="Share of suggestions that try something new"
                      value={explore}
                      min={0}
                      max={50}
                      step={5}
                      unit="%"
                      defaultValue={20}
                      onChange={setShare}
                      onCommit={(v) => {
                        setShare(null);
                        void change({ explore: v / 100 }, `Try new things: ${v}%`);
                      }}
                    />
                  </div>
                  <p className="mt-2 text-sm text-muted">{data.explore_words}</p>
                </>
              )}
            </div>
          </div>
          <ul aria-label="Learned rules" className="grid gap-4 lg:grid-cols-2">
            {data.rules.map((r) => (
              <RuleCard key={r.id} rule={r} phone={phone} onSwitch={(on) => void change({ rule: r.id, on }, `${r.title}: ${on ? "used" : "not used"}`)} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function RuleCard({ rule: r, phone, onSwitch }: { rule: LearnRule; phone: boolean; onSwitch: (on: boolean) => void }) {
  const titleId = `rule-${r.id.replace(/[^a-z0-9]/gi, "-")}`;
  return (
    <li className={`rounded-lg bg-panel p-5 ${r.on ? "" : "opacity-80"}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id={titleId} className="font-semibold text-paper">{r.title}</h3>
          {r.enough && <p className={`text-xs font-semibold ${SURE_TONE[r.sure] ?? "text-muted"}`}>{r.sure}</p>}
        </div>
        {!phone && (
          <label className="flex shrink-0 items-center gap-2 text-sm text-muted">
            Use this
            <Switch checked={r.on} onChange={onSwitch} labelledBy={titleId} />
          </label>
        )}
      </div>
      <p className="mt-2 text-sm">{r.why}</p>
      {r.enough && r.options.length > 1 && (
        <table className="mt-3 w-full text-sm">
          <caption className="sr-only">{r.title}: each option's estimate</caption>
          <thead>
            <tr className="text-left text-xs text-muted">
              <th scope="col" className="pb-1 font-normal">Option</th>
              <th scope="col" className="pb-1 text-right font-normal">Posts</th>
              <th scope="col" className="pb-1 pl-3 font-normal">Estimate</th>
            </tr>
          </thead>
          <tbody>
            {r.options.map((o) => (
              <tr key={o.value} className="border-t border-line">
                <th scope="row" className="py-1.5 text-left font-normal">{o.label}</th>
                <td className="py-1.5 text-right tabular-nums text-muted">{o.posts}</td>
                <td className="py-1.5 pl-3">{o.effect_words}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="mt-3 text-xs text-muted">
        {r.on ? "Used in: " : "Turned off. When on, used in: "}
        {r.used_for}
      </p>
    </li>
  );
}
