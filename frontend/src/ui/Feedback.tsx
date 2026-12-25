import { Component, useState, type ReactNode } from "react";
import type { FriendlyError } from "../api/client";
import { Button } from "./Button";

/** A plain surface for grouping. Depth comes from the surface color, not a shadow. */
export function Panel({ children, className = "", as: Tag = "div" }: { children: ReactNode; className?: string; as?: "div" | "section" }) {
  return <Tag className={`rounded-lg bg-panel p-5 sm:p-6 ${className}`}>{children}</Tag>;
}

/**
 * Every error has three parts: what went wrong (title), what happened and why (message), and one
 * thing to do about it (action). Technical details stay behind "Show details".
 */
export function ErrorPanel({ error, onAction, compact = false }: { error: FriendlyError; onAction?: (action: string) => void; compact?: boolean }) {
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
    <div role="alert" className={`rounded-md border border-danger/50 bg-danger/10 ${compact ? "p-4" : "p-5"}`}>
      <p className="text-base font-semibold text-paper">{error.title}</p>
      {error.message && <p className="mt-1 text-base text-muted">{error.message}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {onAction && error.action !== "none" && error.action_label && (
          <Button variant="primary" size="sm" onClick={() => onAction(error.action)}>
            {error.action_label}
          </Button>
        )}
        {error.details && (
          <button type="button" className="text-sm font-semibold text-muted underline underline-offset-2 hover:text-paper" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide details" : "Show details"}
          </button>
        )}
      </div>
      {open && error.details && (
        <div className="mt-3">
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-md bg-bay p-3 text-xs text-muted">{error.details}</pre>
          <Button size="sm" className="mt-2" onClick={copy}>
            {copied ? "Copied" : "Copy"}
          </Button>
        </div>
      )}
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "ok" }) {
  const styles = tone === "ok" ? "border-ok/50 bg-ok/10" : "border-amber/50 bg-amber/10";
  return <div className={`rounded-md border px-4 py-3 text-base ${styles}`}>{children}</div>;
}

/** What a screen shows when there is nothing yet, or the thing is gone. Use page when it is the whole page. */
export function EmptyState({ title, children, action, page = false }: { title: string; children?: ReactNode; action?: ReactNode; page?: boolean }) {
  const Heading = page ? "h1" : "h2";
  return (
    <div className={`flex flex-col items-start rounded-lg border border-dashed border-line px-6 py-10 sm:px-8 ${page ? "max-w-2xl" : ""}`}>
      <Heading className={`font-display font-semibold ${page ? "text-2xl" : "text-lg"}`}>{title}</Heading>
      {children && <div className="mt-1.5 max-w-prose text-base text-muted">{children}</div>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Thumb({ src, alt, className = "" }: { src?: string | null; alt: string; className?: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) {
    return (
      <div className={`flex items-center justify-center bg-raised text-muted ${className}`} {...(alt ? { role: "img", "aria-label": alt } : { "aria-hidden": true })}>
        <svg aria-hidden width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
          <rect x="3" y="5" width="18" height="14" rx="3" />
          <path d="M10 9.5v5l4.5-2.5z" fill="currentColor" />
        </svg>
      </div>
    );
  }
  return <img src={src} alt={alt} onError={() => setFailed(true)} className={`object-cover ${className}`} loading="lazy" />;
}

/** Catches a mistake in a screen, so the app never goes blank: a friendly message, a Reload button, and the details. */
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
