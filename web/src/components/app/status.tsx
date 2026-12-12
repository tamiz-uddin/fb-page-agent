import {
  AlertTriangle, Check, CheckCheck, Clock, CornerDownRight, Layers, EyeOff, FileEdit, FlaskConical, Loader2, MessageCircle,
  MessageSquareText, MinusCircle, ShieldCheck, XCircle,
} from "lucide-react";
import type { AgentEvent, Channel, Platform, Status } from "@/lib/api";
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
  follow_up: { label: "Follow up", icon: CornerDownRight, cls: "text-warning bg-warning/10 ring-warning/30" },
  waiting: { label: "Replying soon", icon: Clock, cls: "text-info bg-info/10 ring-info/25" },
  sending: { label: "Sending", icon: Loader2, cls: "text-info bg-info/10 ring-info/25" },
  merged: { label: "Answered together", icon: Layers, cls: "text-ink-3 bg-hover ring-line" },
};

export const STATUS_OPTIONS = Object.entries(STATUS).map(([value, s]) => ({ value: value as Status, label: s.label }));

export function StatusBadge({ status, className }: { status: Status; className?: string }) {
  const s = STATUS[status] ?? STATUS.ignored;
  const Icon = s.icon;
  return (
    <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", s.cls, className)}>
      <Icon className={cn("size-3", (status === "thinking" || status === "sending") && "animate-spin")} aria-hidden />
      {s.label}
    </span>
  );
}

export const CHANNEL: Record<Channel, { label: string; icon: typeof MessageCircle; color: string }> = {
  dm: { label: "Direct message", icon: MessageCircle, color: "var(--series-dm)" },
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

export const PLATFORM: Record<Platform, { label: string; dot: string }> = {
  facebook: { label: "Facebook", dot: "bg-[#1877f2]" },
  instagram: { label: "Instagram", dot: "bg-gradient-to-br from-[#f58529] via-[#dd2a7b] to-[#8134af]" },
};

export function PlatformTag({ platform, className }: { platform: Platform; className?: string }) {
  const p = PLATFORM[platform] ?? { label: platform, dot: "bg-ink-3" };
  return (
    <span className={cn("inline-flex items-center gap-1 text-[11px] text-ink-3", className)}>
      <span className={cn("size-1.5 rounded-full", p.dot)} aria-hidden />
      {p.label}
    </span>
  );
}

export function senderName(e: Pick<AgentEvent, "sender_name" | "channel" | "platform">) {
  if (e.sender_name) return e.sender_name;
  const where = PLATFORM[e.platform]?.label ?? "";
  return e.channel === "dm" ? `${where} user`.trim() : "Commenter";
}

export function criticFlags(e: Pick<AgentEvent, "critic_flags">): string[] {
  try {
    const parsed = JSON.parse(e.critic_flags ?? "[]");
    return Array.isArray(parsed) ? parsed.filter((f) => typeof f === "string") : [];
  } catch {
    return [];
  }
}

/** Self-check critic badge: only revised/held replies are badged; an "ok"
 * verdict is the normal path and stays unmarked. */
export function CriticBadge({ event, className }: {
  event: Pick<AgentEvent, "critic_verdict" | "critic_flags">; className?: string;
}) {
  if (event.critic_verdict !== "revised" && event.critic_verdict !== "escalate") return null;
  const flags = criticFlags(event);
  const label = event.critic_verdict === "revised" ? "Revised by critic" : "Held by critic";
  return (
    <span title={flags.length ? `Self-check flags: ${flags.join(", ")}` : "Self-check"}
      className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset",
        event.critic_verdict === "revised"
          ? "text-info bg-info/10 ring-info/25"
          : "text-warning bg-warning/10 ring-warning/30", className)}>
      <ShieldCheck className="size-3" aria-hidden />
      {label}
    </span>
  );
}
