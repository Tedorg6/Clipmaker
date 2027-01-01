// Settings: use ClipMaker from a phone on the home network (brief section 5.6). Off by default. On, it shows the
// address as a QR code, a 6-digit PIN to pair with, and the phones signed in, each with Sign out.
import { useEffect, useState } from "react";
import { api, toFriendly, type PhoneOut } from "../api/client";
import { Button, Notice, Toggle, toast } from "../ui";

function when(seconds: number): string {
  return new Date(seconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function ago(seconds: number): string {
  const s = Math.max(0, Date.now() / 1000 - seconds);
  if (s < 120) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} hours ago`;
  return `${Math.round(s / 86400)} days ago`;
}

export default function PhoneSettings() {
  const [p, setP] = useState<PhoneOut | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [qrKey, setQrKey] = useState(0);

  useEffect(() => {
    let live = true;
    const load = () => api.phone().then((r) => live && setP(r)).catch(() => undefined);
    void load();
    const t = setInterval(load, 4000); // a phone that pairs shows up here, and a used PIN changes
    return () => {
      live = false;
      clearInterval(t);
    };
  }, []);

  const act = async (what: string, run: () => Promise<PhoneOut | void>, done?: string) => {
    setBusy(what);
    setError("");
    try {
      const r = await run();
      setP(r ? r : await api.phone());
      if (done) toast(done);
    } catch (e) {
      setError(toFriendly(e).message);
    } finally {
      setBusy(null);
    }
  };

  if (!p) return null;
  return (
    <div className="space-y-5">
      <Toggle
        label="Use ClipMaker from my phone"
        checked={p.on && p.running}
        disabled={busy !== null}
        onChange={(on) =>
          void act("toggle", async () => {
            const r = await api.setPhone(on);
            setQrKey((k) => k + 1);
            return r;
          }, on ? undefined : "Phone access is off. The network server has stopped.")
        }
        hint="Off by default. Turning it off stops the network server at once."
      />
      {error && (
        <p role="alert" className="text-base text-danger">
          {error}
        </p>
      )}

      {p.running && (
        <div className="grid gap-5 sm:grid-cols-[auto_minmax(0,1fr)]">
          <img
            key={qrKey}
            src={`/api/phone/qr.svg?v=${qrKey}`}
            alt={`QR code for ${p.url}/pair`}
            width={176}
            height={176}
            className="rounded-md bg-white p-1"
          />
          <div className="space-y-3">
            <ol className="list-decimal space-y-1.5 pl-5 text-base">
              <li>Connect your phone to the same Wi-Fi as this computer.</li>
              <li>
                Point the phone's camera at the code, or type <span className="break-all font-semibold">{p.url}</span> in its browser.
              </li>
              <li>Type this PIN on the phone:</li>
            </ol>
            {p.pairing_paused ? (
              <Notice>Too many wrong PINs were typed, so pairing is paused. Press New PIN to carry on.</Notice>
            ) : (
              <p className="tabular font-display text-4xl font-semibold tracking-[0.25em]" aria-label={`PIN ${p.pin.split("").join(" ")}`}>
                {p.pin}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="secondary" busy={busy === "pin"} disabled={busy !== null} onClick={() => void act("pin", api.newPhonePin, "There's a new PIN.")}>
                New PIN
              </Button>
              <span className="text-sm text-muted">Each PIN pairs one phone, then a new one appears.</span>
            </div>
            <p className="text-sm text-muted">
              If the phone can't open the page, your computer's firewall may be blocking it: allow ClipMaker on private networks when it asks.
            </p>
          </div>
        </div>
      )}

      <div>
        <h3 className="text-base font-semibold">Phones signed in</h3>
        {p.devices.length === 0 ? (
          <p className="mt-1 text-sm text-muted">None yet.</p>
        ) : (
          <ul className="mt-2 divide-y divide-line rounded-md border border-line">
            {p.devices.map((d) => (
              <li key={d.id} className="flex items-center gap-3 px-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-base font-semibold">{d.name}</p>
                  <p className="text-sm text-muted">
                    Paired {when(d.created_at)} · last used {ago(d.last_seen)} · signed out on {when(d.expires_at)}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="secondary"
                  aria-label={`Sign out ${d.name}`}
                  busy={busy === `out${d.id}`}
                  disabled={busy !== null}
                  onClick={() => void act(`out${d.id}`, () => api.signOutDevice(d.id), `${d.name} is signed out.`)}
                >
                  Sign out
                </Button>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-sm text-muted">A phone stays signed in for 7 days, then it asks for a new PIN.</p>
      </div>

      <p className="max-w-prose text-sm text-muted">{p.about}</p>
    </div>
  );
}
