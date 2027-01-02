// What ClipMaker learned from the clips kept and dropped (brief section 6.4): how far along it is, what stands
// out, the switch, and a way to forget it all.
import { useEffect, useState } from "react";
import { api, toFriendly, type SettingsOut, type SettingsUpdate } from "../api/client";
import { Button, Dialog, Toggle, toast } from "../ui";

type Learning = Awaited<ReturnType<typeof api.learning>>;

export default function LearningSettings({ settings, save }: { settings: SettingsOut; save: (c: SettingsUpdate, said?: string) => Promise<void> }) {
  const [state, setState] = useState<Learning | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.learning().then(setState).catch(() => setState(null));
  }, [settings.learn_from_me]);

  const reset = async () => {
    setBusy(true);
    try {
      const r = await api.resetLearning();
      setState(await api.learning());
      toast(r.removed ? "ClipMaker forgot what it learned. It starts again from your next choices." : "There was nothing to forget.");
      setAsking(false);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };

  const n = state?.decisions ?? 0;
  const needed = state?.needed ?? 30;
  return (
    <>
      <Toggle
        label="Learn from the clips I keep"
        hint="Downloads, edits, deletes and thumbs up or down teach ClipMaker what you like, and it ranks new clips a little toward that. It stays on this computer."
        checked={settings.learn_from_me}
        onChange={(learn_from_me) => void save({ learn_from_me }, learn_from_me ? "Saved. ClipMaker will learn from what you keep." : "Saved. Ranking goes back to the score alone.")}
      />
      {state && settings.learn_from_me && (
        <div className="max-w-prose space-y-2 text-base" aria-live="polite">
          {state.weight > 0 ? (
            <p>
              Learned from {n} clips you kept or didn't. It now counts for {Math.round(state.weight * 100)}% of each clip's ranking, and each clip it moved says so in
              "Why this clip".
            </p>
          ) : (
            <p className="text-muted">
              {n === 0 ? "Nothing learned yet." : `${n} of about ${needed} choices so far.`} It starts to count after about {needed} clips you keep or drop, and
              counts more as it learns.
            </p>
          )}
          {state.summary.length > 0 && (
            <ul className="list-disc pl-5 text-muted">
              {state.summary.map((line) => <li key={line}>{line}</li>)}
            </ul>
          )}
        </div>
      )}
      <div>
        <Button size="sm" variant="secondary" onClick={() => setAsking(true)} disabled={!n}>Reset what ClipMaker learned</Button>
      </div>
      <Dialog
        open={asking}
        title="Forget what ClipMaker learned?"
        onClose={() => setAsking(false)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setAsking(false)}>Keep it</Button>
            <Button variant="danger" busy={busy} onClick={() => void reset()}>Forget</Button>
          </>
        }
      >
        <p>The ranking goes back to the score alone, and thumbs up and down marks are cleared. Your clips stay as they are.</p>
      </Dialog>
    </>
  );
}
