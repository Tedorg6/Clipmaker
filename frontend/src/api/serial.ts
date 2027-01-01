// Saves that must arrive in order. The server answers requests on several threads, so two saves sent a moment
// apart (typing "3" then "0" on the length wheel) can be applied in the wrong order, leaving the older value.

/** Calls `send` with the newest value, one call at a time. Values given while a call runs are collapsed into the
 * last of them, sent when the call finishes, so the newest value is always applied last (and a turning wheel
 * sends a few requests, not one per value it passes). */
export function serialLatest<T>(send: (value: T) => Promise<unknown>): (value: T) => Promise<void> {
  let running: Promise<void> | null = null;
  let pending: { value: T } | null = null;
  const drain = async () => {
    while (pending) {
      const { value } = pending;
      pending = null;
      await send(value).catch(() => undefined);
    }
    running = null;
  };
  return (value: T) => {
    pending = { value };
    running ??= drain();
    return running;
  };
}
