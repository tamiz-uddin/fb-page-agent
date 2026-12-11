import { Search, SearchX } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type AgentEvent, type Channel } from "../api";
import { EventList } from "../components/EventList";
import { PageHeader } from "../components/Layout";
import { Button, Card, Empty, STATUS_OPTIONS } from "../components/ui";
import { useLive } from "../live";

const PAGE = 50;

export function ActivityPage({ onOpen }: { onOpen: (id: number) => void }) {
  const { events: live } = useLive();
  const [status, setStatus] = useState("");
  const [channel, setChannel] = useState<Channel | "">("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<AgentEvent[]>([]);
  const [more, setMore] = useState(true);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const load = useCallback(async (before?: number) => {
    setLoading(true);
    try {
      const page = await api.events({ status, channel, q: query, before_id: before, limit: PAGE });
      setRows((prev) => (before ? [...prev, ...page] : page));
      setMore(page.length === PAGE);
    } finally {
      setLoading(false);
    }
  }, [status, channel, query]);

  useEffect(() => {
    load().catch(() => {});
  }, [load]);

  // Merge live updates into the loaded rows when no filter would exclude them.
  const merged = useMemo(() => {
    const byId = new Map(rows.map((r) => [r.id, r]));
    const filtered = !status && !channel && !query;
    live.forEach((e) => {
      if (byId.has(e.id)) byId.set(e.id, e);
      else if (filtered && rows.length && e.id > rows[0].id) byId.set(e.id, e);
    });
    return [...byId.values()].sort((a, b) => b.id - a.id);
  }, [rows, live, status, channel, query]);

  return (
    <div className="pb-10">
      <PageHeader title="Activity" subtitle="Every message and comment the agent has seen, with what it did." />
      <div className="space-y-4 px-6 lg:px-8">
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative min-w-56 flex-1 sm:flex-none">
            <span className="sr-only">Search</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-3" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search text, replies, names"
              className="h-9 w-full rounded-lg border border-line bg-panel pl-9 pr-3 text-sm outline-none placeholder:text-ink-3 focus:border-accent sm:w-72" />
          </label>
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"
            className="h-9 rounded-lg border border-line bg-panel px-3 text-sm text-ink outline-none focus:border-accent">
            <option value="">All statuses</option>
            {STATUS_OPTIONS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          <select value={channel} onChange={(e) => setChannel(e.target.value as Channel | "")} aria-label="Channel"
            className="h-9 rounded-lg border border-line bg-panel px-3 text-sm text-ink outline-none focus:border-accent">
            <option value="">All channels</option>
            <option value="messenger">Messenger</option>
            <option value="comment">Comments</option>
          </select>
        </div>
        <Card>
          {merged.length === 0 && !loading ? (
            <Empty icon={<SearchX className="size-5" />} title="Nothing found"
              hint={status || channel || query ? "Try a different filter." : "No messages or comments yet."} />
          ) : (
            <EventList events={merged} onOpen={onOpen} />
          )}
        </Card>
        {more && merged.length > 0 && (
          <div className="flex justify-center">
            <Button size="sm" loading={loading} onClick={() => load(merged[merged.length - 1].id)}>Load older</Button>
          </div>
        )}
      </div>
    </div>
  );
}
