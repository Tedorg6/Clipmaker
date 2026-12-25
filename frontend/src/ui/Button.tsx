import type { AnchorHTMLAttributes, ButtonHTMLAttributes, ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Spinner } from "./Progress";
import { Tooltip } from "./Tooltip";
import { Link } from "../router";

export type ButtonVariant = "primary" | "secondary" | "quiet" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

const BASE =
  "inline-flex shrink-0 select-none items-center justify-center gap-2 whitespace-nowrap font-semibold " +
  "transition-[background-color,border-color,color,transform] duration-150 ease-out active:translate-y-px " +
  "disabled:pointer-events-none disabled:opacity-45 aria-busy:cursor-progress";

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-amber-fill text-amber-ink hover:bg-amber-fill-hover active:bg-amber-fill-pressed",
  secondary: "border border-line bg-raised text-paper hover:border-control-edge hover:bg-line active:bg-line",
  quiet: "text-paper hover:bg-raised active:bg-line",
  danger: "bg-danger-fill text-white hover:brightness-110 active:brightness-95",
};

// Phones get 44 px tall buttons (pointer-coarse), computers a little smaller.
const SIZES: Record<ButtonSize, string> = {
  sm: "h-8 rounded-md px-3 text-sm pointer-coarse:h-10",
  md: "h-10 rounded-md px-4 text-sm pointer-coarse:h-11",
  lg: "h-12 rounded-md px-5 text-base",
};

const ICON_SIZES: Record<ButtonSize, number> = { sm: 16, md: 18, lg: 20 };

export function Button({
  variant = "secondary",
  size = "md",
  icon: Icon,
  busy = false,
  className = "",
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: LucideIcon;
  busy?: boolean;
}) {
  return (
    <button
      type="button"
      className={`${BASE} ${VARIANTS[variant]} ${SIZES[size]} ${className}`}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {busy ? <Spinner small /> : Icon && <Icon aria-hidden size={ICON_SIZES[size]} strokeWidth={2} />}
      {children}
    </button>
  );
}

/** A button that is only an icon. The label is its accessible name and shows as a tooltip, with the shortcut. */
export function IconButton({
  label,
  icon: Icon,
  shortcut,
  variant = "quiet",
  size = "md",
  pressed,
  className = "",
  ...rest
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  label: string;
  icon: LucideIcon;
  shortcut?: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  pressed?: boolean;
}) {
  const box: Record<ButtonSize, string> = {
    sm: "h-8 w-8 pointer-coarse:h-10 pointer-coarse:w-10",
    md: "h-10 w-10 pointer-coarse:h-11 pointer-coarse:w-11",
    lg: "h-12 w-12",
  };
  return (
    <Tooltip content={label} shortcut={shortcut}>
      <button
        type="button"
        aria-label={label}
        aria-keyshortcuts={shortcut ? ariaShortcut(shortcut) : undefined}
        aria-pressed={pressed}
        className={`${BASE} ${VARIANTS[variant]} ${box[size]} rounded-md ${pressed ? "bg-raised text-amber-text" : ""} ${className}`}
        {...rest}
      >
        <Icon aria-hidden size={ICON_SIZES[size]} strokeWidth={2} />
      </button>
    </Tooltip>
  );
}

/** "Ctrl+Shift+Z" style text for aria-keyshortcuts, from the label we show ("Ctrl Shift Z"). */
function ariaShortcut(shortcut: string): string {
  return shortcut
    .split(/\s*(?:,|or)\s*/)[0]
    .trim()
    .split(/\s*[+ ]\s*/)
    .map((k) => (k === "Ctrl/Cmd" ? "Control" : k))
    .join("+");
}

/** A keyboard key, as shown in tooltips and the shortcut list. */
export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="tabular inline-flex h-5 min-w-5 items-center justify-center rounded-sm border border-line bg-bay px-1 font-sans text-xs font-semibold text-muted">
      {children}
    </kbd>
  );
}

/** A link that looks like a button: for going somewhere ("Start a new one"), not for doing something. */
export function LinkButton({
  href,
  variant = "primary",
  size = "md",
  icon: Icon,
  className = "",
  children,
  ...rest
}: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string; variant?: ButtonVariant; size?: ButtonSize; icon?: LucideIcon }) {
  return (
    <Link href={href} className={`${BASE} ${VARIANTS[variant]} ${SIZES[size]} ${className}`} {...rest}>
      {Icon && <Icon aria-hidden size={ICON_SIZES[size]} strokeWidth={2} />}
      {children}
    </Link>
  );
}

/** A plain link (a download or a file) that looks like a button. Not for moving between pages: use LinkButton. */
export function AnchorButton({
  href,
  variant = "secondary",
  size = "md",
  icon: Icon,
  className = "",
  children,
  iconOnly = false,
  ...rest
}: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string; variant?: ButtonVariant; size?: ButtonSize; icon?: LucideIcon; iconOnly?: boolean }) {
  const shape = iconOnly
    ? { sm: "h-8 w-8 rounded-md pointer-coarse:h-10 pointer-coarse:w-10", md: "h-10 w-10 rounded-md pointer-coarse:h-11 pointer-coarse:w-11", lg: "h-12 w-12 rounded-md" }[size]
    : SIZES[size];
  return (
    <a href={href} className={`${BASE} ${VARIANTS[variant]} ${shape} ${className}`} {...rest}>
      {Icon && <Icon aria-hidden size={ICON_SIZES[size]} strokeWidth={2} />}
      {children}
    </a>
  );
}
