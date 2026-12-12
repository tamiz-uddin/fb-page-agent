import { ChevronRight } from "lucide-react";
import { Avatar } from "@/components/ui/misc";
import type { AgentEvent } from "@/lib/api";
import { formatMs, timeAgo, useNow } from "@/lib/format";
import { useLive } from "@/lib/live";
import { cn } from "@/lib/utils";
import { useOpenEvent } from "@/router";
import { ChannelIcon, CriticBadge, PlatformTag, senderName, StatusBadge } from "./status";

export function EventList({ events, dense }: { events: AgentEvent[]; dense?: boolean }) {
  const now = useNow();
  const openEvent = useOpenEvent();
  const { fresh } = useLive();
  return (
    <ul className="divide-y divide-line">
        {events.map((e) => {
          const name = senderName(e);
          return (
            <li key={e.id} className={cn(fresh.has(e.id) && "row-flash animate-in fade-in-0 slide-in-from-top-1 duration-300")}>
              <button
                onClick={() => openEvent(e.id)}
                className={cn("group flex w-full items-start gap-2.5 px-3.5 text-left transition-colors hover:bg-hover sm:px-4", dense ? "py-2.5" : "py-3")}
              >
                <span className="relative mt-0.5">
                  <Avatar name={name} className={dense ? "size-8" : "size-9"} />
                  <ChannelIcon channel={e.channel} className="absolute -bottom-1 -right-1 size-4 [&_svg]:size-2.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate text-sm font-medium text-ink">{name}</p>
                    <PlatformTag platform={e.platform} className="hidden shrink-0 sm:inline-flex" />
                    {fresh.has(e.id) && e.status === "thinking" && <span className="size-1.5 rounded-full bg-accent" aria-label="New" />}
                    <span className="ml-auto shrink-0 text-xs text-ink-3 tabular">{timeAgo(e.created_at, now)}</span>
                  </div>
                  <p className="mt-0.5 line-clamp-1 text-sm text-ink-2">{e.media_text ?? e.text}</p>
                  {!dense && e.reason && e.status !== "thinking" && (
                    <p className="mt-1 line-clamp-1 text-xs text-ink-3">
                      {e.status === "sent" && e.reply ? <>↳ {e.reply}</> : e.reason}
                    </p>
                  )}
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1.5 self-center">
                  <StatusBadge status={e.status} />
                  <CriticBadge event={e} />
                  {!dense && e.latency_ms != null && <span className="text-[11px] text-ink-3 tabular">{formatMs(e.latency_ms)}</span>}
                </div>
                <ChevronRight className="size-4 shrink-0 self-center text-ink-3 opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
              </button>
            </li>
          );
        })}
    </ul>
  );
}

export function EventListSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <ul className="divide-y divide-line" aria-busy>
      {Array.from({ length: rows }, (_, i) => (
        <li key={i} className="flex items-center gap-3 px-4 py-3">
          <span className="size-9 animate-pulse rounded-full bg-active" />
          <span className="flex-1 space-y-2">
            <span className="block h-3 w-1/3 animate-pulse rounded bg-active" />
            <span className="block h-3 w-2/3 animate-pulse rounded bg-active" />
          </span>
          <span className="h-5 w-16 animate-pulse rounded-full bg-active" />
        </li>
      ))}
    </ul>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: React.ReactNode }) {
  return (
    <div className="page-wrap flex flex-wrap items-end justify-between gap-x-4 gap-y-3 pb-3 pt-4 sm:pt-4">
      <div className="min-w-0">
        <h1 className="truncate text-lg font-semibold tracking-tight sm:text-xl">{title}</h1>
        {subtitle && <p className="mt-0.5 max-w-2xl text-[13px] leading-snug text-ink-3">{subtitle}</p>}
      </div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </div>
  );
}
