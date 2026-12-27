// The AI helpers in the editor: whether they can be used (AI picking chosen in Settings and a key saved) and
// what one request costs, roughly, before it is sent.
import { useEffect, useState } from "react";
import { api, type SettingsOut } from "../api/client";

// The model thinks before it answers, and its thinking is paid like the answer: a small helper's answer comes
// to a couple of thousand tokens with it (select_ai.estimate counts 3,500 for a batch of clip picks).
export const ANSWER_TOKENS = 2500;
const SETUP_TOKENS = 600; // the instructions sent with every request

export type Ai = { ready: boolean; on: boolean; model: string; estimate: (tokensIn: number, tokensOut?: number) => number };

let cached: Promise<SettingsOut> | null = null;

/** Settings, read once per editor visit (the AI choice and the key don't change while the editor is open). */
function settings(): Promise<SettingsOut> {
  cached ??= api.settings().catch((e) => {
    cached = null;
    throw e;
  });
  return cached;
}

export function forgetAiSettings(): void {
  cached = null;
}

export function useAi(): Ai {
  const [s, setS] = useState<SettingsOut | null>(null);
  useEffect(() => {
    let alive = true;
    settings().then((v) => alive && setS(v)).catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  const model = s?.ai_models.find((m) => m.key === s.ai_model);
  return {
    ready: !!s,
    on: !!s && s.picking_mode === "ai" && s.has_api_key && !!model,
    model: model ? String(model.label) : "",
    estimate: (tokensIn, tokensOut = ANSWER_TOKENS) =>
      model ? ((SETUP_TOKENS + tokensIn) * Number(model.input) + tokensOut * Number(model.output)) / 1e6 : 0,
  };
}

/** "about $0.004", "under $0.001". */
export function dollars(v: number): string {
  if (v < 0.001) return "under $0.001";
  return `about $${v < 0.01 ? v.toFixed(3) : v.toFixed(2)}`;
}
