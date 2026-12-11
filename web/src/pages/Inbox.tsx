import { CheckCircle2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, type AgentEvent, type Status } from "../api";
import { EventList } from "../components/EventList";
import { PageHeader } from "../components/Layout";
import { Card, Empty, cx } from "../components/ui";
import { useLive } from "../live";

const TABS: { key: "all" | Status; label: string }[] = [
  { key: "all", label: "All" },
  { key: "escalated", label: "Needs human" },
  { key: "draft", label: "Drafts" },
  { key: "error", label: "Errors" },
];
const ATTENTION = ["escalated", "draft", "error"];

export function InboxPage({ onOpen }: { onOpen: (id: number) => void }) {
  const { events } = useLive();
  const [older, setOlder] = useState<AgentEvent[]>([]);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("all");

  // The live list holds recent events; fetch older attention items once.
  useEffect(() => {
    api.events({ status: ATTENTION.join(","), limit: 200 }).then(setOlder).catch(() => {});
  }, []);

  const items = useMemo(() => {
    const byId = new Map<number, AgentEvent>();
    [...older, ...events].forEach((e) => byId.set(e.id, { ...byId.get(e.id), ...e }));
    return [...byId.values()]
      .filter((e) => ATTENTION.includes(e.status))
      .filter((e) => tab === "all" || e.status === tab)
      .sort((a, b) => b.id - a.id);
  }, [events, older, tab]);

  const counts = useMemo(() => {
    const byId = new Map<number, AgentEvent>();
    [...older, ...events].forEach((e) => byId.set(e.id, e));
    const c: Record<string, number> = { all: 0 };
    byId.forEach((e) => {
      if (ATTENTION.includes(e.status)) {
        c.all++;
        c[e.status] = (c[e.status] ?? 0) + 1;
      }
    });
    return c;
  }, [events, older]);

  return (
    <div className="pb-10">
      <PageHeader title="Inbox" subtitle="Messages and comments that are waiting for you: escalations, drafts to approve and failed actions." />
      <div className="px-6 lg:px-8">
        <div className="mb-4 flex gap-1 rounded-lg border border-line bg-panel p-1 text-sm sm:w-fit">
          {TABS.map((t) => (
            <button key={t.key} onClick={() => setTab(t.key)}
              className={cx("flex-1 rounded-md px-3 py-1.5 transition-colors sm:flex-none",
                tab === t.key ? "bg-white/[0.08] text-ink" : "text-ink-3 hover:text-ink")}>
              {t.label}
              <span className="ml-1.5 text-xs text-ink-3">{counts[t.key] ?? 0}</span>
            </button>
          ))}
        </div>
        <Card>
          {items.length === 0 ? (
            <Empty icon={<CheckCircle2 className="size-5" />} title="All caught up"
              hint="Nothing needs you right now. Escalations and drafts will show up here as they arrive." />
          ) : (
            <EventList events={items} onOpen={onOpen} />
          )}
        </Card>
      </div>
    </div>
  );
}
