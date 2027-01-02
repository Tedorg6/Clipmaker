// The Post panel (brief section 8): a tab per platform with the exact file that will be posted, its settings, the
// disclosure questions, pre-flight with Fix buttons, Post now (or TikTok's manual post helper) and the export pack.
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle, ArrowLeft, CalendarDays, CalendarPlus, Check, CircleAlert, Clock, Copy, Download, ExternalLink, Info, Loader2, PackageOpen, RefreshCw,
  Send, SkipForward, Square, ThumbsUp, Wrench,
} from "lucide-react";
import {
  api, ApiError, toFriendly, type ClipOut, type FriendlyError, type PackOut, type PanelOut, type PlatformId, type PostCheck, type PostOptionsIn,
  type PostOut,
} from "../api/client";
import { PostTextPanel } from "../components/PostText";
import { RIGHTS_WORDS } from "../components/Rights";
import { AnchorButton, Button, Dialog, EmptyState, ErrorPanel, Field, Input, LinkButton, Notice, ProgressBar, Segmented, Select, Slider, Spinner, Tabs, TabPanel, Toggle, toast } from "../ui";
import { formatDate } from "../format";
import { PlanTimeDialog, refusal } from "../components/PlanParts";

const PLATFORMS: { id: PlatformId; label: string }[] = [
  { id: "youtube", label: "YouTube" },
  { id: "instagram", label: "Instagram" },
  { id: "facebook", label: "Facebook Page" },
  { id: "tiktok", label: "TikTok" },
];
const NAME: Record<PlatformId, string> = { youtube: "YouTube", instagram: "Instagram", facebook: "Facebook", tiktok: "TikTok" };

const OUT_THERE = new Set<PostOut["state"]>(["posted", "uploaded_private", "scheduled", "sent_to_drafts", "posted_manual"]);
const IN_FLIGHT = new Set<PostOut["state"]>(["queued", "publishing", "processing", "unknown"]);

const STATE_WORDS: Record<PostOut["state"], string> = {
  draft: "Not posted",
  queued: "Waiting to be sent",
  publishing: "Sending",
  processing: "Processing",
  unknown: "Checking",
  posted: "Posted",
  uploaded_private: "Uploaded, not public yet",
  scheduled: "Scheduled",
  sent_to_drafts: "In drafts",
  posted_manual: "Posted by you",
  failed: "Not posted",
  cancelled: "Not posted",
  planned: "Planned",
  skipped: "Not posted",
};

const CHECK_ICON: Record<PostCheck["state"], { icon: typeof Check; tone: string; word: string }> = {
  ok: { icon: Check, tone: "text-ok", word: "Passed" },
  warn: { icon: AlertTriangle, tone: "text-amber", word: "Warning" },
  fail: { icon: CircleAlert, tone: "text-danger", word: "Problem" },
  info: { icon: Info, tone: "text-muted", word: "Note" },
  wait: { icon: Loader2, tone: "text-muted animate-spin motion-reduce:animate-none", word: "Working" },
};

async function copyText(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast(`Copied the ${what}.`);
  } catch {
    toast("Couldn't copy. Select the text and copy it instead.");
  }
}

