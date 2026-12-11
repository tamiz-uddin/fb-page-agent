import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Eye, FlaskConical, Monitor, Moon, RefreshCw, Sun, XCircle, Zap } from "lucide-react";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { SecurityCard } from "@/components/app/SecurityCard";
import { TelegramCard } from "@/components/app/TelegramCard";
import { AssistantCard } from "@/components/app/AssistantCard";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type Health, type Mode } from "@/lib/api";
import { fullTime, shortDate } from "@/lib/format";
import { healthQuery, keys, settingsQuery, useSetMode } from "@/lib/queries";
import { useTheme, type ThemePref } from "@/lib/theme";
import { cn } from "@/lib/utils";

const MODES: { value: Mode; title: string; body: string; icon: typeof Zap; tone: string }[] = [
  { value: "auto", title: "Auto-reply", icon: Zap, tone: "text-good bg-good/12",
    body: "The agent replies and hides spam on its own. Escalations come to your inbox." },
  { value: "review", title: "Review first", icon: Eye, tone: "text-violet bg-violet/12",
    body: "The agent writes drafts. Nothing is posted until you approve it in the inbox." },
  { value: "dry_run", title: "Dry run", icon: FlaskConical, tone: "text-ink-2 bg-active",
    body: "The agent decides but never posts. Use it to watch behaviour safely." },
];

const DAY = 86400;

