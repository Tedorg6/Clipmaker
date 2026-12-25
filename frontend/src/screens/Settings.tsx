import { useEffect, useState, type ReactNode } from "react";
import { api, toFriendly, type ClipOptions, type FriendlyError, type SettingsOut, type SettingsUpdate } from "../api/client";
import OptionsRow, { DEFAULT_OPTIONS } from "../components/OptionsRow";
import { Button, Dialog, ErrorPanel, Segmented, Spinner, toast } from "../ui";
import { formatMoney } from "../format";
import { Link } from "../router";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "../theme";

const LANGUAGES: [string, string][] = [
  ["auto", "Detect automatically"], ["en", "English"], ["es", "Spanish"], ["fr", "French"], ["de", "German"],
  ["it", "Italian"], ["pt", "Portuguese"], ["nl", "Dutch"], ["pl", "Polish"], ["tr", "Turkish"], ["ru", "Russian"],
  ["uk", "Ukrainian"], ["ar", "Arabic"], ["he", "Hebrew"], ["hi", "Hindi"], ["ja", "Japanese"], ["ko", "Korean"],
  ["zh", "Chinese"], ["id", "Indonesian"], ["vi", "Vietnamese"], ["th", "Thai"], ["sv", "Swedish"],
];

function Section({ title, children, description }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-panel p-6">
      <h2 className="text-xl font-semibold">{title}</h2>
      {description && <p className="mt-1 text-muted">{description}</p>}
      <div className="mt-5 space-y-5">{children}</div>
    </section>
  );
}