export default function PostScreen({ clipId, initial }: { clipId: number; initial?: PlatformId }) {
  const [clip, setClip] = useState<ClipOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [tab, setTab] = useState<PlatformId>(() => initial ?? ((localStorage.getItem("clipmaker.postTab") as PlatformId) || "youtube"));
  const [states, setStates] = useState<Partial<Record<PlatformId, PostOut["state"]>>>({});

  const [gone, setGone] = useState(false);
  useEffect(() => {
    api.clip(clipId).then(setClip, (e) => (e instanceof ApiError && e.status === 404 ? setGone(true) : setError(toFriendly(e))));
  }, [clipId]);
  const loadStates = useCallback(() => {
    api.clipPosts(clipId).then(
      (r) => setStates(Object.fromEntries(r.posts.map((p) => [p.platform, p.state]))),
      () => undefined,
    );
  }, [clipId]);
  useEffect(loadStates, [loadStates]);
  useEffect(() => localStorage.setItem("clipmaker.postTab", tab), [tab]);

  if (gone)
    return (
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <EmptyState page title="This clip doesn't exist anymore." action={<LinkButton href="/library">Go to the library</LinkButton>}>
          It may have been deleted.
        </EmptyState>
      </div>
    );
  if (error)
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <h1 className="font-display mb-6 text-2xl font-semibold sm:text-3xl">Post a clip</h1>
        <ErrorPanel error={error} />
      </div>
    );
  if (!clip) return <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6"><Spinner label="Loading" /></div>;
  const title = clip.title || `Clip ${clip.rank}`;
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <LinkButton href={`/project/${clip.project_id}`} variant="quiet" size="sm" icon={ArrowLeft}>
        Back to the clips
      </LinkButton>
      <h1 className="font-display mt-3 line-clamp-2 text-2xl font-semibold sm:text-3xl">Post “{title}”</h1>
      <Tabs
        label="Where to post"
        idPrefix="post"
        className="mt-6 overflow-x-auto"
        value={tab}
        onChange={setTab}
        tabs={PLATFORMS.map((p) => ({
          id: p.id,
          label: states[p.id] && states[p.id] !== "draft" ? `${p.label} · ${STATE_WORDS[states[p.id]!]}` : p.label,
        }))}
      />
      {PLATFORMS.map((p) => (
        <TabPanel key={p.id} id={p.id} idPrefix="post" value={tab} className="pt-6 focus-visible:outline-none">
          <PlatformTab clip={clip} pid={p.id} onState={loadStates} />
        </TabPanel>
      ))}
    </div>
  );
}

