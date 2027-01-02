import { useEffect, useState, type ReactNode } from "react";
import { api, toFriendly, type AboutOut, type ClipOptions, type FriendlyError, type SettingsOut, type SettingsUpdate } from "../api/client";
import OptionsRow, { DEFAULT_OPTIONS } from "../components/OptionsRow";
import { BrandKitSettings } from "../components/BrandKit";
import { WatermarkSettings } from "../components/WatermarkSettings";
import { SpeedCheck } from "../components/SpeedCheck";
import { Check, FolderOpen, RefreshCw, Stethoscope } from "lucide-react";
import { Button, Dialog, ErrorPanel, Field, Input, LinkButton, Segmented, Select, Spinner, Toggle, toast } from "../ui";
import { formatMoney } from "../format";
import { Link } from "../router";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "../theme";
import { setWheelSound, tick, wheelSoundOn } from "../wheel/tick";
import { useDesktop } from "../desktop";
import { DataFolder, StartAtLogin, Updates } from "../components/DesktopSettings";
import { BringOver, useBringOver } from "../components/BringOver";
import WatchFolderSettings from "../components/WatchFolderSettings";
import AiBudget from "../components/AiBudget";
import PhoneSettings from "../components/PhoneSettings";
import LearningSettings from "../components/LearningSettings";
import CleanLanguageSettings from "../components/CleanLanguageSettings";
import { NicheSettings } from "../components/NicheSettings";

/** Bring-over in Settings: only while the desktop app has no projects of its own. */
function SettingsBringOver() {
  const [status, setStatus] = useBringOver();
  if (!status || !status.can_bring_over) return null;
  return <BringOver status={status} onChange={setStatus} />;
}

const LANGUAGES: [string, string][] = [
  ["auto", "Detect automatically"], ["en", "English"], ["es", "Spanish"], ["fr", "French"], ["de", "German"],
  ["it", "Italian"], ["pt", "Portuguese"], ["nl", "Dutch"], ["pl", "Polish"], ["tr", "Turkish"], ["ru", "Russian"],
  ["uk", "Ukrainian"], ["ar", "Arabic"], ["he", "Hebrew"], ["hi", "Hindi"], ["ja", "Japanese"], ["ko", "Korean"],
  ["zh", "Chinese"], ["id", "Indonesian"], ["vi", "Vietnamese"], ["th", "Thai"], ["sv", "Swedish"],
];

/** One group of settings: its name and what it's for on the left, the controls on the right. */
function Group({ title, children, description, id }: { title: string; description?: ReactNode; children: ReactNode; id?: string }) {
  const headingId = `${id ?? title.toLowerCase().replace(/\W+/g, "-")}-title`;
  return (
    <section id={id} aria-labelledby={headingId} className="scroll-mt-16 grid gap-x-10 gap-y-4 py-8 md:grid-cols-[16rem_minmax(0,1fr)]">
      <div>
        <h2 id={headingId} className="font-display text-xl font-semibold">
          {title}
        </h2>
        {description && <p className="mt-1.5 text-sm text-muted">{description}</p>}
      </div>
      <div className="min-w-0 space-y-6">{children}</div>
    </section>
  );
}

