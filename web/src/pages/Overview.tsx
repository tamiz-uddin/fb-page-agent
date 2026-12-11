import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, Bot, Clock, Inbox, MessagesSquare, Radio, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { ActivityChart } from "@/components/app/ActivityChart";
import { EventList, EventListSkeleton, PageHeader } from "@/components/app/EventList";
import { Sparkline } from "@/components/app/Sparkline";
import { STATUS } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Empty, Skeleton } from "@/components/ui/misc";
import type { Status } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMs } from "@/lib/format";
import { useLive } from "@/lib/live";
import { healthQuery, statsQuery } from "@/lib/queries";
import { cn } from "@/lib/utils";

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function Overview() {
  const { user } = useAuth();
  const { events } = useLive();
  const { data: stats } = useQuery(statsQuery);
  const { data: health } = useQuery(healthQuery);

  const rate = stats?.auto_handled_rate_24h;
  const problems = health
    ? [!health.token.ok || (health.token.missing_scopes?.length ?? 0) > 0, !health.webhook.ok].filter(Boolean).length
    : 0;
  const hourlyTotals = stats?.hourly_24h.map((h) => h.messenger + h.comment) ?? [];
  const today = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });

  return (
    <div className="pb-12">
      <PageHeader
        title={`${greeting()}, ${user ?? ""}`}
        subtitle={`${today}. Here is what your agent has been doing.`}
        right={
          <Button asChild variant="secondary" size="md">
            <Link to="/inbox"><Inbox className="size-4" />Open inbox<ArrowRight className="size-4" /></Link>
          </Button>
        }
      />
      <div className="space-y-6 px-4 lg:px-8">
        {problems > 0 && (
          <Link to="/settings"
            className="group flex items-center gap-3 rounded-xl border border-warning/30 bg-warning/8 px-4 py-3 text-sm transition-colors hover:bg-warning/12">
            <TriangleAlert className="size-4 shrink-0 text-warning" />
            <span className="flex-1 text-ink">
              <strong className="font-medium">Setup needs attention.</strong>{" "}
              <span className="text-ink-2">{problems === 1 ? "One connection check is" : "Some connection checks are"} failing.</span>
            </span>
            <span className="inline-flex items-center gap-1 text-xs text-ink-2 group-hover:text-ink">Open settings<ArrowRight className="size-3.5" /></span>
          </Link>
        )}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Kpi icon={<MessagesSquare />} tint="accent" label="Conversations, 24h" value={stats?.total_24h}
            sub={stats ? `${stats.total_7d} in the last 7 days` : undefined}
            chart={<Sparkline values={hourlyTotals} />} />
          <Kpi icon={<Bot />} tint="good" label="Handled by agent"
            value={rate == null ? (stats ? "—" : undefined) : `${Math.round(rate * 100)}%`}
            sub="replied, hidden or ignored"
            chart={rate != null ? <Meter value={rate} /> : undefined} />
          <Kpi icon={<Inbox />} tint={stats && stats.needs_attention > 0 ? "warning" : "muted"} label="Needs you"
            value={stats?.needs_attention} sub="escalations, drafts and errors" to="/inbox" />
          <Kpi icon={<Clock />} tint="violet" label="Avg response"
            value={stats ? formatMs(stats.avg_latency_ms_24h) : undefined}
            sub={stats?.max_latency_ms_24h ? `slowest ${formatMs(stats.max_latency_ms_24h)}` : "last 24 hours"} />
        </div>

        <div className="grid gap-6 xl:grid-cols-5">
          <Card className="xl:col-span-3">
            <CardHeader title="Messages and comments per hour" subtitle="Last 24 hours, your local time" />
            <div className="p-5">{stats ? <ActivityChart data={stats.hourly_24h} /> : <Skeleton className="h-52" />}</div>
          </Card>

          <Card className="flex flex-col xl:col-span-2">
            <CardHeader
              icon={<Radio className="text-good" />}
              title="Live feed"
              subtitle="Newest first, updates as it happens"
              right={<Button asChild variant="ghost" size="sm"><Link to="/activity">View all</Link></Button>}
            />
            <div className="max-h-[24rem] flex-1 overflow-y-auto">
              {events.length === 0 && !stats ? (
                <EventListSkeleton rows={4} />
              ) : events.length === 0 ? (
                <Empty icon={<MessagesSquare />} title="Waiting for the first message"
                  hint="Send a message or comment to your Page. It appears here within seconds." />
              ) : (
                <EventList events={events.slice(0, 20)} dense />
              )}
            </div>
          </Card>
        </div>

        {stats && stats.total_24h > 0 && (
          <Card>
            <CardHeader title="Outcomes" subtitle="What happened to each message in the last 24 hours" />
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-b-xl bg-line sm:grid-cols-4 lg:grid-cols-8">
              {(["sent", "hidden", "ignored", "escalated", "draft", "dry_run", "error", "resolved"] as Status[]).map((s) => {
                const Icon = STATUS[s].icon;
                return (
                  <div key={s} className="bg-panel px-4 py-3.5">
                    <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-3">
                      <Icon className="size-3" aria-hidden />{STATUS[s].label}
                    </p>
                    <p className="tabular mt-1 text-xl font-semibold">{stats.by_status_24h[s] ?? 0}</p>
                  </div>
                );
              })}
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}

const TINT = {
  accent: "bg-accent/12 text-accent",
  good: "bg-good/12 text-good",
  warning: "bg-warning/12 text-warning",
  violet: "bg-violet/12 text-violet",
  muted: "bg-active text-ink-3",
};

function Kpi({ icon, tint, label, value, sub, chart, to }: {
  icon: ReactNode; tint: keyof typeof TINT; label: string; value: ReactNode | undefined; sub?: string; chart?: ReactNode; to?: "/inbox";
}) {
  const body = (
    <>
      <div className="flex items-center justify-between">
        <span className={cn("grid size-8 place-items-center rounded-lg [&_svg]:size-4", TINT[tint])}>{icon}</span>
        {chart}
      </div>
      <p className="mt-4 text-xs font-medium text-ink-3">{label}</p>
      <div className={cn("tabular mt-1 text-3xl font-semibold tracking-tight", tint === "warning" ? "text-warning" : "text-ink")}>
        {value === undefined ? <Skeleton className="h-9 w-20" /> : value}
      </div>
      {sub && <p className="mt-1 text-xs text-ink-3">{sub}</p>}
    </>
  );
  const cls = "rounded-xl border border-line bg-panel p-5 text-left shadow-card";
  return to ? (
    <Link to={to} className={cn(cls, "block transition-[border-color,transform] hover:-translate-y-px hover:border-line-strong")}>{body}</Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function Meter({ value }: { value: number }) {
  return (
    <span className="h-1.5 w-24 overflow-hidden rounded-full bg-active" role="img" aria-label={`${Math.round(value * 100)}%`}>
      <span className="block h-full rounded-full bg-good" style={{ width: `${Math.round(value * 100)}%` }} />
    </span>
  );
}
