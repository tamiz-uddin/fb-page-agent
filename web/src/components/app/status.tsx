import {
  AlertTriangle, Check, CheckCheck, EyeOff, FileEdit, FlaskConical, Loader2, MessageCircle,
  MessageSquareText, MinusCircle, XCircle,
} from "lucide-react";
import type { Channel, Status } from "@/lib/api";
import { cn } from "@/lib/utils";

export const STATUS: Record<Status, { label: string; icon: typeof Check; cls: string }> = {
  thinking: { label: "Thinking", icon: Loader2, cls: "text-info bg-info/10 ring-info/25" },
  sent: { label: "Replied", icon: Check, cls: "text-good bg-good/10 ring-good/25" },
  hidden: { label: "Hidden", icon: EyeOff, cls: "text-ink-2 bg-active ring-line-strong" },
  ignored: { label: "Ignored", icon: MinusCircle, cls: "text-ink-3 bg-hover ring-line" },
  escalated: { label: "Needs you", icon: AlertTriangle, cls: "text-warning bg-warning/10 ring-warning/30" },
  draft: { label: "Draft", icon: FileEdit, cls: "text-violet bg-violet/10 ring-violet/30" },
  dry_run: { label: "Dry run", icon: FlaskConical, cls: "text-ink-2 bg-hover ring-line-strong" },
  error: { label: "Error", icon: XCircle, cls: "text-critical bg-critical/10 ring-critical/30" },
  resolved: { label: "Resolved", icon: CheckCheck, cls: "text-good bg-good/8 ring-good/20" },
};

export const STATUS_OPTIONS = Object.entries(STATUS).map(([value, s]) => ({ value: value as Status, label: s.label }));

export function StatusBadge({ status, className }: { status: Status; className?: string }) {
  const s = STATUS[status] ?? STATUS.ignored;
  const Icon = s.icon;
  return (
    <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", s.cls, className)}>
      <Icon className={cn("size-3", status === "thinking" && "animate-spin")} aria-hidden />
      {s.label}
    </span>
  );
}

export const CHANNEL: Record<Channel, { label: string; icon: typeof MessageCircle; color: string }> = {
  messenger: { label: "Messenger", icon: MessageCircle, color: "var(--series-messenger)" },
  comment: { label: "Comment", icon: MessageSquareText, color: "var(--series-comment)" },
};

export function ChannelIcon({ channel, className }: { channel: Channel; className?: string }) {
  const c = CHANNEL[channel];
  const Icon = c.icon;
  return (
    <span
      className={cn("grid size-5 place-items-center rounded-full ring-2 ring-panel", className)}
      style={{ background: c.color }}
      title={c.label}
    >
      <Icon className="size-3 text-white" aria-label={c.label} />
    </span>
  );
}
