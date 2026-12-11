import { ChevronRight } from "lucide-react";
import type { AgentEvent } from "../api";
import { ChannelBadge, StatusBadge, cx, formatMs, timeAgo, useNow } from "./ui";

export function EventList({ events, onOpen, dense }: { events: AgentEvent[]; onOpen: (id: number) => void; dense?: boolean }) {
  const now = useNow();
  return (
    <ul className="divide-y divide-line">
      {events.map((e) => (
        <li key={e.id} className="row-enter">
          <button
            onClick={() => onOpen(e.id)}
            className={cx("group flex w-full items-start gap-3 px-5 text-left transition-colors hover:bg-white/[0.03]", dense ? "py-3" : "py-3.5")}
          >
            <ChannelBadge channel={e.channel} compact />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <p className="truncate text-sm font-medium text-ink">
                  {e.sender_name || (e.channel === "messenger" ? "Messenger user" : "Commenter")}
                </p>
                <span className="shrink-0 text-xs text-ink-3">{timeAgo(e.created_at, now)}</span>
              </div>
              <p className="mt-0.5 line-clamp-1 text-sm text-ink-2">{e.text}</p>
              {!dense && e.reason && e.status !== "thinking" && (
                <p className="mt-1 line-clamp-1 text-xs text-ink-3">
                  {e.status === "sent" && e.reply ? `↳ ${e.reply}` : e.reason}
                </p>
              )}
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1.5">
              <StatusBadge status={e.status} />
              {!dense && e.latency_ms != null && <span className="text-[11px] text-ink-3">{formatMs(e.latency_ms)}</span>}
            </div>
            <ChevronRight className="mt-1 size-4 shrink-0 text-ink-3 opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
          </button>
        </li>
      ))}
    </ul>
  );
}
