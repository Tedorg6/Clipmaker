import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, CircleAlert, Copy, ExternalLink, Info, KeyRound, Link2, RefreshCw, Unplug } from "lucide-react";
import { api, toFriendly, type AccountCheck, type AccountOut, type AccountsOut, type FriendlyError, type PlatformId, type SignInOut } from "../api/client";
import { AnchorButton, Button, Dialog, ErrorPanel, Field, Input, Notice, Spinner, toast } from "../ui";
import { formatDate } from "../format";

/** Tells the top bar to check whether an account needs attention again. */
export function accountsChanged() {
  window.dispatchEvent(new Event("clipmaker:accounts-changed"));
}

const STATUS: Record<AccountOut["token"]["state"], { label: string; tone: string }> = {
  off: { label: "Not connected", tone: "border-line text-muted" },
  ok: { label: "Connected", tone: "border-ok/60 text-ok" },
  expiring: { label: "Ends soon", tone: "border-amber/70 text-amber" },
  reconnect: { label: "Reconnect", tone: "border-danger/60 text-danger" },
};

function StatusPill({ a }: { a: AccountOut }) {
  const s = STATUS[a.token.state];
  return <span className={`inline-flex shrink-0 items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${s.tone}`}>{s.label}</span>;
}

const CHECK_ICON: Record<AccountCheck["state"], { icon: typeof Check; tone: string; word: string }> = {
  ok: { icon: Check, tone: "text-ok", word: "Passed" },
  warn: { icon: AlertTriangle, tone: "text-amber", word: "Warning" },
  fail: { icon: CircleAlert, tone: "text-danger", word: "Problem" },
  info: { icon: Info, tone: "text-muted", word: "Note" },
};