export default function Settings() {
  const theme = useThemeChoice();
  const [s, setS] = useState<SettingsOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [key, setKey] = useState("");
  const [keyBusy, setKeyBusy] = useState(false);
  const [keyResult, setKeyResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [folder, setFolder] = useState("");
  const [updating, setUpdating] = useState(false);
  const [confirmAi, setConfirmAi] = useState(false);

  useEffect(() => {
    api
      .settings()
      .then((v) => {
        setS(v);
        setFolder(v.projects_dir);
      })
      .catch((e) => setError(toFriendly(e)));
  }, []);

  const save = async (patch: SettingsUpdate, message = "Saved") => {
    try {
      const v = await api.saveSettings(patch);
      setS(v);
      toast(message);
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  const saveKey = async () => {
    setKeyBusy(true);
    setKeyResult(null);
    try {
      const v = await api.saveKey(key.trim());
      setS(v);
      setKey("");
      const t = await api.testKey();
      setKeyResult(t);
      if (t.ok && v.picking_mode !== "ai") setS(await api.saveSettings({ picking_mode: "ai" }));
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setKeyBusy(false);
    }
  };

  const testKey = async () => {
    setKeyBusy(true);
    try {
      setKeyResult(await api.testKey());
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setKeyBusy(false);
    }
  };

  if (!s) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-10">
        {error ? <ErrorPanel error={error} onAction={() => window.location.reload()} /> : <Spinner label="Loading settings" />}
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-10">
      <h1 className="text-3xl font-bold tracking-tight">Settings</h1>
      {error && <ErrorPanel error={error} onAction={() => setError(null)} />}

      <Section title="Picking clips" description="Free mode works offline and costs nothing. AI mode uses Claude to judge which moments are interesting.">
        <Segmented
          label="How to pick clips"
          value={s.picking_mode}
          options={[
            { value: "free", label: "Free (offline)" },
            { value: "ai", label: "AI (needs a key)" },
          ]}
          onChange={(picking_mode) => {
            if (picking_mode === "ai" && !s.ai_cost_confirmed) setConfirmAi(true);
            else void save({ picking_mode });
          }}
        />
        {s.picking_mode === "ai" && (
          <>
            <div>
              <p className="text-sm font-medium text-muted">Anthropic API key</p>
              {s.has_api_key ? (
                <div className="mt-2 flex flex-wrap items-center gap-3">
                  <span className="rounded-md bg-ok/10 px-3 py-2 text-sm text-ok">A key is saved {s.key_storage === "keychain" ? "in your system keychain" : "in a private file on this computer"}</span>
                  <Button size="sm" busy={keyBusy} onClick={testKey}>
                    Test key
                  </Button>
                  <Button size="sm" variant="quiet" onClick={async () => setS(await api.deleteKey())}>
                    Remove key
                  </Button>
                </div>
              ) : (
                <form
                  className="mt-2 flex flex-col gap-2 sm:flex-row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (key.trim()) void saveKey();
                  }}
                >
                  <label htmlFor="api-key" className="sr-only">
                    Anthropic API key
                  </label>
                  <input
                    id="api-key"
                    type="password"
                    autoComplete="off"
                    value={key}
                    onChange={(e) => setKey(e.target.value)}
                    placeholder="sk-ant-…"
                    className="min-w-0 flex-1 rounded-md border border-line bg-bay px-3 py-2.5"
                  />
                  <Button type="submit" variant="primary" busy={keyBusy} disabled={!key.trim()}>
                    Save and test
                  </Button>
                </form>
              )}
              {keyResult && (
                <p role="status" className={`mt-2 text-sm ${keyResult.ok ? "text-ok" : "text-danger"}`}>
                  {keyResult.message}
                </p>
              )}
              <p className="mt-2 text-sm text-muted">
                Get a key in the Claude Console at platform.claude.com. It's stored only on this computer and never shown again.
              </p>
            </div>
            <Segmented
              label="Model"
              value={s.ai_model}
              options={s.ai_models.map((m) => ({ value: String(m.key), label: `${m.label}` }))}
              onChange={(ai_model) => void save({ ai_model })}
            />
            <p className="text-sm text-muted">
              Cost per one-hour video, paid to Anthropic: {s.ai_models.map((m) => `${m.label} ${formatMoney(Number(m.per_hour))}`).join(" · ")}. These are
              estimates from Anthropic's prices on {s.ai_prices_checked} (
              {s.ai_models.map((m) => `${m.label} $${Number(m.input).toFixed(2)} in / $${Number(m.output).toFixed(2)} out`).join(", ")} per million tokens).
              After each video, ClipMaker shows what it actually cost.
            </p>
          </>
        )}
      </Section>

      <Dialog
        open={confirmAi}
        title="Turn on AI mode?"
        onClose={() => setConfirmAi(false)}
        actions={
          <>
            <Button onClick={() => setConfirmAi(false)}>Keep free mode</Button>
            <Button
              variant="primary"
              onClick={async () => {
                setConfirmAi(false);
                await save({ picking_mode: "ai", ai_cost_confirmed: true }, "AI mode is on");
              }}
            >
              Turn on AI mode
            </Button>
          </>
        }
      >
        <p>AI mode sends each video's transcript text (not the video or its sound) to Anthropic, and Anthropic charges your account for it.</p>
        <p className="mt-3">
          {(() => {
            const m = s.ai_models.find((x) => x.key === s.ai_model) ?? s.ai_models[0];
            return `With ${m.label}, a 10-minute video costs ${formatMoney(Number(m.per_10_min))} and a one-hour video ${formatMoney(Number(m.per_hour))}.`;
          })()}{" "}
          If anything goes wrong, ClipMaker uses free mode instead.
        </p>
      </Dialog>

      <Section title="Listening" description="How ClipMaker turns speech into words.">
        <Segmented
          label="Speech quality"
          value={s.speech_quality}
          options={s.speech_models.map((m) => ({
            value: String(m.key),
            label: `${m.label}${m.ready ? "" : ` (${m.size_mb} MB download)`}`,
          }))}
          onChange={(speech_quality) => void save({ speech_quality: speech_quality as SettingsUpdate["speech_quality"] }, "Saved. A new model downloads the next time it's needed.")}
        />
        <label className="block">
          <span className="mb-2 block text-sm font-medium text-muted">Language of the videos</span>
          <select value={s.language} onChange={(e) => void save({ language: e.target.value })} className="w-full rounded-md border border-line bg-bay px-3 py-2.5 sm:w-80">
            {LANGUAGES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </Section>

      <Section title="Video">
        <Segmented
          label="Download quality"
          value={s.video_quality}
          options={[
            { value: "1080", label: "Up to 1080p" },
            { value: "2160", label: "Up to 4K (bigger, slower)" },
          ]}
          onChange={(video_quality) => void save({ video_quality })}
        />
        <label className="flex items-center gap-3">
          <input type="checkbox" className="h-5 w-5" checked={s.hardware_encoder} onChange={(e) => void save({ hardware_encoder: e.target.checked })} />
          <span>Use the graphics chip to make clips faster when it works</span>
        </label>
      </Section>

      <Section title="Default options" description="Used for new videos. The Home screen remembers your last choices too.">
        <OptionsRow value={{ ...DEFAULT_OPTIONS, ...s.default_options }} startOpen onChange={(o: ClipOptions) => void save({ default_options: o })} />
      </Section>

      <Section title="Storage">
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            void save({ projects_dir: folder }, "Saved. New videos will be stored there.");
          }}
        >
          <label htmlFor="folder" className="block text-sm font-medium text-muted">
            Where new videos and clips are stored
          </label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input id="folder" value={folder} onChange={(e) => setFolder(e.target.value)} className="min-w-0 flex-1 rounded-md border border-line bg-bay px-3 py-2.5 font-mono text-sm" />
            <Button type="submit" disabled={folder === s.projects_dir}>
              Save
            </Button>
            <Button onClick={() => api.openFolder("projects").then((r) => toast(r.ok ? "Opened" : r.message))}>Open folder</Button>
          </div>
        </form>
        <label className="block">
          <span className="mb-2 block text-sm font-medium text-muted">Keep original videos</span>
          <select
            value={s.keep_originals_days}
            onChange={(e) => void save({ keep_originals_days: Number(e.target.value) }, Number(e.target.value) ? "Saved. Older originals are deleted now and then once an hour." : "Saved. Originals are kept.")}
            className="w-full rounded-md border border-line bg-bay px-3 py-2.5 sm:w-80"
          >
            <option value={0}>Forever</option>
            <option value={7}>For 7 days after the clips are made or edited</option>
            <option value={30}>For 30 days after the clips are made or edited</option>
          </select>
        </label>
        <p className="text-sm text-muted">
          Clips are always kept. Without the original video you can still play and download clips, but not edit them. See disk use in the{" "}
          <Link href="/library" className="underline">
            Library
          </Link>
          .
        </p>
      </Section>

      <Section title="Appearance" description="Dark is easier on the eyes when you edit for a long time. System follows your computer.">
        <Segmented<ThemeChoice>
          label="Theme"
          value={theme}
          onChange={setThemeChoice}
          options={[
            { value: "system", label: "System" },
            { value: "dark", label: "Dark" },
            { value: "light", label: "Light" },
          ]}
        />
      </Section>

      <Section title="Help">
        <div className="flex flex-wrap gap-3">
          <Link href="/settings/check" className="inline-flex items-center rounded-md bg-amber-fill px-4 py-2.5 font-semibold text-amber-ink hover:bg-amber-fill-pressed">
            Check my setup
          </Link>
          <Button
            busy={updating}
            onClick={async () => {
              setUpdating(true);
              try {
                const r = await api.updateDownloader();
                toast(r.message);
              } catch (e) {
                setError(toFriendly(e));
              } finally {
                setUpdating(false);
              }
            }}
          >
            Update downloader
          </Button>
          <Button onClick={() => api.openFolder("logs").then((r) => toast(r.ok ? "Opened the logs folder" : r.message))}>Open logs folder</Button>
        </div>
        <label className="flex items-center gap-3">
          <input
            type="checkbox"
            className="h-5 w-5"
            checked={s.notify_when_done}
            onChange={async (e) => {
              const on = e.target.checked;
              if (on && "Notification" in window && Notification.permission === "default") await Notification.requestPermission();
              void save({ notify_when_done: on });
            }}
          />
          <span>Show a notification when clips are ready</span>
        </label>
      </Section>

      <Section title="Privacy">
        <p>
          Everything stays on this computer. ClipMaker only connects to the internet to download the videos you paste, to download its tools and
          listening model the first time, to update the downloader when you ask, and, only in AI mode, to send the video's transcript text (not the
          video) to Anthropic. There is no tracking or analytics.
        </p>
        <p className="text-sm text-muted">Your data folder: <span className="break-all font-mono">{s.data_dir}</span></p>
      </Section>
    </div>
  );
}
