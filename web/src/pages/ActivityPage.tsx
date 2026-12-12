import { getRouteApi } from "@tanstack/react-router";
import { Search, SearchX, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { EventList, EventListSkeleton, PageHeader } from "@/components/app/EventList";
import { STATUS_OPTIONS } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Empty, QueryError } from "@/components/ui/misc";
import { toast } from "sonner";
import { Select } from "@/components/ui/select";
import { api, type AgentEvent, type Channel, type Platform } from "@/lib/api";
import { useLive } from "@/lib/live";
import { useEventsPage, type EventFilter } from "@/lib/queries";

const route = getRouteApi("/activity");
const PAGE = 50;

export function ActivityPage() {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const { events: live } = useLive();
  const [q, setQ] = useState(search.q ?? "");
  const filter: EventFilter = { status: search.status ?? "", channel: search.channel ?? "", platform: search.platform ?? "", q: search.q ?? "" };
  const first = useEventsPage(filter);
  const [older, setOlder] = useState<AgentEvent[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [more, setMore] = useState(true);

  // Filters live in the URL, so a filtered view can be bookmarked or shared.
  useEffect(() => {
    const t = setTimeout(() => {
      const next = q.trim() || undefined;
      if (next !== search.q) navigate({ search: (p) => ({ ...p, q: next }), replace: true });
    }, 300);
    return () => clearTimeout(t);
    // Only the typed text should trigger this; search and navigate change with every keystroke's URL update.
  }, [q]);

  useEffect(() => {
    setOlder([]);
    setMore(true);
  }, [filter.status, filter.channel, filter.platform, filter.q]);

  useEffect(() => {
    if (first.data) setMore(first.data.length === PAGE);
  }, [first.data]);

  const rows = useMemo(() => {
    const byId = new Map<number, AgentEvent>();
    [...(first.data ?? []), ...older].forEach((r) => byId.set(r.id, r));
    const unfiltered = !filter.status && !filter.channel && !filter.platform && !filter.q;
    const newest = first.data?.[0]?.id ?? 0;
    live.forEach((e) => {
      if (byId.has(e.id) || (unfiltered && e.id > newest)) byId.set(e.id, e);
    });
    return [...byId.values()].sort((a, b) => b.id - a.id);
  }, [first.data, older, live, filter.status, filter.channel, filter.platform, filter.q]);

  async function loadOlder() {
    const last = rows[rows.length - 1];
    if (!last || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await api.events({ ...filter, before_id: last.id, limit: PAGE });
      setOlder((o) => [...o, ...page]);
      setMore(page.length === PAGE);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Couldn't load older activity");
    } finally {
      setLoadingMore(false);
    }
  }

  const filtered = Boolean(filter.status || filter.channel || filter.platform || filter.q);

  return (
    <div>
      <PageHeader title="Activity" subtitle="Every message and comment the agent has seen, and what it did with each." />
      <div className="page-body space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative min-w-0 flex-1 basis-full sm:basis-48 sm:max-w-sm">
            <span className="sr-only">Search</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-3" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search messages, replies, names" className="pl-9" />
          </label>
          <Select label="Status" value={search.status ?? "all"} className="min-w-36 flex-1 sm:w-44 sm:flex-none"
            onChange={(v) => navigate({ search: (p) => ({ ...p, status: v === "all" ? undefined : v }) })}
            options={[{ value: "all", label: "All statuses" }, ...STATUS_OPTIONS]} />
          <Select label="Channel" value={search.channel ?? "all"} className="min-w-36 flex-1 sm:w-44 sm:flex-none"
            onChange={(v) => navigate({ search: (p) => ({ ...p, channel: v === "all" ? undefined : (v as Channel) }) })}
            options={[{ value: "all", label: "All channels" }, { value: "dm", label: "Direct messages" }, { value: "comment", label: "Comments" }]} />
          <Select label="Platform" value={search.platform ?? "all"} className="min-w-36 flex-1 sm:w-40 sm:flex-none"
            onChange={(v) => navigate({ search: (p) => ({ ...p, platform: v === "all" ? undefined : (v as Platform) }) })}
            options={[{ value: "all", label: "All platforms" }, { value: "facebook", label: "Facebook" }, { value: "instagram", label: "Instagram" }]} />
          {filtered && (
            <Button variant="ghost" size="sm" icon={<X />} onClick={() => { setQ(""); navigate({ search: {} }); }}>Clear</Button>
          )}
        </div>
        {first.isError && (
          <QueryError title="Couldn't load activity" error={first.error}
            retrying={first.isFetching} onRetry={() => first.refetch()} />
        )}
        <Card className="overflow-hidden">
          {first.isPending ? (
            <EventListSkeleton rows={8} />
          ) : rows.length === 0 ? (first.isError ? (
            <p className="px-4 py-8 text-center text-sm text-ink-3">Nothing loaded — use Retry above.</p>
          ) : (
            <Empty icon={<SearchX />} title="Nothing found"
              hint={filtered ? "Try a different search or filter." : "No messages or comments yet."} />
          )) : (
            <EventList events={rows} />
          )}
        </Card>
        {more && rows.length >= PAGE && (
          <div className="flex justify-center">
            <Button size="sm" loading={loadingMore} onClick={loadOlder}>Load older</Button>
          </div>
        )}
      </div>
    </div>
  );
}
