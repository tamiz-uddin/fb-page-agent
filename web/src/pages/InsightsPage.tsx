import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { PageHeader } from "@/components/app/EventList";
import { Card, CardHeader } from "@/components/ui/card";
import { QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type Insights } from "@/lib/api";
import { formatMs } from "@/lib/format";
import { keys } from "@/lib/queries";

function formatWait(s: number | null) {
  if (s == null) return "—";
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

export function InsightsPage() {
  const [days, setDays] = useState<"7" | "30" | "90">("7");
  const q = useQuery({ queryKey: keys.insights(Number(days)), queryFn: () => api.insights(Number(days)) });
  const d = q.data;

  return (
    <div>
      <PageHeader title="Insights" subtitle="How the assistant and you are doing."
        right={<Segmented label="Period" value={days} onChange={setDays}
          options={[{ value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" }]} />} />
      <div className="page-body space-y-4">
        {q.isError && (
          <QueryError title="Couldn't load insights" error={q.error}
            retrying={q.isFetching} onRetry={() => q.refetch()} />
        )}
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          <Tile label="Messages and comments" value={d?.total ?? (q.isError ? "—" : undefined)} sub={d && `from ${d.people} people`} />
          <Tile label="Handled by the agent" value={d ? (d.auto_rate == null ? "—" : `${Math.round(d.auto_rate * 100)}%`) : q.isError ? "—" : undefined}
            sub={d && `${d.agent_handled} by the agent · ${d.human_handled} by you`} />
          <Tile label="Agent's typical time" value={d ? formatMs(d.median_agent_ms) : q.isError ? "—" : undefined} sub="median, to decide and send" />
          <Tile label="Your typical wait" value={d ? formatWait(d.median_human_wait_s) : q.isError ? "—" : undefined} sub="median, message to your reply" />
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader title="What people ask about" subtitle="Topic chosen by the agent for each message" />
            <div className="p-4">{d ? <Bars data={d.by_topic} empty="No messages in this period." /> : q.isError ? <p className="text-sm text-ink-3">No data — see the error above.</p> : <Skeleton className="h-40" />}</div>
          </Card>
          <Card>
            <CardHeader title="Handed to you" subtitle="Topics the agent could not or may not answer. Add answers in Knowledge." />
            <div className="p-4">{d ? <Bars data={d.escalated_topics} empty="Nothing was handed to you." /> : q.isError ? <p className="text-sm text-ink-3">No data — see the error above.</p> : <Skeleton className="h-40" />}</div>
          </Card>
        </div>

        <Card>
          <CardHeader title="How people feel" subtitle="Main emotion in each message, as read by the agent" />
          <div className="p-4">{d ? <Bars data={d.by_emotion} empty="No messages in this period." /> : q.isError ? <p className="text-sm text-ink-3">No data — see the error above.</p> : <Skeleton className="h-32" />}</div>
        </Card>

        <Card>
          <CardHeader title="Busiest hours" subtitle="Messages and comments by hour of day (server time)" />
          <div className="p-4">{d ? <Hours data={d} /> : q.isError ? <p className="text-sm text-ink-3">No data — see the error above.</p> : <Skeleton className="h-40" />}</div>
        </Card>

        <Card>
          <CardHeader title="By weekday" />
          <div className="p-4">{d ? <Bars data={d.by_weekday} keepOrder empty="No messages in this period." /> : q.isError ? <p className="text-sm text-ink-3">No data — see the error above.</p> : <Skeleton className="h-32" />}</div>
        </Card>

        {d && d.edited_drafts > 0 && (
          <p className="text-sm text-ink-3">You rewrote {d.edited_drafts} of the agent's drafts in this period. Each one teaches it your voice.</p>
        )}
      </div>
    </div>
  );
}

function Tile({ label, value, sub }: { label: string; value: number | string | undefined; sub?: string | false }) {
  return (
    <Card className="px-4 py-3">
      <p className="text-xs text-ink-3">{label}</p>
      {value === undefined ? <Skeleton className="mt-2 h-7 w-20" /> : <p className="tabular mt-1 text-xl font-semibold">{value}</p>}
      {sub && <p className="mt-1 text-xs text-ink-3">{sub}</p>}
    </Card>
  );
}

function Bars({ data, empty, keepOrder }: { data: Record<string, number>; empty: string; keepOrder?: boolean }) {
  const entries = Object.entries(data);
  if (!entries.some(([, n]) => n > 0)) return <p className="text-sm text-ink-3">{empty}</p>;
  const rows = keepOrder ? entries : entries.sort((a, b) => b[1] - a[1]);
  const max = Math.max(...rows.map(([, n]) => n));
  return (
    <ul className="space-y-2">
      {rows.map(([label, n]) => (
        <li key={label} className="grid grid-cols-[5.25rem_minmax(0,1fr)_2.25rem] items-center gap-2.5 sm:grid-cols-[7rem_minmax(0,1fr)_2.5rem] sm:gap-3 text-sm">
          <span className="truncate capitalize text-ink-2">{label}</span>
          <span className="h-2.5 overflow-hidden rounded-full bg-panel-2">
            <span className="block h-full rounded-full" style={{ width: `${(n / max) * 100}%`, background: "var(--color-series-dm)" }} />
          </span>
          <span className="tabular text-right text-ink-2">{n}</span>
        </li>
      ))}
    </ul>
  );
}

function Hours({ data }: { data: Insights }) {
  const max = Math.max(1, ...data.by_hour);
  if (!data.by_hour.some(Boolean)) return <p className="text-sm text-ink-3">No messages in this period.</p>;
  return (
    <div>
      <div className="flex h-36 items-end gap-1" role="img"
        aria-label={`Messages by hour. Busiest: ${data.by_hour.indexOf(Math.max(...data.by_hour))}:00`}>
        {data.by_hour.map((n, h) => (
          <div key={h} className="group relative flex h-full flex-1 flex-col justify-end">
            <span className="pointer-events-none absolute -top-4 left-1/2 hidden -translate-x-1/2 text-[11px] tabular text-ink-2 group-hover:block">{n}</span>
            <span className="block w-full rounded-t-sm" title={`${h}:00 — ${n}`}
              style={{ height: `${Math.max(n ? 4 : 1, (n / max) * 100)}%`, background: n ? "var(--color-series-dm)" : "var(--color-line)" }} />
          </div>
        ))}
      </div>
      <div className="mt-1.5 flex justify-between text-[11px] text-ink-3 tabular"><span>0:00</span><span>6:00</span><span>12:00</span><span>18:00</span><span>23:00</span></div>
    </div>
  );
}
