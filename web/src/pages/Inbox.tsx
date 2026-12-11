import { useQuery } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { useMemo, useState } from "react";
import { EventList, EventListSkeleton, PageHeader } from "@/components/app/EventList";
import { Card } from "@/components/ui/card";
import { Empty } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import type { AgentEvent, Status } from "@/lib/api";
import { useLive } from "@/lib/live";
import { ATTENTION, attentionQuery } from "@/lib/queries";

type Tab = "all" | "escalated" | "draft" | "error";
const TABS: { value: Tab; label: string }[] = [
  { value: "all", label: "All" },
  { value: "escalated", label: "Needs you" },
  { value: "draft", label: "Drafts" },
  { value: "error", label: "Errors" },
];

export function InboxPage() {
  const { events } = useLive();
  const attention = useQuery(attentionQuery);
  const [tab, setTab] = useState<Tab>("all");

  // Server list for completeness, live copies for freshness.
  const all = useMemo(() => {
    const byId = new Map<number, AgentEvent>();
    (attention.data ?? []).forEach((e) => byId.set(e.id, e));
    events.forEach((e) => {
      if (byId.has(e.id) || ATTENTION.includes(e.status as (typeof ATTENTION)[number])) byId.set(e.id, e);
    });
    return [...byId.values()]
      .filter((e) => ATTENTION.includes(e.status as (typeof ATTENTION)[number]))
      .sort((a, b) => b.id - a.id);
  }, [attention.data, events]);

  const counts = useMemo(() => {
    const c: Record<Tab, number> = { all: all.length, escalated: 0, draft: 0, error: 0 };
    all.forEach((e) => { c[e.status as Exclude<Tab, "all">]++; });
    return c;
  }, [all]);

  const items = tab === "all" ? all : all.filter((e) => e.status === (tab as Status));

  return (
    <div className="pb-12">
      <PageHeader title="Inbox" subtitle="Conversations waiting for you: escalations, drafts to approve and actions that failed." />
      <div className="space-y-4 px-4 lg:px-8">
        <Segmented label="Filter inbox" value={tab} onChange={setTab}
          options={TABS.map((t) => ({ ...t, count: counts[t.value] }))} className="w-full sm:w-auto" />
        <Card className="overflow-hidden">
          {attention.isPending ? (
            <EventListSkeleton />
          ) : items.length === 0 ? (
            <Empty icon={<CheckCircle2 className="text-good" />} title="All caught up"
              hint="Nothing needs you right now. Escalations and drafts appear here as they arrive." />
          ) : (
            <EventList events={items} />
          )}
        </Card>
      </div>
    </div>
  );
}