function PlatformTab({ clip, pid, onState }: { clip: ClipOut; pid: PlatformId; onState: () => void }) {
  const [panel, setPanel] = useState<PanelOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [manual, setManual] = useState(false);
  const [pack, setPack] = useState<PackOut | null>(null);
  const [textKey, setTextKey] = useState(0);
  const [planning, setPlanning] = useState<"add" | "move" | null>(null);
  const lastState = useRef<string | null>(null);
  const refreshTimer = useRef<number | null>(null);

  const load = useCallback(async () => {
    try {
      const p = await api.postPanel(clip.id, pid);
      setPanel(p);
      setError(null);
      if (lastState.current !== p.post.state) {
        lastState.current = p.post.state;
        onState();
      }
    } catch (e) {
      setError(toFriendly(e));
    }
  }, [clip.id, pid, onState]);
  useEffect(() => {
    void load();
  }, [load]);

  // Keep it current while the file is made or checked, and while the post is on its way.
  const state = panel?.post.state;
  const live = !!panel && (panel.waiting || (state !== undefined && IN_FLIGHT.has(state)));
  useEffect(() => {
    if (!live) return;
    const t = window.setInterval(() => void load(), state === "unknown" ? 5000 : 1500);
    return () => window.clearInterval(t);
  }, [live, state, load]);

  const apply = async (what: string, call: () => Promise<PanelOut>) => {
    setBusy(what);
    try {
      setPanel(await call());
      setError(null);
    } catch (e) {
      const f = toFriendly(e);
      toast(f.message || f.title);
      void load();
    } finally {
      setBusy(null);
    }
  };
  const options = (body: PostOptionsIn) => {
    if (!panel) return;
    const { clear_cover, ...shown } = body;
    setPanel({ ...panel, post: { ...panel.post, options: { ...panel.post.options, ...shown, ...(clear_cover ? { cover_at: null, cover_text: "" } : {}) } as PanelOut["post"]["options"] } });
    void apply("options", () => api.postOptions(panel.post.id, body));
  };
  const textSaved = () => {
    if (refreshTimer.current) window.clearTimeout(refreshTimer.current);
    refreshTimer.current = window.setTimeout(() => void load(), 700);
  };

  if (error && !panel) return <ErrorPanel error={error} onAction={() => void load()} />;
  if (!panel) return <Spinner label="Getting the file ready" />;
  const post = panel.post;
  const planned = post.state === "planned";
  const editable = post.state === "draft" || post.state === "failed" || planned;
  const planAct = async (what: string, call: () => Promise<{ note?: string }>) => {
    setBusy(what);
    try {
      const r = await call();
      if (r.note) toast(r.note);
      window.dispatchEvent(new Event("clipmaker:plan-changed"));
      await load();
    } catch (e) {
      toast(refusal(e));
    } finally {
      setBusy(null);
    }
  };
  const problems = panel.checks.filter((c) => c.state === "fail");

  const doPack = async () => {
    setBusy("pack");
    try {
      setPack(await api.makePack(post.id));
    } catch (e) {
      toast(toFriendly(e).message || toFriendly(e).title);
    } finally {
      setBusy(null);
    }
  };
  const copyCaption = async () => {
    const t = await api.postText(clip.id, pid);
    const tags = t.hashtags.map((h) => h.tag).join(" ");
    await copyText([t.caption.trim(), tags].filter(Boolean).join("\n\n"), "caption");
  };

  return (
    <div className="space-y-6">
      <Notice>
        {panel.reminder} {RIGHTS_WORDS[panel.rights]}{" "}
        {panel.rights !== "mine" && panel.rights !== "licensed" && (
          <a className="underline underline-offset-2" href={`/project/${panel.project_id}`}>Say who owns it on the video's page.</a>
        )}
      </Notice>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
        <div className="space-y-5">
          <FilePreview panel={panel} shape={clip.shape} />
          <section aria-labelledby={`send-${pid}`} className="space-y-3 rounded-lg bg-panel p-4">
            <h2 id={`send-${pid}`} className="text-lg font-semibold">{!editable ? "Keep a copy" : panel.route.how === "manual" ? "Post it yourself" : "Send it"}</h2>
            {editable && panel.route.how === "auto" && (
              <div className="flex flex-wrap items-center gap-3">
                <Button variant={planned ? "secondary" : "primary"} icon={Send} disabled={!panel.ready || busy !== null} onClick={() => setConfirm(true)}>
                  {post.state === "failed" ? "Try again" : planned ? "Post now instead" : "Post now"}
                </Button>
                {!planned && (
                  <Button icon={CalendarPlus} disabled={busy !== null} onClick={() => setPlanning("add")}>Add to plan</Button>
                )}
              </div>
            )}
            {editable && !planned && panel.route.how === "manual" && (
              <Button icon={CalendarPlus} disabled={busy !== null} onClick={() => setPlanning("add")}>Add to plan</Button>
            )}
            {editable && panel.route.how !== "off" && !panel.ready && (
              <div className="text-sm text-muted" aria-live="polite">
                {panel.waiting ? (
                  "Checking…"
                ) : (
                  <>
                    <p>{problems.length} thing{problems.length === 1 ? "" : "s"} to sort out first:</p>
                    <ul className="mt-1 space-y-0.5">
                      {problems.map((c) => (
                        <li key={c.id}>
                          <button type="button" className="font-semibold text-paper underline underline-offset-2" onClick={() => {
                            const el = document.getElementById(`check-${pid}-${c.id}`);
                            el?.scrollIntoView({ block: "center", behavior: "smooth" });
                            el?.focus({ preventScroll: true });
                          }}>
                            {c.label}
                          </button>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            )}
            {editable && panel.route.how === "manual" && (
              <ManualSteps panel={panel} onPack={() => void doPack()} packing={busy === "pack"} pack={pack} onCopy={() => void copyCaption()}
                onDone={() => setManual(true)} />
            )}
            {panel.route.how !== "manual" && (
              <div className="space-y-1.5">
                <Button icon={PackageOpen} busy={busy === "pack"} disabled={panel.file.status !== "ready"} onClick={() => void doPack()}>
                  Export pack
                </Button>
                <p className="text-sm text-muted">The video, cover, caption and captions file in one folder, to upload yourself.</p>
              </div>
            )}
            {pack && panel.route.how !== "manual" && <PackReady pack={pack} />}
          </section>
          {editable && pid !== "facebook" && <CoverPicker panel={panel} pid={pid} busy={busy === "options"} onChange={options} />}
        </div>

        <div className="min-w-0 space-y-8">
          {planned && (
            <Planned post={post} busy={busy} manual={panel.route.how === "manual"}
              onApprove={() => void planAct("approve", () => api.approvePost(post.id))}
              onMove={() => setPlanning("move")}
              onSkip={() => void planAct("skip", () => api.skipPost(post.id))}
              onUnplan={() => void planAct("unplan", () => api.unplan(post.id))} />
          )}
          {!editable && <Status panel={panel} busy={busy} onStop={() => void apply("stop", () => api.stopPost(post.id))}
            onCheck={() => void apply("check", () => api.checkPostNow(post.id))}
            onNotThere={() => void apply("not-there", () => api.notThere(post.id))} />}
          {post.state === "failed" && (
            <div role="alert" className="rounded-lg border border-danger/50 bg-panel p-4 text-sm">
              <p className="font-semibold text-paper">Not posted.</p>
              <p className="mt-1 text-muted">{post.message}</p>
              {post.reconnect && <LinkButton className="mt-3" size="sm" href="/accounts">Reconnect on the Accounts page</LinkButton>}
            </div>
          )}

          <section aria-labelledby={`how-${pid}`} className="space-y-2">
            <h2 id={`how-${pid}`} className="text-lg font-semibold">How posting works here</h2>
            <p className="text-sm text-muted">{panel.route.words}</p>
            {panel.route.how === "off" && <LinkButton size="sm" variant="secondary" href="/accounts">Go to Accounts</LinkButton>}
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
              {panel.notes.map((n) => <li key={n}>{n}</li>)}
            </ul>
          </section>

          {editable && (
            <>
              <section aria-labelledby={`text-${pid}`} className="space-y-3">
                <h2 id={`text-${pid}`} className="text-lg font-semibold">Post text</h2>
                <PostTextPanel clipId={clip.id} platform={pid} onSaved={textSaved} refreshKey={textKey} />
              </section>

              <Settings panel={panel} pid={pid} onChange={options} />
              <Disclosures panel={panel} pid={pid} onChange={options} />
            </>
          )}

          {editable && <section aria-labelledby={`checks-${pid}`} className="space-y-3">
            <h2 id={`checks-${pid}`} className="text-lg font-semibold">Before it goes out</h2>
            <ul className="space-y-2.5">
              {panel.checks.map((c) => {
                const k = CHECK_ICON[c.state];
                return (
                  <li key={c.id} id={`check-${pid}-${c.id}`} tabIndex={-1} className="flex items-start gap-2.5 rounded-sm text-sm focus-visible:outline-none">
                    <k.icon aria-hidden size={16} className={`mt-0.5 shrink-0 ${k.tone}`} />
                    <span className="min-w-0 flex-1">
                      <span className="sr-only">{k.word}: </span>
                      <span className="font-semibold text-paper">{c.label}.</span> <span className="text-muted">{c.detail}</span>
                    </span>
                    {editable && c.fix && (c.state === "fail" || c.state === "warn") && (
                      <Button size="sm" variant="secondary" icon={Wrench} busy={busy === `fix-${c.fix}`}
                        aria-label={`${c.fix_label || "Fix"}: ${c.label}`}
                        onClick={() => void apply(`fix-${c.fix}`, async () => {
                          const p = await api.postFix(post.id, c.fix!);
                          setTextKey((k) => k + 1);
                          return p;
                        })}>
                        {c.fix_label || "Fix"}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>}

        </div>
      </div>

      <Dialog
        open={confirm}
        title={`Post to ${NAME[pid]} now?`}
        onClose={() => setConfirm(false)}
        actions={
          <>
            <Button onClick={() => setConfirm(false)}>Cancel</Button>
            <Button variant="primary" icon={Send} onClick={() => {
              setConfirm(false);
              void apply("post", () => api.postNow(post.id));
            }}>
              Post now
            </Button>
          </>
        }
      >
        <p className="text-sm text-muted">
          {pid === "youtube" ? `It goes up as ${post.options.privacy}` : "It goes out"}
          {panel.route.account ? ` on ${panel.route.account}` : ""}. ClipMaker sends it once and then checks it arrived; it never posts the same clip
          here twice.
        </p>
      </Dialog>
      {planning && (
        <PlanTimeDialog open onClose={() => setPlanning(null)} platform={pid} what={clip.title || `Clip ${clip.rank}`}
          clipId={planning === "add" ? clip.id : undefined} postId={planning === "move" ? post.id : undefined}
          day={planning === "move" ? post.planned_day || undefined : undefined} time={planning === "move" ? post.planned_time || undefined : undefined}
          onDone={(r) => {
            setPlanning(null);
            toast(`Planned for ${r.post.planned_words}.`);
            window.dispatchEvent(new Event("clipmaker:plan-changed"));
            void load();
          }} />
      )}
      <ManualDoneDialog open={manual} onClose={() => setManual(false)} onDone={(url) => {
        setManual(false);
        void apply("manual", () => api.manualDone(post.id, url));
      }} />
    </div>
  );
}

function FilePreview({ panel, shape }: { panel: PanelOut; shape: ClipOut["shape"] }) {
  const [guides, setGuides] = useState(true);
  const f = panel.file;
  const s = panel.safe_area;
  const aspect = shape === "1:1" ? "aspect-square" : shape === "16:9" ? "aspect-video" : shape === "4:5" ? "aspect-[4/5]" : "aspect-[9/16]";
  return (
    <div className="space-y-2">
      <div className={`relative w-full overflow-hidden rounded-lg bg-black ${aspect}`}>
        {f.status === "ready" && f.url ? (
          <>
            <video src={f.url} poster={f.poster_url ?? undefined} controls playsInline className="h-full w-full object-contain" aria-label="The file that will be posted" />
            {guides && (
              <div
                aria-hidden
                data-testid="safe-area"
                className="pointer-events-none absolute rounded-sm border-2 border-dashed border-white/90 shadow-[0_0_0_9999px_rgba(0,0,0,0.5)]"
                style={{ top: `${s.top * 100}%`, bottom: `${s.bottom * 100}%`, left: `${s.left * 100}%`, right: `${s.right * 100}%` }}
              />
            )}
          </>
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
            {f.status === "failed" ? (
              <p className="text-sm text-danger">{f.error}</p>
            ) : (
              <>
                <p className="text-sm text-muted">{f.status === "fixing" ? "Fixing the file…" : "Making the file…"}</p>
                <div className="w-full max-w-48"><ProgressBar value={f.progress} label={f.status === "fixing" ? "Fixing" : "Making the file"} size="sm" /></div>
              </>
            )}
          </div>
        )}
      </div>
      <Toggle label="Show where the platform's buttons go" checked={guides} onChange={setGuides}
        hint="Keep captions and faces inside the dashed box; the platform draws its name, caption and buttons in the darker edges." />
      {f.status === "ready" && (
        <p className="text-sm text-muted">
          {f.same_as_download ? "The same file as your download." : panel.post.options.fixes.length ? "Encoded again to fix what pre-flight found." : panel.post.platform === "tiktok" ? "Made for TikTok, without your logo (TikTok asks apps not to add one)." : `Made for ${NAME[panel.post.platform]}, with your logo and language settings for it.`}
        </p>
      )}
    </div>
  );
}

function CoverPicker({ panel, pid, busy, onChange }: { panel: PanelOut; pid: PlatformId; busy: boolean; onChange: (b: PostOptionsIn) => void }) {
  const o = panel.post.options;
  const [at, setAt] = useState(o.cover_at ?? 0);
  const [text, setText] = useState(o.cover_text);
  const [length, setLength] = useState(0);
  useEffect(() => {
    if (!panel.file.url) return;
    const v = document.createElement("video");
    v.preload = "metadata";
    v.src = panel.file.url;
    v.onloadedmetadata = () => setLength(Number.isFinite(v.duration) ? v.duration : 0);
  }, [panel.file.url]);
  const textOk = pid === "youtube" || pid === "tiktok";
  return (
    <section aria-labelledby={`cover-${pid}`} className="space-y-3">
      <h2 id={`cover-${pid}`} className="text-lg font-semibold">Cover</h2>
      {panel.cover.status === "ready" && panel.cover.url && (
        <img src={panel.cover.url} alt="The cover picture" className="w-32 rounded-md border border-line" />
      )}
      {panel.cover.status === "making" && <p className="text-sm text-muted">Making the cover…</p>}
      {length > 0 && (
        <Slider label="Cover frame" min={0} max={Math.max(0.1, Math.floor(length * 10) / 10)} step={0.1} value={at} onChange={setAt}
          format={(v) => `${v.toFixed(1)} s`} onCommit={(v) => onChange({ cover_at: v })} disabled={busy} />
      )}
      {textOk ? (
        <Field label="Words on the cover (optional)">
          {(p) => <Input {...p} value={text} maxLength={120} onChange={(e) => setText(e.target.value)} onBlur={() => text !== o.cover_text && onChange({ cover_text: text })} />}
        </Field>
      ) : (
        <p className="text-sm text-muted">{NAME[pid]} covers come from a frame of the video; words can't be added by an app.</p>
      )}
      {(o.cover_at !== null || o.cover_text) && (
        <Button size="sm" variant="quiet" onClick={() => { setAt(0); setText(""); onChange({ clear_cover: true }); }}>Let the platform choose</Button>
      )}
    </section>
  );
}

function Settings({ panel, pid, onChange }: { panel: PanelOut; pid: PlatformId; onChange: (b: PostOptionsIn) => void }) {
  const o = panel.post.options;
  const [lists, setLists] = useState<{ id: string; name: string }[] | null>(null);
  useEffect(() => {
    if (pid === "youtube" && panel.can_playlist) api.youtubePlaylists().then(setLists, () => setLists([]));
  }, [pid, panel.can_playlist]);
  if (pid === "facebook" || pid === "tiktok") return null;
  return (
    <section aria-labelledby={`settings-${pid}`} className="space-y-4">
      <h2 id={`settings-${pid}`} className="text-lg font-semibold">Settings</h2>
      {pid === "youtube" && (
        <>
          <Segmented label="Who can watch" value={o.privacy} onChange={(v) => onChange({ privacy: v })}
            options={[{ value: "public", label: "Everyone" }, { value: "unlisted", label: "People with the link" }, { value: "private", label: "Only me" }]} />
          {panel.can_playlist ? (
            <Field label="Playlist">
              {(p) => (
                <Select {...p} value={o.playlist ?? ""} onChange={(e) => onChange({ playlist: e.target.value })}>
                  <option value="">None</option>
                  {(lists ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                </Select>
              )}
            </Field>
          ) : (
            <p className="text-sm text-muted">To add Shorts to a playlist, add them in YouTube Studio (it needs a wider permission than ClipMaker asks for).</p>
          )}
        </>
      )}
      {pid === "instagram" && (
        <>
          <Toggle label="Also show it in the main feed" checked={o.share_to_feed} onChange={(v) => onChange({ share_to_feed: v })}
            hint="Off: it shows only in the Reels tab." />
          <Toggle label="Allow comments" checked={o.comments} onChange={(v) => onChange({ comments: v })}
            hint="Turned off just after posting, if your token allows managing comments." />
        </>
      )}
    </section>
  );
}

function Disclosures({ panel, pid, onChange }: { panel: PanelOut; pid: PlatformId; onChange: (b: PostOptionsIn) => void }) {
  const o = panel.post.options;
  const answers = o.disclosures as Record<string, boolean>;
  return (
    <section aria-labelledby={`disclose-${pid}`} className="space-y-4">
      <div>
        <h2 id={`disclose-${pid}`} className="text-lg font-semibold">Disclosures</h2>
        <p className="mt-1 text-sm text-muted">ClipMaker never guesses these. They start at No; switch on any that apply to this post.</p>
      </div>
      {panel.questions.map((q) => (
        <Toggle key={q.id} label={q.label} checked={!!answers[q.id]} onChange={(v) => onChange({ disclosures: { ...answers, [q.id]: v } })} />
      ))}
      {!panel.disclosures_asked_before && (
        <label className="flex items-start gap-2.5 text-sm">
          <input type="checkbox" className="mt-0.5 h-4 w-4 accent-[var(--amber)]" checked={o.disclosures_confirmed}
            onChange={(e) => onChange({ disclosures_confirmed: e.target.checked })} />
          <span>These answers are right. <span className="text-muted">(Asked the first time you post to {NAME[pid]}.)</span></span>
        </label>
      )}
    </section>
  );
}

function Planned({ post, busy, manual, onApprove, onMove, onSkip, onUnplan }: {
  post: PostOut; busy: string | null; manual: boolean; onApprove: () => void; onMove: () => void; onSkip: () => void; onUnplan: () => void;
}) {
  return (
    <div role="status" className={`rounded-lg border p-4 ${post.needs_ok ? "border-amber/60" : "border-line"} bg-panel`}>
      <p className="flex items-center gap-2 font-semibold text-paper">
        <CalendarDays aria-hidden size={18} className="text-muted" />
        Planned for {post.planned_words}
        {!manual && <span className="font-normal text-muted">· {post.approved ? "approved" : post.needs_ok ? "waiting for your OK" : "asks for your OK 30 minutes before"}</span>}
      </p>
      <p className="mt-1 text-sm text-muted">{post.at_its_time}</p>
      {post.plan_note && <p className="mt-1 text-sm text-muted">{post.plan_note}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        {!manual && !post.approved && <Button size="sm" variant="primary" icon={ThumbsUp} busy={busy === "approve"} onClick={onApprove}>Approve</Button>}
        <Button size="sm" icon={CalendarPlus} onClick={onMove}>Change the time</Button>
        {!manual && <Button size="sm" icon={SkipForward} busy={busy === "skip"} onClick={onSkip}>Skip</Button>}
        <Button size="sm" variant="quiet" busy={busy === "unplan"} onClick={onUnplan}>Remove from the plan</Button>
        <LinkButton size="sm" variant="quiet" href="/plan">Open the plan</LinkButton>
      </div>
    </div>
  );
}

function Status({ panel, busy, onStop, onCheck, onNotThere }: {
  panel: PanelOut; busy: string | null; onStop: () => void; onCheck: () => void; onNotThere: () => void;
}) {
  const p = panel.post;
  const out = OUT_THERE.has(p.state);
  return (
    <div role="status" className={`rounded-lg border p-4 ${out ? "border-ok/60" : "border-line"} bg-panel`}>
      <p className="flex items-center gap-2 font-semibold text-paper">
        {out ? <Check aria-hidden size={18} className="text-ok" /> : <Clock aria-hidden size={18} className="text-muted" />}
        {STATE_WORDS[p.state]}
        {p.posted_at && out && <span className="font-normal text-muted">· {formatDate(p.posted_at)}</span>}
      </p>
      {p.message && <p className="mt-1 text-sm text-muted">{p.message}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        {p.remote_url && (
          <AnchorButton size="sm" href={p.remote_url} target="_blank" rel="noopener noreferrer" icon={ExternalLink}>
            Open on {NAME[p.platform]}
          </AnchorButton>
        )}
        {p.can_stop && <Button size="sm" icon={Square} busy={busy === "stop"} onClick={onStop}>Stop</Button>}
        {p.state === "unknown" && <Button size="sm" icon={RefreshCw} busy={busy === "check"} onClick={onCheck}>Check again</Button>}
        {p.can_say_not_there && (
          <Button size="sm" variant="quiet" busy={busy === "not-there"} onClick={onNotThere}>I looked: it isn't there</Button>
        )}
      </div>
    </div>
  );
}

function ManualSteps({ panel, onPack, packing, pack, onCopy, onDone }: {
  panel: PanelOut; onPack: () => void; packing: boolean; pack: PackOut | null; onCopy: () => void; onDone: () => void;
}) {
  const ready = panel.file.status === "ready";
  return (
    <ol className="space-y-4">
      <li className="space-y-2">
        <p className="text-sm font-semibold">1. Get the video and its text</p>
        <div className="flex flex-wrap gap-2">
          <Button icon={PackageOpen} busy={packing} disabled={!ready} onClick={onPack}>Export pack</Button>
          <Button icon={Copy} onClick={onCopy}>Copy caption and hashtags</Button>
        </div>
        {pack && <PackReady pack={pack} />}
      </li>
      <li className="space-y-2">
        <p className="text-sm font-semibold">2. Upload it on TikTok</p>
        <AnchorButton href={panel.upload_page ?? "https://www.tiktok.com/tiktokstudio/upload"} target="_blank" rel="noopener noreferrer" icon={ExternalLink}>
          Open TikTok's upload page
        </AnchorButton>
        <p className="text-sm text-muted">Paste the caption and answer TikTok's own questions there.</p>
      </li>
      <li className="space-y-2">
        <p className="text-sm font-semibold">3. Tell ClipMaker</p>
        <Button variant="primary" icon={Check} disabled={!panel.ready} onClick={onDone}>I posted it</Button>
      </li>
    </ol>
  );
}

function PackReady({ pack }: { pack: PackOut }) {
  return (
    <div className="rounded-md bg-panel-2 p-3 text-sm">
      <p className="text-muted">Saved in <span className="break-all font-mono text-paper">{pack.folder}</span></p>
      <AnchorButton className="mt-2" size="sm" href={pack.zip_url} icon={Download} download>Download as .zip</AnchorButton>
    </div>
  );
}

function ManualDoneDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (url: string | null) => void }) {
  const [url, setUrl] = useState("");
  const bad = url.trim() !== "" && !url.trim().startsWith("https://");
  return (
    <Dialog
      open={open}
      title="Posted on TikTok?"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Not yet</Button>
          <Button variant="primary" icon={Check} disabled={bad} onClick={() => onDone(url.trim() || null)}>Yes, I posted it</Button>
        </>
      }
    >
      <p className="text-sm text-muted">ClipMaker marks it as posted, so it's never posted there twice.</p>
      <div className="mt-4">
        <Field label="Link to the post (optional)" error={bad ? "The link should start with https://" : undefined}>
          {(p) => <Input {...p} value={url} placeholder="https://www.tiktok.com/@you/video/…" onChange={(e) => setUrl(e.target.value)} />}
        </Field>
      </div>
    </Dialog>
  );
}
