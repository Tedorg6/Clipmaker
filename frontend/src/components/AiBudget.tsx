// The monthly AI budget in Settings (brief section 17): the cap, what has been spent this month and on what, a
// warning from 80%, and the message when AI is paused at the cap.
import { useEffect, useState } from "react";
import { api, toFriendly, type BudgetOut, type SettingsOut } from "../api/client";
import { Button, Input, ProgressBar, toast } from "../ui";

const money = (v: number) => `$${v.toFixed(2)}`;

export default function AiBudget({ settings, onSaved }: { settings: SettingsOut; onSaved: (s: SettingsOut) => void }) {
  const [b, setB] = useState<BudgetOut | null>(null);
  const [cap, setCap] = useState(String(settings.ai_budget));
  const [busy, setBusy] = useState(false);
  const load = () => api.budget().then(setB).catch(() => undefined);
  useEffect(() => {
    void load();
  }, []);
  useEffect(() => setCap(String(settings.ai_budget)), [settings.ai_budget]);

  const value = Number(cap);
  const valid = cap.trim() !== "" && Number.isFinite(value) && value >= 0 && value <= 1000;
  const save = async () => {
    if (!valid || value === settings.ai_budget) return;
    setBusy(true);
    try {
      onSaved(await api.saveSettings({ ai_budget: Math.round(value * 100) / 100 }));
      toast(value === 0 ? "Saved. AI features are off until you raise the budget." : `Saved. The AI budget is ${money(value)} a month.`);
      await load();
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setBusy(false);
    }
  };
  const month = b ? new Date(`${b.month}-01T12:00:00`).toLocaleDateString(undefined, { month: "long" }) : "";
  const resets = b ? new Date(`${b.resets_on}T12:00:00`).toLocaleDateString(undefined, { month: "long", day: "numeric" }) : "";

  return (
    <div className="space-y-3">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <label className="block space-y-1">
          <span className="text-sm font-semibold">Monthly AI budget</span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="text-muted">$</span>
            <Input type="number" inputMode="decimal" min={0} max={1000} step={0.5} value={cap} onChange={(e) => setCap(e.target.value)}
              aria-describedby="ai-budget-hint" aria-invalid={!valid} className="w-28" />
          </span>
        </label>
        <Button type="submit" size="sm" busy={busy} disabled={!valid || value === settings.ai_budget}>Save budget</Button>
      </form>
      <p id="ai-budget-hint" className="text-sm text-muted">
        For everything that uses Claude: picking clips, titles, key words, post text and translations. ClipMaker warns you at 80%; at the budget it pauses AI
        and uses free mode until next month.
      </p>
      {b && (
        <div className="space-y-2">
          <ProgressBar value={b.share} label="AI spending this month" size="sm" />
          <p className="text-sm">
            {money(b.spent)} of {money(b.cap)} used in {month}. It starts again on {resets}.
          </p>
          {b.note && (
            <p role={b.paused ? "alert" : "status"} className={`text-sm font-semibold ${b.paused ? "text-danger" : "text-amber-text"}`}>{b.note}</p>
          )}
          {b.by_feature.length > 0 && (
            <ul aria-label="AI spending by feature this month" className="text-sm text-muted">
              {b.by_feature.map((f) => (
                <li key={f.feature}>{f.label}: {money(f.cost)} ({f.requests} {f.requests === 1 ? "request" : "requests"})</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
