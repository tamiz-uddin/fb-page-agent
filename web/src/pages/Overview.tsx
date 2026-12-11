import { AlertTriangle, Bot, Clock, Inbox, MessagesSquare, Radio } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, type Health, type Stats } from "../api";
import { ActivityChart } from "../components/ActivityChart";
import { EventList } from "../components/EventList";
import { PageHeader, type Route } from "../components/Layout";
import { Card, CardHeader, Empty, Skeleton, cx, formatMs } from "../components/ui";
import { useLive } from "../live";

export function Overview({ onOpen, navigate }: { onOpen: (id: number) => void; navigate: (r: Route) => void }) {
  const { events, version } = useLive();
  const [stats, setStats] = useState<Stats | null>(null);
  const [health, setHealth] = useState<Health | null>(null);

  // Refetch stats when live events change (debounced).
  useEffect(() => {
    const t = setTimeout(() => api.stats().then(setStats).catch(() => {}), 400);
    return () => clearTimeout(t);
  }, [version]);
  useEffect(() => {
    api.health().then(setHealth).catch(() => {});
  }, []);

  const rate = stats?.auto_handled_rate_24h;
  const problems = health ? [!health.token.ok || (health.token.missing_scopes?.length ?? 0) > 0, !health.webhook.ok].filter(Boolean).length : 0;

  return (
    <div className="pb-10">
      <PageHeader title="Overview" subtitle="What the agent has been doing on your Page, as it happens." />
      <div className="space-y-6 px-6 lg:px-8">
        {problems > 0 && (
          <button onClick={() => navigate("/settings")}
            className="flex w-full items-center gap-3 rounded-xl border border-warning/30 bg-warning/[0.07] px-4 py-3 text-left text-sm">
            <AlertTriangle className="size-4 shrink-0 text-warning" />
            <span className="flex-1 text-ink">Setup needs attention: {problems === 1 ? "one check is" : "some checks are"} failing.</span>
            <span className="text-xs text-ink-2">Open Settings →</span>
          </button>
        )}

        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
          <Kpi icon={<MessagesSquare className="size-4" />} label="Events, last 24h" value={stats?.total_24h}
            sub={stats ? `${stats.total_7d} in 7 days` : undefined} />
          <Kpi icon={<Bot className="size-4" />} label="Handled by agent"
            value={rate == null ? (stats ? "—" : undefined) : `${Math.round(rate * 100)}%`}
            sub="replied, hidden or ignored" />
          <Kpi icon={<Inbox className="size-4" />} label="Needs attention" value={stats?.needs_attention}
            sub="escalated, drafts, errors" tone={stats && stats.needs_attention > 0 ? "warn" : undefined}
            onClick={() => navigate("/inbox")} />
          <Kpi icon={<Clock className="size-4" />} label="Avg response time" value={stats ? formatMs(stats.avg_latency_ms_24h) : undefined}
            sub={stats?.max_latency_ms_24h ? `slowest ${formatMs(stats.max_latency_ms_24h)}` : "last 24h"} />
        </div>

        <div className="grid gap-6 xl:grid-cols-5">
          <Card className="xl:col-span-3">
            <CardHeader title="Messages and comments per hour" subtitle="Last 24 hours, your local time" />
            <div className="p-5">{stats ? <ActivityChart data={stats.hourly_24h} /> : <Skeleton className="h-52" />}</div>
          </Card>

          <Card className="flex flex-col xl:col-span-2">
            <CardHeader
              title={<span className="inline-flex items-center gap-2"><Radio className="size-3.5 text-good" />Live feed</span>}
              subtitle="Newest first"
              right={<button onClick={() => navigate("/activity")} className="text-xs text-ink-3 hover:text-ink">View all</button>}
            />
            <div className="max-h-[22rem] flex-1 overflow-y-auto">
              {events.length === 0 ? (
                <Empty icon={<MessagesSquare className="size-5" />} title="Waiting for the first message"
                  hint="Send a message or comment to your Page. It will appear here within seconds." />
              ) : (
                <EventList events={events.slice(0, 20)} onOpen={onOpen} dense />
              )}
            </div>
          </Card>
        </div>

        {stats && stats.total_24h > 0 && (
          <Card>
            <CardHeader title="Outcomes, last 24 hours" />
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-b-xl bg-line sm:grid-cols-4 lg:grid-cols-8">
              {(["sent", "hidden", "ignored", "escalated", "draft", "dry_run", "error", "resolved"] as const).map((s) => (
                <div key={s} className="bg-panel px-4 py-3">
                  <p className="text-[11px] uppercase tracking-wide text-ink-3">{LABEL[s]}</p>
                  <p className="mt-1 text-lg font-semibold">{stats.by_status_24h[s] ?? 0}</p>
                </div>
              ))}
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}

const LABEL = {
  sent: "Replied", hidden: "Hidden", ignored: "Ignored", escalated: "Needs human",
  draft: "Drafts", dry_run: "Dry run", error: "Errors", resolved: "Resolved",
};

function Kpi({ icon, label, value, sub, tone, onClick }: {
  icon: ReactNode; label: string; value: ReactNode | undefined; sub?: string; tone?: "warn"; onClick?: () => void;
}) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag onClick={onClick}
      className={cx("rounded-xl border border-line bg-panel p-4 text-left", onClick && "transition-colors hover:border-line-strong")}>
      <div className="flex items-center gap-2 text-xs text-ink-3">{icon}{label}</div>
      <div className={cx("mt-2 text-2xl font-semibold tracking-tight", tone === "warn" ? "text-warning" : "text-ink")}>
        {value === undefined ? <Skeleton className="h-8 w-16" /> : value}
      </div>
      {sub && <p className="mt-1 text-xs text-ink-3">{sub}</p>}
    </Tag>
  );
}