function CheckList({ checks }: { checks: AccountCheck[] }) {
  return (
    <ul className="space-y-2">
      {checks.map((c) => {
        const k = CHECK_ICON[c.state];
        return (
          <li key={c.id} className="flex gap-2.5 text-sm">
            <k.icon aria-hidden size={16} className={`mt-0.5 shrink-0 ${k.tone}`} />
            <span>
              <span className="sr-only">{k.word}: </span>
              <span className="font-semibold text-paper">{c.label}.</span> <span className="text-muted">{c.detail}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function AccountCard({ a, onChange, onConnect, busy }: { a: AccountOut; onChange: (a: AccountOut) => void; onConnect: () => void; busy: boolean }) {
  const [testing, setTesting] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [trial, setTrial] = useState<"ask" | "sending" | null>(null);
  const [trialDone, setTrialDone] = useState<string | null>(null);
  const headingId = `account-${a.platform}`;

  const testUpload = async () => {
    setTrial("sending");
    setError(null);
    try {
      const out = await api.testUpload(a.platform);
      setTrialDone(out.message);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setTrial(null);
    }
  };

  const test = async () => {
    setTesting(true);
    setError(null);
    try {
      const out = await api.testAccount(a.platform);
      onChange(out.account);
      accountsChanged();
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setTesting(false);
    }
  };
  const disconnect = async () => {
    setLeaving(true);
    try {
      const out = await api.disconnectAccount(a.platform);
      onChange(out.account);
      setConfirm(false);
      toast(out.message);
      accountsChanged();
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setLeaving(false);
    }
  };

  const connected = a.status !== "off";
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-4 rounded-lg bg-panel p-5 sm:p-6">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id={headingId} className="font-display text-xl font-semibold">
            {a.name}
          </h2>
          {connected ? (
            <p className="mt-0.5 truncate text-base text-paper">
              {a.account_name} <span className="text-sm text-muted">· {a.account_type}</span>
            </p>
          ) : (
            <p className="mt-0.5 text-sm text-muted">{a.method === "paste" ? "Connects with a token you make in the platform's dashboard." : "Connects by signing in through your browser."}</p>
          )}
        </div>
        <StatusPill a={a} />
      </div>

      {connected && (
        <p className={`text-sm ${a.token.state === "reconnect" ? "font-semibold text-danger" : a.token.state === "expiring" ? "text-amber" : "text-muted"}`}>{a.token.text}</p>
      )}
      {a.autopilot_paused && connected && (
        <p className="text-sm text-muted">Autopilot is paused for {a.name} until you reconnect.</p>
      )}

      <div>
        <h3 className="text-sm font-semibold text-paper">What ClipMaker can do here</h3>
        <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-muted marker:text-line">
          {a.allowed.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
        {a.limits && <p className="mt-2 text-sm text-muted">{a.limits}</p>}
      </div>

      {connected && a.last_check && (
        <div>
          <h3 className="text-sm font-semibold text-paper">
            Last test <span className="font-normal text-muted">· {a.last_check_at ? formatDate(a.last_check_at) : ""}</span>
          </h3>
          <div className="mt-2">
            <CheckList checks={a.last_check} />
          </div>
        </div>
      )}

      {error && <ErrorPanel compact error={error} onAction={() => setError(null)} />}
      {trialDone && (
        <p role="status" className="flex gap-2 text-sm">
          <Check aria-hidden size={16} className="mt-0.5 shrink-0 text-ok" />
          <span>{trialDone}</span>
        </p>
      )}

      <div className="mt-auto flex flex-wrap gap-2 pt-1">
        {a.status === "off" && (
          <Button variant="primary" icon={Link2} onClick={onConnect} busy={busy}>
            Connect
          </Button>
        )}
        {a.status === "reconnect" && (
          <Button variant="primary" icon={RefreshCw} onClick={onConnect} busy={busy}>
            Reconnect
          </Button>
        )}
        {connected && (
          <>
            {a.status === "connected" && (
              <Button onClick={test} busy={testing}>
                Test connection
              </Button>
            )}
            {a.status === "connected" && a.platform !== "tiktok" && (
              <Button variant="quiet" onClick={() => setTrial("ask")} busy={trial === "sending"}>
                Try a test upload
              </Button>
            )}
            <Button variant="quiet" icon={Unplug} onClick={() => setConfirm(true)}>
              Disconnect
            </Button>
          </>
        )}
      </div>

      <Dialog
        open={confirm}
        title={`Disconnect ${a.name}?`}
        onClose={() => setConfirm(false)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setConfirm(false)}>
              Keep connected
            </Button>
            <Button variant="danger" busy={leaving} onClick={disconnect}>
              Disconnect
            </Button>
          </>
        }
      >
        <p>
          ClipMaker cancels its access at {a.name} where the platform allows that, and deletes the sign-in from this computer. Your app's details stay, so connecting again is quick.
        </p>
      </Dialog>
      <Dialog
        open={trial === "ask"}
        title={`Try a test upload to ${a.name}?`}
        onClose={() => setTrial(null)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setTrial(null)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => void testUpload()}>
              Upload the test video
            </Button>
          </>
        }
      >
        <p>{TRIAL_WORDS[a.platform]}</p>
        <p className="mt-3 text-sm text-muted">Use this once, to see that posting works before you post a real clip.</p>
      </Dialog>
    </section>
  );
}

const TRIAL_WORDS: Record<PlatformId, string> = {
  youtube: "ClipMaker makes a 3-second grey test video and uploads it to your channel as private: only you can see it. Delete it in YouTube Studio afterwards.",
  instagram: "ClipMaker makes a 3-second grey test video and uploads it to Instagram without publishing it. Nobody sees it, and Instagram throws it away after a day.",
  facebook: "ClipMaker makes a 3-second grey test video, uploads it to your Page without publishing it, then deletes it. Nobody sees it.",
  tiktok: "",
};

function CopyText({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <code className="rounded-md bg-bay px-2 py-1 font-mono text-sm text-paper">{text}</code>
      <Button
        size="sm"
        variant="quiet"
        icon={copied ? Check : Copy}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          } catch {
            setCopied(false);
          }
        }}
      >
        {copied ? "Copied" : "Copy"}
      </Button>
    </span>
  );
}

/** The setup guide (brief section 7.1): the platform's own steps with checkboxes, the app's details, then signing in
 * through the browser or pasting a token. Links go only to the platform's official developer sites. */
function ConnectGuide({ a, onClose, onChange }: { a: AccountOut; onClose: () => void; onChange: (a: AccountOut) => void }) {
  const [clientId, setClientId] = useState(a.client_id);
  const [secret, setSecret] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "signin" | "paste" | "page">("");
  const [error, setError] = useState<FriendlyError | null>(null);
  const [flow, setFlow] = useState<SignInOut | null>(null);
  const [pages, setPages] = useState<{ id: string; name: string }[]>([]);
  const [page, setPage] = useState("");
  const needsApp = Boolean(a.client_id_label || a.client_secret_label);
  const appReady = (!a.client_id_label || a.client_id) && (!a.client_secret_label || a.has_client_secret);
  const appChanged = clientId.trim() !== a.client_id || secret.trim() !== "";
  const closing = useRef(false);

  const done = (next: AccountOut, message: string) => {
    onChange(next);
    toast(message);
    accountsChanged();
    closing.current = true;
    onClose();
  };

  // While signing in, ask the server every second and a half whether the browser has come back.
  const waiting = flow?.status === "waiting" || flow?.status === "finishing";
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(async () => {
      try {
        const s = await api.signInStatus(a.platform);
        setFlow(s);
        if (s.status === "done") done(s.account, s.message || `${a.name} is connected.`);
      } catch {
        /* keep waiting; the next try may work */
      }
    }, 1500);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting, a.platform]);

  // Ticks show at once and are saved in the background.
  const [ticked, setTicked] = useState(() => new Set(a.steps.filter((s) => s.done).map((s) => s.id)));
  const toggleStep = async (id: string, on: boolean) => {
    const next = new Set(ticked);
    if (on) next.add(id);
    else next.delete(id);
    setTicked(next);
    try {
      onChange(await api.saveAccountSteps(a.platform, a.steps.filter((s) => next.has(s.id)).map((s) => s.id)));
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  const saveApp = async () => {
    setBusy("save");
    setError(null);
    try {
      const next = await api.saveAccountApp(a.platform, { client_id: clientId.trim(), client_secret: secret.trim() || null });
      setSecret("");
      onChange(next);
      return next;
    } catch (e) {
      setError(toFriendly(e));
      return null;
    } finally {
      setBusy("");
    }
  };

  const signIn = async () => {
    setError(null);
    if (appChanged && !(await saveApp())) return;
    setBusy("signin");
    try {
      const s = await api.startSignIn(a.platform);
      setFlow(s);
      // A new tab (the desktop app opens it in your browser). If it's blocked, the link below opens it.
      window.open(s.auth_url, "_blank", "noopener,noreferrer");
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy("");
    }
  };

  const paste = async () => {
    setError(null);
    if (needsApp && appChanged && !(await saveApp())) return;
    setBusy("paste");
    try {
      const out = await api.pasteAccountToken(a.platform, token.trim());
      setToken("");
      if (out.pages.length) {
        setPages(out.pages);
        setPage(out.pages[0].id);
        onChange(out.account);
      } else done(out.account, `Connected as ${out.account.account_name}.`);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy("");
    }
  };

  const choosePage = async () => {
    setBusy("page");
    setError(null);
    try {
      const next = await api.chooseFacebookPage(page);
      done(next, `Connected to ${next.account_name}.`);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy("");
    }
  };

  const close = () => {
    if (waiting && !closing.current) void api.cancelSignIn(a.platform).catch(() => undefined);
    onClose();
  };

  const isPattern = a.redirect_hint.startsWith("http");
  return (
    <Dialog
      open
      wide
      title={`${a.status === "reconnect" ? "Reconnect" : "Connect"} ${a.name}`}
      onClose={close}
      actions={
        <Button variant="quiet" onClick={close}>
          {waiting ? "Cancel" : "Close"}
        </Button>
      }
    >
      <div className="space-y-6 pb-2 text-paper">
        <div>
          <h3 className="text-base font-semibold">Set up your own app</h3>
          <p className="mt-1 text-sm text-muted">
            ClipMaker uses your own developer app at {a.console.label}, so only you decide what it may do. Tick each step as you go; your ticks are saved.
          </p>
          <ol className="mt-3 space-y-3">
            {a.steps.map((s, i) => (
              <li key={s.id} className="flex gap-3">
                <input
                  type="checkbox"
                  id={`step-${a.platform}-${s.id}`}
                  checked={ticked.has(s.id)}
                  onChange={(e) => void toggleStep(s.id, e.target.checked)}
                  className="mt-1 h-4 w-4 shrink-0 accent-amber-fill"
                />
                <div className="min-w-0 text-sm">
                  <label htmlFor={`step-${a.platform}-${s.id}`} className={ticked.has(s.id) ? "text-muted" : "text-paper"}>
                    <span className="font-semibold">{i + 1}.</span> {s.text}
                  </label>
                  {s.links.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                      {s.links.map((l) => (
                        <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-semibold text-paper underline underline-offset-2 hover:text-amber">
                          {l.label}
                          <ExternalLink aria-hidden size={13} />
                          <span className="sr-only">(opens the platform's site)</span>
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ol>
        </div>

        <div>
          <h3 className="text-base font-semibold">Redirect URI</h3>
          {isPattern ? (
            <div className="mt-1.5 space-y-1.5 text-sm text-muted">
              <p>Register exactly this in your app:</p>
              <CopyText text={a.redirect_hint} />
            </div>
          ) : (
            <p className="mt-1 text-sm text-muted">{a.redirect_hint}</p>
          )}
        </div>

        {needsApp && (
          <div className="space-y-3">
            <h3 className="text-base font-semibold">Your app's details</h3>
            {a.client_id_label && (
              <Field label={a.client_id_label}>
                {(p) => <Input {...p} value={clientId} autoComplete="off" spellCheck={false} onChange={(e) => setClientId(e.target.value)} />}
              </Field>
            )}
            {a.client_secret_label && (
              <Field label={a.client_secret_label} hint={a.has_client_secret ? "Saved in your system's keychain. Paste a new one only to replace it." : "Kept in your system's keychain, never shown again."}>
                {(p) => (
                  <Input {...p} type="password" value={secret} autoComplete="off" spellCheck={false} placeholder={a.has_client_secret ? "•••••••• (saved)" : ""} onChange={(e) => setSecret(e.target.value)} />
                )}
              </Field>
            )}
            {a.method === "paste" && appChanged && (
              <Button size="sm" busy={busy === "save"} onClick={() => void saveApp()}>
                Save app details
              </Button>
            )}
          </div>
        )}

        {a.method === "sign_in" ? (
          <div className="space-y-3">
            <h3 className="text-base font-semibold">Sign in</h3>
            {!waiting ? (
              <>
                <p className="text-sm text-muted">
                  Your browser opens {a.name}'s own sign-in page. After you allow access, it comes back to ClipMaker on this computer.
                </p>
                <Button variant="primary" icon={KeyRound} busy={busy === "signin" || busy === "save"} disabled={!appReady && !(clientId.trim() && (secret.trim() || a.has_client_secret))} onClick={signIn}>
                  Sign in with {a.name}
                </Button>
                {flow && (flow.status === "failed" || flow.status === "expired") && <p role="alert" className="text-sm font-semibold text-danger">{flow.message}</p>}
              </>
            ) : (
              <div role="status" className="space-y-3 rounded-md border border-line p-4">
                <p className="flex items-center gap-2 text-sm">
                  <Spinner small /> Waiting for you to finish signing in to {a.name} in your browser…
                </p>
                <AnchorButton size="sm" href={flow!.auth_url} target="_blank" rel="noopener noreferrer" icon={ExternalLink}>
                  Open the sign-in page again
                </AnchorButton>
              </div>
            )}
          </div>
        ) : pages.length ? (
          <fieldset className="space-y-3">
            <legend className="text-base font-semibold">Which Page should ClipMaker post to?</legend>
            {pages.map((p) => (
              <label key={p.id} className="flex items-center gap-3 text-sm">
                <input type="radio" name="fb-page" value={p.id} checked={page === p.id} onChange={() => setPage(p.id)} className="h-4 w-4 accent-amber-fill" />
                {p.name}
              </label>
            ))}
            <Button variant="primary" busy={busy === "page"} onClick={choosePage}>
              Use this Page
            </Button>
          </fieldset>
        ) : (
          <div className="space-y-3">
            <h3 className="text-base font-semibold">Paste the token</h3>
            <Field label={a.paste_label} hint="It goes straight into your system's keychain; ClipMaker never shows it again.">
              {(p) => <Input {...p} type="password" value={token} autoComplete="off" spellCheck={false} onChange={(e) => setToken(e.target.value)} />}
            </Field>
            <Button variant="primary" icon={KeyRound} busy={busy === "paste" || busy === "save"} disabled={!token.trim() || (needsApp && !appReady && !(clientId.trim() && secret.trim()))} onClick={paste}>
              Connect
            </Button>
          </div>
        )}

        {error && <ErrorPanel compact error={error} onAction={() => setError(null)} />}
      </div>
    </Dialog>
  );
}

export default function Accounts() {
  const [data, setData] = useState<AccountsOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [open, setOpen] = useState<PlatformId | null>(null);

  const load = useCallback(() => {
    api
      .accounts()
      .then(setData)
      .catch((e) => setError(toFriendly(e)));
  }, []);
  useEffect(load, [load]);

  const replace = (a: AccountOut) => setData((d) => (d ? { ...d, accounts: d.accounts.map((x) => (x.platform === a.platform ? a : x)) } : d));

  if (!data) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-16 sm:px-6">{error ? <ErrorPanel error={error} onAction={() => window.location.reload()} /> : <Spinner label="Loading accounts" />}</div>
    );
  }
  const guide = open ? data.accounts.find((a) => a.platform === open) : undefined;
  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-semibold">Accounts</h1>
      <p className="mt-2 max-w-prose text-base text-muted">{data.about}</p>
      {data.storage === "file" && (
        <div className="mt-4">
          <Notice>This computer has no system keychain that ClipMaker can use, so sign-ins are kept in a private file in your data folder that only your user account can read.</Notice>
        </div>
      )}
      <div className="mt-8 grid gap-6 md:grid-cols-2">
        {data.accounts.map((a) => (
          <AccountCard key={a.platform} a={a} onChange={replace} onConnect={() => setOpen(a.platform)} busy={a.signing_in && open !== a.platform} />
        ))}
      </div>
      {guide && <ConnectGuide a={guide} onClose={() => setOpen(null)} onChange={replace} />}
    </div>
  );
}