export function SettingsPage() {
  const qc = useQueryClient();
  const settings = useQuery(settingsQuery);
  const health = useQuery(healthQuery);
  const setMode = useSetMode();
  const { pref, setPref } = useTheme();
  const [checking, setChecking] = useState(false);
  const mode = settings.data?.mode;

  async function recheck() {
    setChecking(true);
    try {
      const h = await api.health(true);
      qc.setQueryData(keys.health, h);
      toast.success("Connection checked");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="pb-12">
      <PageHeader title="Settings" subtitle="How the agent behaves, and whether its connection to Facebook is healthy." />
      <div className="space-y-6 px-4 lg:px-8">
        <Card>
          <CardHeader title="Agent mode" subtitle="Takes effect on the next message. Everyone signed in sees the change." />
          <div className="grid gap-3 p-5 md:grid-cols-3" role="radiogroup" aria-label="Agent mode">
            {MODES.map((m) => {
              const active = mode === m.value;
              return (
                <button key={m.value} role="radio" aria-checked={active} disabled={setMode.isPending}
                  onClick={() => !active && setMode.mutate(m.value)}
                  className={cn("relative rounded-xl border p-4 text-left transition-[border-color,box-shadow,background-color]",
                    active ? "border-accent bg-accent-soft shadow-[0_0_0_3px_var(--accent-soft)]" : "border-line hover:border-line-strong hover:bg-hover")}>
                  <div className="flex items-center justify-between">
                    <span className={cn("grid size-8 place-items-center rounded-lg", m.tone)}><m.icon className="size-4" /></span>
                    <span className={cn("grid size-4 place-items-center rounded-full border", active ? "border-accent" : "border-line-strong")}>
                      {active && <span className="size-2 rounded-full bg-accent" />}
                    </span>
                  </div>
                  <p className="mt-3 text-sm font-semibold">{m.title}</p>
                  <p className="mt-1 text-xs leading-relaxed text-ink-3">{m.body}</p>
                </button>
              );
            })}
          </div>
        </Card>

        <Card>
          <CardHeader title="Connection health"
            subtitle={health.data ? `Checked ${fullTime(health.data.checked_at)}` : "Checking…"}
            right={<Button size="sm" onClick={recheck} loading={checking} icon={<RefreshCw />}>Re-check</Button>} />
          {!health.data ? (
            <div className="space-y-3 p-5"><Skeleton className="h-5 w-1/2" /><Skeleton className="h-5 w-2/3" /><Skeleton className="h-5 w-1/3" /></div>
          ) : (
            <HealthRows h={health.data} />
          )}
        </Card>

        <AssistantCard />
        <TelegramCard />
        <SecurityCard />

        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader title="Appearance" subtitle="Saved in this browser" />
            <div className="p-5">
              <Segmented<ThemePref> label="Theme" value={pref} onChange={setPref} className="w-full"
                options={[
                  { value: "dark", label: <><Moon className="size-4" />Dark</> },
                  { value: "light", label: <><Sun className="size-4" />Light</> },
                  { value: "system", label: <><Monitor className="size-4" />System</> },
                ]} />
            </div>
          </Card>
          <Card>
            <CardHeader title="Data" />
            {settings.data ? (
              <dl className="grid gap-4 p-5 text-sm sm:grid-cols-2">
                <div><dt className="text-xs text-ink-3">Page ID</dt><dd className="mt-1 font-mono text-ink-2">{settings.data.page_id}</dd></div>
                <div><dt className="text-xs text-ink-3">Message history kept for</dt><dd className="mt-1 text-ink-2">{settings.data.retention_days} days, then deleted</dd></div>
              </dl>
            ) : <div className="p-5"><Skeleton className="h-10" /></div>}
          </Card>
        </div>
      </div>
    </div>
  );
}

function HealthRows({ h }: { h: Health }) {
  const now = Date.now() / 1000;
  const t = h.token;
  const expiresSoon = (ts?: number | null) => ts != null && ts - now < 14 * DAY;
  const tokenWarn = expiresSoon(t.expires_at) || expiresSoon(t.data_access_expires_at);
  return (
    <dl className="divide-y divide-line">
      <Row ok={t.ok && !t.missing_scopes?.length} warn={tokenWarn} label="Facebook access token"
        detail={t.error ?? (
          <>
            {t.type === "PAGE" ? "Page token" : t.type === "USER" ? "User token (the Page token is derived from it)" : t.type}
            {" · "}{t.expires_at ? `expires ${shortDate(t.expires_at)}` : "does not expire"}
            {t.data_access_expires_at && <> · data access until {shortDate(t.data_access_expires_at)}</>}
            {t.missing_scopes?.length ? <span className="block text-critical">Missing permissions: {t.missing_scopes.join(", ")}</span> : null}
            {tokenWarn && <span className="block text-warning">Renew access soon: generate a new token in Graph API Explorer and update .env.</span>}
          </>
        )} />
      <Row ok={h.webhook.ok} label="Webhook subscription"
        detail={h.webhook.error ?? (
          <>
            <span className="break-all font-mono text-[11px]">{h.webhook.callback_url || "No callback URL"}</span>
            <span className="block">App fields: {h.webhook.app_fields?.join(", ") || "none"} · Page fields: {h.webhook.page_fields?.join(", ") || "none"}</span>
            <span className="block text-ink-3">This checks the registration with Meta, not whether the address is reachable right now.</span>
          </>
        )} />
      <Row ok label="Language model" detail={<>{h.llm.provider} · {h.llm.model}</>} />
    </dl>
  );
}

function Row({ ok, warn, label, detail }: { ok: boolean; warn?: boolean; label: string; detail: ReactNode }) {
  const state = !ok ? "bad" : warn ? "warn" : "ok";
  return (
    <div className="flex items-start gap-3 px-5 py-4">
      {state === "bad"
        ? <XCircle className="mt-0.5 size-4 shrink-0 text-critical" aria-hidden />
        : <CheckCircle2 className={cn("mt-0.5 size-4 shrink-0", state === "warn" ? "text-warning" : "text-good")} aria-hidden />}
      <div className="min-w-0 flex-1">
        <dt className="flex items-center gap-2 text-sm font-medium">
          {label}
          <span className={cn("rounded-full px-1.5 py-px text-[10px] font-semibold uppercase tracking-wide",
            state === "bad" ? "bg-critical/12 text-critical" : state === "warn" ? "bg-warning/12 text-warning" : "bg-good/12 text-good")}>
            {state === "bad" ? "Needs attention" : state === "warn" ? "Expiring" : "OK"}
          </span>
        </dt>
        <dd className="mt-1 break-words text-xs leading-relaxed text-ink-3">{detail}</dd>
      </div>
    </div>
  );
}
