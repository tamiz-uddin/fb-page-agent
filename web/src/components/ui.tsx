import {
  AlertTriangle, Check, CheckCheck, EyeOff, FileEdit, FlaskConical, Loader2, MessageCircle,
  MessageSquareText, MinusCircle, XCircle,
} from "lucide-react";
import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Channel, Status } from "../api";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

// ------------------------------------------------------------------ time

export function useNow(intervalMs = 15000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs]);
  return now;
}

export function timeAgo(ts: number, now = Date.now()) {
  const s = Math.max(0, Math.round(now / 1000 - ts));
  if (s < 10) return "just now";
  if (s < 60) return `${s}s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export function fullTime(ts: number) {
  return new Date(ts * 1000).toLocaleString(undefined, {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

export function formatMs(ms: number | null | undefined) {
  if (ms == null) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

// ------------------------------------------------------------------ status

const STATUS: Record<Status, { label: string; icon: typeof Check; cls: string }> = {
  thinking: { label: "Thinking", icon: Loader2, cls: "text-sky-300 bg-sky-400/10 ring-sky-400/20" },
  sent: { label: "Replied", icon: Check, cls: "text-[#53c556] bg-[#0aac23]/10 ring-[#0aac23]/25" },
  hidden: { label: "Hidden", icon: EyeOff, cls: "text-slate-300 bg-slate-400/10 ring-slate-400/20" },
  ignored: { label: "Ignored", icon: MinusCircle, cls: "text-ink-3 bg-white/5 ring-white/10" },
  escalated: { label: "Needs human", icon: AlertTriangle, cls: "text-warning bg-warning/10 ring-warning/25" },
  draft: { label: "Draft", icon: FileEdit, cls: "text-violet-300 bg-violet-400/10 ring-violet-400/25" },
  dry_run: { label: "Dry run", icon: FlaskConical, cls: "text-ink-2 bg-white/5 ring-white/10" },
  error: { label: "Error", icon: XCircle, cls: "text-[#f07172] bg-critical/10 ring-critical/30" },
  resolved: { label: "Resolved", icon: CheckCheck, cls: "text-teal-300 bg-teal-400/10 ring-teal-400/20" },
};

export function StatusBadge({ status }: { status: Status }) {
  const s = STATUS[status] ?? STATUS.ignored;
  const Icon = s.icon;
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset whitespace-nowrap", s.cls)}>
      <Icon className={cx("size-3", status === "thinking" && "animate-spin")} aria-hidden />
      {s.label}
    </span>
  );
}

export const STATUS_OPTIONS = Object.entries(STATUS).map(([value, s]) => ({ value: value as Status, label: s.label }));

export function ChannelBadge({ channel, compact }: { channel: Channel; compact?: boolean }) {
  const isMsg = channel === "messenger";
  const Icon = isMsg ? MessageCircle : MessageSquareText;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-ink-2">
      <span
        className="grid size-6 place-items-center rounded-md"
        style={{ background: isMsg ? "rgb(51 140 237 / 0.14)" : "rgb(231 102 36 / 0.14)" }}
      >
        <Icon className="size-3.5" style={{ color: isMsg ? "var(--color-series-messenger)" : "var(--color-series-comment)" }} aria-hidden />
      </span>
      {!compact && (isMsg ? "Messenger" : "Comment")}
    </span>
  );
}

// ------------------------------------------------------------------ primitives

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("rounded-xl border border-line bg-panel", className)}>{children}</div>;
}

export function CardHeader({ title, subtitle, right }: { title: ReactNode; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
      <div>
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-ink-3">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
  icon?: ReactNode;
};

export function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-3 text-xs" : "h-9 px-3.5 text-sm",
        variant === "primary" && "bg-accent text-white hover:bg-blue-500",
        variant === "secondary" && "border border-line-strong bg-panel-2 text-ink hover:bg-[#232732]",
        variant === "ghost" && "text-ink-2 hover:bg-white/5 hover:text-ink",
        variant === "danger" && "border border-critical/40 bg-critical/10 text-[#f07172] hover:bg-critical/20",
        className,
      )}
    >
      {loading ? <Loader2 className="size-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export function Empty({ icon, title, hint }: { icon: ReactNode; title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      <div className="grid size-11 place-items-center rounded-full bg-white/5 text-ink-3">{icon}</div>
      <p className="text-sm font-medium text-ink-2">{title}</p>
      {hint && <p className="max-w-sm text-xs text-ink-3">{hint}</p>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-md bg-white/5", className)} />;
}
