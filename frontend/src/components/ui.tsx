import { Component, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { FriendlyError } from "../api/client";

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-accent text-accent-ink hover:bg-accent-strong font-semibold",
  secondary: "bg-surface text-ink border border-line hover:bg-surface-2 font-medium",
  ghost: "text-ink hover:bg-surface-2 font-medium",
  danger: "bg-danger text-white hover:opacity-90 font-semibold",
};

export function Button({
  variant = "secondary",
  size = "md",
  busy = false,
  className = "",
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" | "lg"; busy?: boolean }) {
  const sizes = { sm: "px-3 py-1.5 text-sm rounded-lg", md: "px-4 py-2.5 rounded-xl", lg: "px-6 py-3.5 text-lg rounded-2xl" };
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center gap-2 transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${VARIANTS[variant]} ${sizes[size]} ${className}`}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {busy && <Spinner small />}
      {children}
    </button>
  );
}

export function Spinner({ small = false, label }: { small?: boolean; label?: string }) {
  const size = small ? "h-4 w-4 border-2" : "h-6 w-6 border-[3px]";
  return (
    <span role={label ? "status" : undefined} className="inline-flex items-center gap-2">
      <span aria-hidden className={`cm-spin inline-block rounded-full border-current border-r-transparent ${size}`} />
      {label && <span>{label}</span>}
    </span>
  );
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} className="h-3 w-full overflow-hidden rounded-full bg-surface-2">
      <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-3xl border border-line bg-surface p-6 ${className}`}>{children}</div>;
}

export function ErrorPanel({
  error,
  onAction,
  compact = false,
}: {
  error: FriendlyError;
  onAction?: (action: string) => void;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${error.code}: ${error.title}\n${error.message}\n\n${error.details}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div role="alert" className={`rounded-2xl border border-danger/40 bg-danger/5 ${compact ? "p-4" : "p-5"}`}>
      <p className="font-semibold text-ink">{error.title}</p>
      {error.message && <p className="mt-1 text-muted">{error.message}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {onAction && error.action !== "none" && error.action_label && (
          <Button variant="primary" size="sm" onClick={() => onAction(error.action)}>
            {error.action_label}
          </Button>
        )}
        {error.details && (
          <button type="button" className="text-sm text-muted underline underline-offset-2" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide details" : "Show details"}
          </button>
        )}
      </div>
      {open && error.details && (
        <div className="mt-3">
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-xl bg-surface-2 p-3 text-xs text-muted">{error.details}</pre>
          <Button size="sm" className="mt-2" onClick={copy}>
            {copied ? "Copied" : "Copy"}
          </Button>
        </div>
      )}
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "ok" }) {
  const styles = tone === "ok" ? "border-ok/40 bg-ok/5" : "border-accent/50 bg-accent/10";
  return <div className={`rounded-2xl border px-4 py-3 ${styles}`}>{children}</div>;
}

/** A designed empty or "gone" state. Use page={true} when it is the whole page, so it carries the page heading. */
export function EmptyState({ title, children, action, page = false }: { title: string; children?: ReactNode; action?: ReactNode; page?: boolean }) {
  const Heading = page ? "h1" : "h2";
  return (
    <div className="flex flex-col items-center rounded-3xl border border-dashed border-line px-6 py-14 text-center">
      <Heading className="text-lg font-semibold">{title}</Heading>
      {children && <div className="mt-2 max-w-md text-muted">{children}</div>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Segmented<T extends string | number>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
}) {
  const id = useId();
  return (
    <fieldset className="min-w-0">
      <legend id={id} className="mb-2 text-sm font-medium text-muted">
        {label}
      </legend>
      <div role="radiogroup" aria-labelledby={id} className="flex flex-wrap gap-2">
        {options.map((o) => {
          const active = o.value === value;
          return (
            <button
              key={String(o.value)}
              type="button"
              role="radio"
              aria-checked={active}
              onClick={() => onChange(o.value)}
              className={`rounded-xl border px-3 py-2 text-sm transition-colors ${
                active ? "border-accent-strong bg-accent text-accent-ink font-semibold" : "border-line bg-surface hover:bg-surface-2"
              }`}
            >
              {o.label}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}

export function Dialog({
  open,
  title,
  children,
  onClose,
  actions,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  onClose: () => void;
  actions: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onCancel={onClose}
      aria-labelledby={titleId}
      className="m-auto w-[min(92vw,28rem)] rounded-3xl border border-line bg-surface p-0 text-ink backdrop:bg-black/50"
    >
      <div className="p-6">
        <h2 id={titleId} className="text-xl font-semibold">
          {title}
        </h2>
        <div className="mt-3 text-muted">{children}</div>
        <div className="mt-6 flex flex-wrap justify-end gap-3">{actions}</div>
      </div>
    </dialog>
  );
}

let toastPush: ((text: string) => void) | null = null;

export function toast(text: string) {
  toastPush?.(text);
}

export function Toasts() {
  const [items, setItems] = useState<{ id: number; text: string }[]>([]);
  useEffect(() => {
    toastPush = (text) => {
      const id = Date.now() + Math.random();
      setItems((xs) => [...xs, { id, text }]);
      setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4500);
    };
    return () => {
      toastPush = null;
    };
  }, []);
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex flex-col items-center gap-2 px-4">
      {items.map((t) => (
        <div key={t.id} className="pointer-events-auto rounded-2xl bg-ink px-4 py-3 text-bg shadow-lg">
          {t.text}
        </div>
      ))}
    </div>
  );
}

export function Thumb({ src, alt, className = "" }: { src?: string | null; alt: string; className?: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) {
    return (
      <div className={`flex items-center justify-center bg-surface-2 text-muted ${className}`} {...(alt ? { role: "img", "aria-label": alt } : { "aria-hidden": true })}>
        <svg aria-hidden width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
          <rect x="3" y="5" width="18" height="14" rx="3" />
          <path d="M10 9.5v5l4.5-2.5z" fill="currentColor" />
        </svg>
      </div>
    );
  }
  return <img src={src} alt={alt} onError={() => setFailed(true)} className={`object-cover ${className}`} loading="lazy" />;
}

/** Catches a mistake in a screen, so the app never goes blank: a friendly message, a Reload button, and the details behind "Show details". */
export class ScreenErrorBoundary extends Component<{ children: ReactNode; resetKey: string }, { error: Error | null; key: string }> {
  state = { error: null as Error | null, key: this.props.resetKey };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  static getDerivedStateFromProps(props: { resetKey: string }, state: { error: Error | null; key: string }) {
    // Moving to another page clears the error.
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: Error) {
    console.warn("A screen stopped working:", error);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const error: FriendlyError = {
      code: "screen",
      title: "Something went wrong on this page.",
      message: "Your work is saved. Reloading the page usually fixes this.",
      action: "reload",
      action_label: "Reload the page",
      details: `${this.state.error.name}: ${this.state.error.message}\n${this.state.error.stack ?? ""}`,
    };
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <h1 className="sr-only">Something went wrong</h1>
        <ErrorPanel error={error} onAction={() => window.location.reload()} />
      </div>
    );
  }
}