export default function Settings() {
  const theme = useThemeChoice();
  const [wheelSound, setWheelSoundState] = useState(wheelSoundOn);
  const [s, setS] = useState<SettingsOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [key, setKey] = useState("");
  const [keyBusy, setKeyBusy] = useState(false);
  const [keyResult, setKeyResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [folder, setFolder] = useState("");
  const [updating, setUpdating] = useState(false);
  const [confirmAi, setConfirmAi] = useState(false);
  const [about, setAbout] = useState<AboutOut | null>(null);
  const [desk, setDesk] = useDesktop();
  const isDesktop = Boolean(desk?.desktop);

  useEffect(() => {
    api
      .settings()
      .then((v) => {
        setS(v);
        setFolder(v.projects_dir);
      })
      .catch((e) => setError(toFriendly(e)));
    api.about().then(setAbout).catch(() => undefined);
  }, []);

  // A link to one group (like /settings#watch-folder from a notification) scrolls to it once the page is there.
  const loaded = s !== null;
  useEffect(() => {
    if (loaded && window.location.hash) document.getElementById(decodeURIComponent(window.location.hash.slice(1)))?.scrollIntoView();
  }, [loaded]);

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

  const aiModel = s.ai_models.find((x) => x.key === s.ai_model) ?? s.ai_models[0];

  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-semibold">Settings</h1>
      {error && (
        <div className="mt-6">
          <ErrorPanel error={error} onAction={() => setError(null)} />
        </div>
      )}

      <div className="mt-4 divide-y divide-line">
        <Group title="Picking clips" description="Free mode works offline and costs nothing. AI mode asks Claude which moments are interesting, for a small cost per video.">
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
                <p className="text-sm font-semibold">Anthropic API key</p>
                {s.has_api_key ? (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-2 text-sm text-ok">
                      <Check aria-hidden size={16} />A key is saved {s.key_storage === "keychain" ? "in your system keychain" : "in a private file on this computer"}
                    </span>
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
                    <Input id="api-key" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-ant-…" className="min-w-0 flex-1" />
                    <Button type="submit" variant="primary" busy={keyBusy} disabled={!key.trim()}>
                      Save and test
                    </Button>
                  </form>
                )}
                {keyResult && (
                  <p role="status" className={`mt-2 text-sm font-semibold ${keyResult.ok ? "text-ok" : "text-danger"}`}>
                    {keyResult.message}
                  </p>
                )}
                <p className="mt-2 text-sm text-muted">Get a key in the Claude Console at platform.claude.com. It's stored only on this computer and never shown again.</p>
              </div>
              <Segmented
                label="Model"
                value={s.ai_model}
                options={s.ai_models.map((m) => ({ value: String(m.key), label: `${m.label}` }))}
                onChange={(ai_model) => void save({ ai_model })}
              />
              <p className="text-sm text-muted">
                Cost per one-hour video, paid to Anthropic: {s.ai_models.map((m) => `${m.label} ${formatMoney(Number(m.per_hour))}`).join(" · ")}. Estimated from
                Anthropic's prices on {s.ai_prices_checked} (
                {s.ai_models.map((m) => `${m.label} $${Number(m.input).toFixed(2)} in / $${Number(m.output).toFixed(2)} out`).join(", ")} per million tokens). After
                each video, ClipMaker shows what it actually cost.
              </p>
              <AiBudget settings={s} onSaved={setS} />
            </>
          )}
        </Group>

        <Group title="New clips" description="Used for new videos. The start page also remembers the last choices you made there.">
          <OptionsRow value={{ ...DEFAULT_OPTIONS, ...s.default_options }} onChange={(o: ClipOptions) => void save({ default_options: o })} />
          <Toggle
            label="Start every new clip with a hook title"
            hint="Big words at the top for the first 3 seconds, taken from the clip's strongest line (or the AI's title for it in AI mode), so it only says what the clip says. Change or remove it in the editor."
            checked={s.hook_new_clips}
            onChange={(hook_new_clips) => void save({ hook_new_clips }, hook_new_clips ? "Saved. New clips will start with a hook title." : "Saved. New clips start without one.")}
          />
          <Toggle
            label="Tell the speakers apart"
            hint="Finds who is talking when, so the picture follows the person speaking, clips keep a question with its answer, and you can show only one person's clips. Needs a 31 MB download the first time; works offline after that."
            checked={s.find_speakers}
            onChange={(find_speakers) => void save({ find_speakers }, find_speakers ? "Saved. New videos will tell the speakers apart." : "Saved. New videos won't look for speakers.")}
          />
        </Group>

        <Group title="Clean language" description="Swear words from your list can stay, be muted or be bleeped, and be starred out in captions.">
          <CleanLanguageSettings />
        </Group>

        <Group title="What ClipMaker learns" description="Which clips you keep and which you drop, so the best ones for you come first. You can always see why a clip was picked.">
          <LearningSettings settings={s} save={save} />
        </Group>

        <Group
          id="niche"
          title="Your niche"
          description="What your videos are about, so Trends can show what's rising in your niche on YouTube. Searches use your own connected YouTube account."
        >
          <NicheSettings />
        </Group>

        <Group title="Listening" description="How ClipMaker turns speech into words. Better quality is slower and needs a bigger download the first time.">
          <Segmented
            label="Speech quality"
            value={s.speech_quality}
            options={s.speech_models.map((m) => ({
              value: String(m.key),
              label: `${m.label}${m.ready ? "" : ` (${m.size_mb} MB download)`}`,
            }))}
            onChange={(speech_quality) => void save({ speech_quality: speech_quality as SettingsUpdate["speech_quality"] }, "Saved. A new model downloads the next time it's needed.")}
          />
          <Field label="Language of the videos">
            {(p) => (
              <Select {...p} value={s.language} onChange={(e) => void save({ language: e.target.value })} className="sm:max-w-80">
                {LANGUAGES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </Group>

        <Group
          id="watch-folder"
          title="Watch folder"
          description="Put videos in a folder and ClipMaker makes them into clips by itself, one after another, whenever it's running."
        >
          <WatchFolderSettings />
        </Group>

        <Group
          id="phone"
          title="Use it from your phone"
          description="Open ClipMaker in your phone's browser at home: see results, make clips from a link, and do simple edits. Settings stay on this computer."
        >
          <PhoneSettings />
        </Group>

        <Group title="Brand kit" description="Your colors, fonts and logo. The editor offers them first in every color and font list, and templates, covers and Apply to all use them.">
          <BrandKitSettings />
        </Group>

        <Group title="Logo watermark" description="Your brand kit's logo on the clips you make, where you want it. ClipMaker never adds its own name or logo.">
          <WatermarkSettings />
        </Group>

        <Group title="Video" description="Bigger downloads look sharper on large screens but take longer to fetch and make.">
          <Segmented
            label="Download quality"
            value={s.video_quality}
            options={[
              { value: "1080", label: "Up to 1080p" },
              { value: "2160", label: "Up to 4K (bigger, slower)" },
            ]}
            onChange={(video_quality) => void save({ video_quality })}
          />
          <Toggle
            label="Use the graphics chip to make clips faster"
            hint="Only when it works on this computer. ClipMaker checks first and falls back by itself."
            checked={s.hardware_encoder}
            onChange={(hardware_encoder) => void save({ hardware_encoder })}
          />
        </Group>

        <Group title="Storage" description="Clips are always kept. Without the original video you can still play and download clips, but not edit them.">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void save({ projects_dir: folder }, "Saved. New videos will be stored there.");
            }}
          >
            <Field label="Where new videos and clips are stored">
              {(p) => (
                <div className="flex flex-col gap-2 sm:flex-row">
                  <Input {...p} value={folder} onChange={(e) => setFolder(e.target.value)} className="min-w-0 flex-1 text-sm" />
                  <Button type="submit" disabled={folder === s.projects_dir}>
                    Save
                  </Button>
                  <Button icon={FolderOpen} onClick={() => api.openFolder("projects").then((r) => toast(r.ok ? "Opened" : r.message))}>
                    Open folder
                  </Button>
                </div>
              )}
            </Field>
          </form>
          <Field label="Keep original videos" hint={<>Disk use is shown in the <Link href="/library" className="underline underline-offset-4">Library</Link>.</>}>
            {(p) => (
              <Select
                {...p}
                value={s.keep_originals_days}
                onChange={(e) =>
                  void save({ keep_originals_days: Number(e.target.value) }, Number(e.target.value) ? "Saved. Older originals are deleted now and then once an hour." : "Saved. Originals are kept.")
                }
                className="sm:max-w-96"
              >
                <option value={0}>Forever</option>
                <option value={7}>For 7 days after the clips are made or edited</option>
                <option value={30}>For 30 days after the clips are made or edited</option>
              </Select>
            )}
          </Field>
        </Group>

        {desk && isDesktop && (
          <Group title="Desktop app" description="Closing the window keeps ClipMaker running in the tray, so clips and exports carry on. Quit from the tray icon.">
            <StartAtLogin d={desk} onChange={setDesk} />
            <Updates d={desk} onChange={setDesk} />
            <DataFolder d={desk} onChange={setDesk} />
            <SettingsBringOver />
          </Group>
        )}

        <Group title="Appearance" description="Dark is easier on the eyes when you edit for a long time. System follows your computer.">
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
          <Toggle
            label={isDesktop ? "Show notifications" : "Show a notification when clips are ready"}
            hint={
              isDesktop
                ? "When clips are ready, an export finishes or something fails, while ClipMaker's window isn't in front. Click one to go there."
                : "Useful when ClipMaker works in the background while you do something else."
            }
            checked={s.notify_when_done}
            onChange={async (on) => {
              if (on && !isDesktop && "Notification" in window && Notification.permission === "default") await Notification.requestPermission();
              void save({ notify_when_done: on });
            }}
          />
          <Toggle
            label="Tick when the length wheel turns"
            hint="A quiet click for each length you pass. Phones also give a tiny buzz."
            checked={wheelSound}
            onChange={(on) => {
              setWheelSound(on);
              setWheelSoundState(on);
              if (on) tick();
            }}
          />
        </Group>

        <Group title="Help" description="If something doesn't work, the setup check finds the cause and can often fix it.">
          <div className="flex flex-wrap gap-2">
            <LinkButton href="/settings/check" icon={Stethoscope}>
              Check my setup
            </LinkButton>
            <Button
              busy={updating}
              icon={RefreshCw}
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
            <Button icon={FolderOpen} onClick={() => api.openFolder("logs").then((r) => toast(r.ok ? "Opened the logs folder" : r.message))}>
              Open logs folder
            </Button>
          </div>
        </Group>

        <Group title="Speed on this computer" description="Measured while you edit and export here. Nothing is sent anywhere.">
          <SpeedCheck />
        </Group>

        <Group title="Privacy">
          <p className="max-w-prose text-base">
            Everything stays on this computer. ClipMaker only connects to the internet to download the videos you paste, to download its tools, listening model and voice models the
            first time (and the offline translation models you choose), to update the downloader when you ask,{isDesktop && " to check GitHub for a new version of the app once a day,"} and, only in AI mode, to send the
            video's transcript text (not the video) to Anthropic. If you connect accounts on the Accounts screen, it talks to those platforms (YouTube, Instagram, Facebook, TikTok) through your own developer app, and
            their sign-ins stay in your system's keychain. With Trends set up, it searches YouTube for your niche keywords with your own account and reads the public titles
            and numbers of recent videos (never the videos themselves); the Trend briefing, only with your key, sends your niche keywords, language and region to Anthropic, which
            searches the web for you. There is no tracking or analytics, and what ClipMaker learns from the clips you keep never leaves this computer. If you turn on phone access, your phone reaches ClipMaker over your home network
            only; ClipMaker is never made reachable from outside your home.
          </p>
          <p className="text-sm text-muted">
            Your data folder: <span className="break-all">{s.data_dir}</span>
          </p>
        </Group>

        <Group title="About and licenses">
          <p className="text-base">
            ClipMaker <span className="tabular">{about?.version ?? ""}</span>
          </p>
          <p className="text-sm text-muted">Everything ClipMaker includes or downloads: fonts, emoji, icons, the face finder, the speech models, ffmpeg and the libraries it's built from, each with its license.</p>
          <div>
            <LinkButton size="sm" variant="secondary" href="/settings/about">
              See what's included
            </LinkButton>
          </div>
        </Group>
      </div>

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
          With {String(aiModel.label)}, a 10-minute video costs {formatMoney(Number(aiModel.per_10_min))} and a one-hour video {formatMoney(Number(aiModel.per_hour))}. If anything goes wrong,
          ClipMaker uses free mode instead.
        </p>
      </Dialog>

    </div>
  );
}
