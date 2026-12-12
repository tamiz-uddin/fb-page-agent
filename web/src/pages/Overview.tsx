import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, Bot, Clock, Eye, HandHeart, Inbox, MessagesSquare, Radio, RefreshCw, ShieldCheck, Sparkles, TriangleAlert, X } from "lucide-react";
import type { ReactNode } from "react";
import { ActivityChart } from "@/components/app/ActivityChart";
import { EventList, EventListSkeleton, PageHeader } from "@/components/app/EventList";
import { Sparkline } from "@/components/app/Sparkline";
import { senderName, STATUS, StatusBadge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Empty, QueryError, Skeleton } from "@/components/ui/misc";
import { api, type ProactiveSuggestion, type Status } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMs, timeAgo } from "@/lib/format";
import { useLive } from "@/lib/live";
import { healthQuery, keys, proactiveQuery, statsQuery } from "@/lib/queries";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { useOpenEvent } from "@/router";

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function Overview() {
  const { user } = useAuth();
  const { events } = useLive();
  const statsQ = useQuery(statsQuery);
  const healthQ = useQuery(healthQuery);
  const followupsQ = useQuery({ queryKey: keys.followups, queryFn: api.followups, refetchInterval: 60_000 });
  const proactiveQ = useQuery(proactiveQuery);
  const shadowQ = useQuery({ queryKey: keys.shadow, queryFn: api.shadow, refetchInterval: 60_000 });
  const { data: stats } = statsQ;
  const { data: health } = healthQ;
  const { data: followups } = followupsQ;
  const { data: proactive } = proactiveQ;
  const { data: shadow } = shadowQ;
  const openEvent = useOpenEvent();
  const qc = useQueryClient();
  const accept = useMutation({
    mutationFn: (s: ProactiveSuggestion) => api.acceptProactive(s.contact_id, s.draft),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.proactive });
      qc.invalidateQueries({ queryKey: ["events"] });
      toast.success("Draft created in the Inbox — you approve and send it");
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const dismiss = useMutation({
    mutationFn: (s: { contact_id: number; fact_id?: number | null }) => api.dismissProactive(s.contact_id, s.fact_id),
    onSuccess: (p) => qc.setQueryData(keys.proactive, p),
    onError: (e: Error) => toast.error(e.message),
  });
  const refreshProactive = useMutation({
    mutationFn: () => api.refreshProactive(),
    onSuccess: (p) => qc.setQueryData(keys.proactive, p),
    onError: (e: Error) => toast.error(e.message),
  });

  const rate = stats?.auto_handled_rate_24h;
  const problems = health
    ? [!health.token.ok || (health.token.missing_scopes?.length ?? 0) > 0, !health.webhook.ok].filter(Boolean).length
    : 0;
  const hourlyTotals = stats?.hourly_24h.map((h) => h.dm + h.comment) ?? [];
  const today = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });

  return (
    <div>
      <PageHeader
        title={`${greeting()}, ${user ?? ""}`}
        subtitle={`${today}. Here is what your agent has been doing.`}
        right={
          <Button asChild variant="secondary" size="md">
            <Link to="/inbox"><Inbox className="size-4" />Open inbox<ArrowRight className="size-4" /></Link>
          </Button>
        }
      />
      <div className="page-body space-y-4">
        {statsQ.isError && (
          <QueryError title="Couldn't load today's numbers" error={statsQ.error}
            retrying={statsQ.isFetching} onRetry={() => statsQ.refetch()} />
        )}
        {healthQ.isError && (
          <QueryError title="Couldn't check the connection" error={healthQ.error}
            retrying={healthQ.isFetching} onRetry={() => healthQ.refetch()} />
        )}
        {followupsQ.isError && (
          <QueryError title="Couldn't load follow-ups" error={followupsQ.error}
            retrying={followupsQ.isFetching} onRetry={() => followupsQ.refetch()} />
        )}
        {proactiveQ.isError && (
          <QueryError title="Couldn't load message ideas" error={proactiveQ.error}
            retrying={proactiveQ.isFetching} onRetry={() => proactiveQ.refetch()} />
        )}
        {shadowQ.isError && (
          <QueryError title="Couldn't load shadow mode" error={shadowQ.error}
            retrying={shadowQ.isFetching} onRetry={() => shadowQ.refetch()} />
        )}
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

        {followups && followups.length > 0 && (
          <Card>
            <CardHeader icon={<HandHeart className="text-warning" />} title="You promised to get back"
              subtitle="The agent sent a holding reply — these people are still waiting for your real answer."
              right={<Button asChild variant="ghost" size="sm"><Link to="/inbox">Open inbox</Link></Button>} />
            <ul className="divide-y divide-line">
              {followups.slice(0, 8).map((e) => (
                <li key={e.id}>
                  <button onClick={() => openEvent(e.id)} className="flex w-full items-center gap-3 px-4 py-2 text-left text-sm hover:bg-hover">
                    <span className="min-w-0 flex-1 truncate">{e.contact?.name ?? senderName(e)}: {e.text}</span>
                    <span className="hidden max-w-72 truncate text-xs text-ink-3 sm:block">↳ {e.reply}</span>
                    <StatusBadge status={e.status} />
                    <span className="shrink-0 text-xs text-ink-3">{timeAgo(e.updated_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {proactive && proactive.suggestions.length > 0 && (
          <Card>
            <CardHeader icon={<Sparkles className="text-accent" />} title="Worth a message?"
              subtitle={`Ideas from what the agent remembers${proactive.generated_at ? ` · generated ${timeAgo(proactive.generated_at)}` : ""}. Accepting creates a draft in the Inbox — you send it.`}
              right={<Button size="sm" variant="ghost" icon={<RefreshCw />} loading={refreshProactive.isPending}
                disabled={accept.isPending || dismiss.isPending}
                onClick={() => refreshProactive.mutate()}>Refresh</Button>} />
            <ul className="divide-y divide-line">
              {proactive.suggestions.map((s) => (
                <li key={s.contact_id} className="flex items-start gap-3 px-4 py-2 text-sm">
                  <span className="min-w-0 flex-1">
                    <span className="font-medium">{s.name ?? `Person #${s.contact_id}`}</span>
                    <span className="text-ink-3"> · {s.occasion}</span>
                    <span className="mt-0.5 block whitespace-pre-wrap text-xs text-ink-2">{s.draft}</span>
                  </span>
                  <Button size="sm" variant="primary"
                    loading={accept.isPending && accept.variables?.contact_id === s.contact_id}
                    disabled={accept.isPending || dismiss.isPending || refreshProactive.isPending}
                    onClick={() => accept.mutate(s)}>Create draft</Button>
                  <button aria-label="Dismiss" disabled={accept.isPending || dismiss.isPending || refreshProactive.isPending}
                    onClick={() => dismiss.mutate(s)}
                    className="grid size-8 shrink-0 place-items-center rounded-md text-ink-3 hover:bg-hover hover:text-critical disabled:pointer-events-none disabled:opacity-50">
                    <X className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {shadow && (shadow.proposed.length > 0 || shadow.corrected.length > 0) && (
          <Card>
            <CardHeader icon={<Eye className="text-ink-2" />} title="Shadow mode"
              subtitle="What the agent would say in dry run (proposed), and where you sent something different (corrected)." />
            <ul className="divide-y divide-line">
              {shadow.proposed.slice(0, 5).map((e) => (
                <li key={`p${e.id}`}>
                  <button onClick={() => openEvent(e.id)} className="flex w-full items-center gap-3 px-4 py-2 text-left text-sm hover:bg-hover">
                    <span className="min-w-0 flex-1 truncate">{e.text} <span className="text-ink-3">→ {e.reply}</span></span>
                    <StatusBadge status={e.status} />
                  </button>
                </li>
              ))}
              {shadow.corrected.slice(0, 5).map((e) => (
                <li key={`c${e.id}`}>
                  <button onClick={() => openEvent(e.id)} className="flex w-full items-center gap-3 px-4 py-2 text-left text-sm hover:bg-hover">
                    <span className="min-w-0 flex-1 truncate">
                      <span className="text-ink-3 line-through">{e.draft}</span> <span>→ {e.reply}</span>
                    </span>
                    <StatusBadge status={e.status} />
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {stats && stats.critic_24h.checked > 0 && (
          <Card>
            <CardHeader icon={<ShieldCheck className="text-info" />} title="Self-check critic"
              subtitle="Replies checked before auto-sending in the last 24 hours. Caught = revised once, or held for you instead of sending." />
            <div className="flex flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3 text-sm">
              <span><strong className="tabular text-lg">{stats.critic_24h.checked}</strong> <span className="text-ink-3">checked</span></span>
              <span><strong className="tabular text-lg">{stats.critic_24h.revised}</strong> <span className="text-ink-3">revised</span></span>
              <span><strong className="tabular text-lg">{stats.critic_24h.escalated}</strong> <span className="text-ink-3">held for you</span></span>
              <span><strong className="tabular text-lg">{stats.critic_24h.catch_rate == null ? "—" : `${Math.round(stats.critic_24h.catch_rate * 100)}%`}</strong> <span className="text-ink-3">catch rate</span></span>
              <Link to="/activity" className="ml-auto inline-flex items-center gap-1 text-xs text-accent hover:underline">
                See in Activity<ArrowRight className="size-3.5" />
              </Link>
            </div>
          </Card>
        )}

        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          <Kpi icon={<MessagesSquare />} tint="accent" label="Conversations, 24h"
            value={stats?.total_24h ?? (statsQ.isError ? "—" : undefined)}
            sub={stats ? `${stats.total_7d} in the last 7 days` : undefined}
            chart={<Sparkline values={hourlyTotals} />} />
          <Kpi icon={<Bot />} tint="good" label="Handled by agent"
            value={rate == null ? (stats || statsQ.isError ? "—" : undefined) : `${Math.round(rate * 100)}%`}
            sub="replied, hidden or ignored"
            chart={rate != null ? <Meter value={rate} /> : undefined} />
          <Kpi icon={<Inbox />} tint={stats && stats.needs_attention > 0 ? "warning" : "muted"} label="Needs you"
            value={stats?.needs_attention ?? (statsQ.isError ? "—" : undefined)} sub="escalations, drafts and errors" to="/inbox" />
          <Kpi icon={<Clock />} tint="violet" label="Avg response"
            value={stats ? formatMs(stats.avg_latency_ms_24h) : statsQ.isError ? "—" : undefined}
            sub={stats?.max_latency_ms_24h ? `slowest ${formatMs(stats.max_latency_ms_24h)}` : "last 24 hours"} />
        </div>

        <div className="grid gap-4 xl:grid-cols-5">
          <Card className="xl:col-span-3">
            <CardHeader title="Direct messages and comments per hour" subtitle="Last 24 hours, your local time" />
            <div className="p-4">{stats ? <ActivityChart data={stats.hourly_24h} />
              : statsQ.isError ? <p className="text-sm text-ink-3">No data — see the error above.</p>
              : <Skeleton className="h-52" />}</div>
          </Card>

          <Card className="flex flex-col xl:col-span-2">
            <CardHeader
              icon={<Radio className="text-good" />}
              title="Live feed"
              subtitle="Newest first, updates as it happens"
              right={<Button asChild variant="ghost" size="sm"><Link to="/activity">View all</Link></Button>}
            />
            <div className="max-h-[24rem] flex-1 overflow-y-auto">
              {events.length === 0 && !stats && !statsQ.isError ? (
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
  const cls = "rounded-xl border border-line bg-panel p-4 text-left shadow-card";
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
