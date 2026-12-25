import { useEffect, useRef, useState } from "react";
import { api, toFriendly, type LengthEstimate, type ProjectDetail } from "../api/client";
import { Button, Dialog, Spinner, toast } from "../ui";
import { aiEstimate, formatMoney } from "../format";
import LengthPicker from "../wheel/LengthPicker";
import { lengthSentence, valueShort, type ClipLength } from "../wheel/physics";
import { clipLengthOf } from "./OptionsRow";

const same = (a: ClipLength, b: ClipLength) => JSON.stringify(a) === JSON.stringify(b);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const atLength = (l: ClipLength) =>
  l.mode === "target" ? `at ${valueShort(l.seconds)}` : l.mode === "range" ? `at ${valueShort(l.min)} to ${valueShort(l.max)}` : "at this length";

/**
 * The Results header's "Find clips at this length": turning the wheel shows how many good moments the
 * saved transcript has at that length (asked a quarter second after the wheel stops), and Find clips makes
 * them without listening again. Clips the person edited always stay.
 */
export default function RefindPanel({ project, working }: { project: ProjectDetail; working: boolean }) {
  const current = clipLengthOf(project.options);
  const [length, setLength] = useState<ClipLength>(current);
  const [estimate, setEstimate] = useState<LengthEstimate | null>(null);
  const [counting, setCounting] = useState(false);
  const [failed, setFailed] = useState(false);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [ai, setAi] = useState<{ per_hour: number; per_10_min: number } | null>(null);
  const changed = !same(length, current);

  // After a re-find the project's length changes: follow it.
  const currentKey = JSON.stringify(current);
  const lastKey = useRef(currentKey);
  useEffect(() => {
    if (lastKey.current !== currentKey) {
      lastKey.current = currentKey;
      setLength(JSON.parse(currentKey));
    }
  }, [currentKey]);

  useEffect(() => {
    api
      .settings()
      .then((s) => {
        const m = s.ai_models.find((x) => x.key === s.ai_model);
        if (s.picking_mode === "ai" && s.has_api_key && m) setAi({ per_hour: Number(m.per_hour), per_10_min: Number(m.per_10_min) });
      })
      .catch(() => undefined);
  }, []);

  // The estimate, a quarter second after the wheel stops. Only the newest answer counts.
  const clipCount = project.clips.length;
  useEffect(() => {
    if (!changed) {
      setEstimate(null);
      setCounting(false);
      return;
    }
    setCounting(true);
    setFailed(false);
    const ctl = new AbortController();
    const t = window.setTimeout(() => {
      api
        .estimateLength(project.id, length, ctl.signal)
        .then((e) => {
          setEstimate(e);
          setCounting(false);
        })
        .catch(() => {
          if (ctl.signal.aborted) return;
          setFailed(true);
          setCounting(false);
        });
    }, 250);
    return () => {
      clearTimeout(t);
      ctl.abort();
    };
  }, [project.id, JSON.stringify(length), changed, clipCount]); // eslint-disable-line react-hooks/exhaustive-deps

  const cost = ai ? aiEstimate(ai, project.duration) : 0;
  const needsAsk = (estimate?.replaces ?? 0) > 0 || ai !== null;

  const run = async () => {
    setBusy(true);
    try {
      await api.refind(project.id, length, ai !== null);
      setAsking(false);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };

  let status;
  if (!changed) status = <p className="text-sm text-muted">Your clips are this length. Turn the wheel to try another.</p>;
  else if (counting || (!estimate && !failed)) status = <Spinner label="Counting good moments" />;
  else if (failed || !estimate) status = <p className="text-sm text-muted">I couldn't count the moments at this length.</p>;
  else if (estimate.will_make === 0) status = <p className="text-sm text-muted">No strong moments at this length. Try a shorter or longer one.</p>;
  else
    status = (
      <div className="space-y-1 text-sm">
        <p className="font-semibold text-paper">
          About {plural(estimate.will_make, "good moment")} {atLength(length)}
        </p>
        {estimate.replaces > 0 && <p className="text-muted">Replaces {plural(estimate.replaces, "clip")} you haven't edited</p>}
        {estimate.keeps > 0 && <p className="text-muted">Keeps {plural(estimate.keeps, "clip")} you edited</p>}
      </div>
    );

  const canRun = changed && !counting && !!estimate && estimate.will_make > 0 && !working && project.has_source;

  return (
    <>
      <LengthPicker
        value={length}
        onChange={setLength}
        title="Find clips at this length"
        extra={
          <div className="space-y-3" aria-live="polite">
            {status}
            {canRun && (
              <Button onClick={() => (needsAsk ? setAsking(true) : void run())} busy={busy && !asking}>
                Find clips
              </Button>
            )}
          </div>
        }
      />
      <Dialog
        open={asking}
        title="Find clips at this length?"
        onClose={() => setAsking(false)}
        actions={
          <>
            <Button onClick={() => setAsking(false)}>Keep my clips</Button>
            <Button variant="primary" busy={busy} onClick={run}>
              {ai ? `Find clips for ${formatMoney(cost)}` : "Find clips"}
            </Button>
          </>
        }
      >
        <p>{lengthSentence(length)}. ClipMaker uses what it already heard, so this is quick.</p>
        {estimate && estimate.replaces > 0 && (
          <p className="mt-3">
            {estimate.replaces === 1 ? "The clip you haven't edited is" : `The ${estimate.replaces} clips you haven't edited are`} replaced.
            {estimate.keeps > 0 && ` ${estimate.keeps === 1 ? "The clip you edited stays" : `The ${estimate.keeps} clips you edited stay`}.`}
          </p>
        )}
        {ai && <p className="mt-3">AI picking is on, so this costs about {formatMoney(cost)}.</p>}
      </Dialog>
    </>
  );
}
