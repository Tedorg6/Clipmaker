// What a phone sees before it's paired (brief section 5.6): type the 6-digit PIN that Settings shows on the computer.
import { useRef, useState } from "react";
import { api, toFriendly, type PhoneMe } from "../api/client";
import { Button, Input, Notice } from "../ui";
import { deviceName } from "./mode";

export default function PairScreen({ signedOut, onPaired }: { signedOut: boolean; onPaired: (me: PhoneMe) => void }) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [paused, setPaused] = useState(false);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const ready = /^\d{6}$/.test(pin);

  const pair = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    try {
      onPaired(await api.pairPhone(pin, deviceName()));
    } catch (e) {
      const f = toFriendly(e);
      setError(f.message || f.title);
      setPaused(/New PIN/.test(f.message));
      setPin("");
      input.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  return (
    <main id="main" className="mx-auto flex min-h-screen max-w-sm flex-col justify-center px-5 py-10">
      <div className="mb-8 flex items-center gap-2.5">
        <img src="/favicon.svg" alt="" width={32} height={32} />
        <span className="font-display text-xl font-semibold">ClipMaker</span>
      </div>
      <h1 className="font-display text-2xl font-semibold">Pair this phone</h1>
      <p className="mt-2 text-base text-muted">
        On your computer, open ClipMaker, then <span className="text-paper">Settings</span> and <span className="text-paper">Use it from your phone</span>. Type
        the 6-digit PIN it shows.
      </p>
      {signedOut && (
        <div className="mt-5">
          <Notice>This phone was signed out, or its 7 days ran out. Pair it again to carry on.</Notice>
        </div>
      )}
      <form className="mt-6 space-y-3" onSubmit={(e) => { e.preventDefault(); void pair(); }}>
        <label className="block space-y-1.5">
          <span className="text-sm font-semibold">PIN</span>
          <Input
            ref={input}
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]*"
            maxLength={6}
            value={pin}
            onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? "pair-error" : undefined}
            className="tabular h-14 text-center font-display text-3xl tracking-[0.4em] pointer-coarse:h-14"
          />
        </label>
        {error && (
          <p id="pair-error" role="alert" className="text-base text-danger">
            {error}
          </p>
        )}
        <Button type="submit" className="w-full" busy={busy} disabled={!ready || paused}>
          Pair
        </Button>
      </form>
      <p className="mt-8 text-sm text-muted">
        This works only on your home network. The phone stays signed in for 7 days, and you can sign it out from the computer at any time.
      </p>
    </main>
  );
}
