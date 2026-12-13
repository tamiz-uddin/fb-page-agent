import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Cable, CheckCircle2, Cpu, Eye, FlaskConical, Monitor, Moon, RefreshCw, ShieldCheck, SlidersHorizontal, Sun, XCircle, Zap } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { SecurityCard } from "@/components/app/SecurityCard";
import { TelegramCard } from "@/components/app/TelegramCard";
import { AssistantCard } from "@/components/app/AssistantCard";
import { AIProviderCard } from "@/components/app/AIProviderCard";
import { MediaCard } from "@/components/app/MediaCard";
import { ReplyTimingCard } from "@/components/app/ReplyTimingCard";
import { LegalCard } from "@/components/app/LegalCard";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type Health, type Mode } from "@/lib/api";
import { fullTime, shortDate } from "@/lib/format";
import { healthQuery, keys, settingsQuery, useSetMode } from "@/lib/queries";
import { useTheme, type ThemePref } from "@/lib/theme";
import { cn } from "@/lib/utils";

const MODES: { value: Mode; title: string; body: string; icon: typeof Zap; tone: string }[] = [
  { value: "auto", title: "Auto-reply", icon: Zap, tone: "text-good bg-good/12",
    body: "Personal DMs are always answered, based on relationship and mood — sensitive ones are flagged for you after sending. Spam is hidden." },
  { value: "review", title: "Review first", icon: Eye, tone: "text-violet bg-violet/12",
    body: "Writes drafts. Nothing is sent until you approve it." },
  { value: "dry_run", title: "Dry run", icon: FlaskConical, tone: "text-ink-2 bg-active",
    body: "Decides but never sends. Watch its behaviour safely." },
];

const DAY = 86400;

const TABS = [
  { id: "general", label: "General", icon: SlidersHorizontal },
  { id: "ai", label: "AI model", icon: Cpu },
  { id: "assistant", label: "Assistant", icon: Bot },
  { id: "connections", label: "Connections", icon: Cable },
  { id: "security", label: "Security", icon: ShieldCheck },
] as const;
type TabId = (typeof TABS)[number]["id"];

function initialTab(): TabId {
  const h = window.location.hash.slice(1);
  return (TABS.find((t) => t.id === h)?.id ?? "general") as TabId;
}

export function SettingsPage() {
  const [tab, setTab] = useState<TabId>(initialTab);
  useEffect(() => {
    const follow = () => setTab(initialTab());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);
  const choose = (id: TabId) => {
    setTab(id);
    window.history.replaceState(null, "", `#${id}`);
  };

  return (
    <div>
      <PageHeader title="Settings" subtitle="How the agent behaves, which AI it uses, and its connections." />
      <div className="page-body flex flex-col gap-4 lg:flex-row">
        <nav aria-label="Settings sections"
          className="flex shrink-0 flex-wrap gap-1 lg:sticky lg:top-4 lg:w-44 lg:flex-col lg:flex-nowrap lg:self-start">
          {TABS.map((t) => (
            <button key={t.id} onClick={() => choose(t.id)} aria-current={tab === t.id ? "page" : undefined}
              className={cn("flex min-h-10 items-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-sm transition-colors lg:min-h-9 lg:py-1.5",
                tab === t.id ? "bg-active font-medium text-ink" : "text-ink-3 hover:bg-hover hover:text-ink")}>
              <t.icon className="size-4" />{t.label}
            </button>
          ))}
        </nav>
        <div className="min-w-0 max-w-3xl flex-1 space-y-4">
          {tab === "general" && <><GeneralTab /><LegalCard /></>}
          {tab === "ai" && <><AIProviderCard /><MediaCard /></>}
          {tab === "assistant" && <><ReplyTimingCard /><AssistantCard /></>}
          {tab === "connections" && <><HealthCard /><TelegramCard /></>}
          {tab === "security" && <SecurityCard />}
        </div>
      </div>
    </div>
  );
}

function GeneralTab() {
  const settings = useQuery(settingsQuery);
  const setMode = useSetMode();
  const { pref, setPref } = useTheme();
  const mode = settings.data?.mode;
  const current = MODES.find((m) => m.value === mode);

  return (
    <Card>
      {settings.isError && (
        <div className="p-4 pb-0">
          <QueryError title="Couldn't load settings" error={settings.error}
            retrying={settings.isFetching} onRetry={() => settings.refetch()} />
        </div>
      )}
      <div className="divide-y divide-line">
        <SettingRow title="Agent mode" hint={current?.body ?? "Takes effect on the next message."}>
          <div role="radiogroup" aria-label="Agent mode" className="inline-flex max-w-full flex-wrap gap-0.5 rounded-lg border border-line bg-panel-2 p-0.5">
            {MODES.map((m) => {
              const active = mode === m.value;
              return (
                <button key={m.value} role="radio" aria-checked={active} disabled={setMode.isPending || !mode}
                  onClick={() => !active && setMode.mutate(m.value)}
                  className={cn("inline-flex min-h-9 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm transition-colors sm:min-h-8 sm:px-3",
                    active ? "bg-panel text-ink shadow-card" : "text-ink-3 hover:text-ink")}>
                  <m.icon className={cn("size-3.5", active && m.tone.split(" ")[0])} />{m.title}
                </button>
              );
            })}
          </div>
        </SettingRow>
        <SettingRow title="Theme" hint="Saved in this browser.">
          <Segmented<ThemePref> label="Theme" value={pref} onChange={setPref} className="flex-wrap"
            options={[
              { value: "dark", label: <><Moon className="size-4" />Dark</> },
              { value: "light", label: <><Sun className="size-4" />Light</> },
              { value: "system", label: <><Monitor className="size-4" />System</> },
            ]} />
        </SettingRow>
        <SettingRow title="Page ID" hint="The Facebook Page this agent answers for.">
          <span className="break-all font-mono text-sm text-ink-2">{settings.data?.page_id ?? "…"}</span>
        </SettingRow>
        <SettingRow title="Message history" hint="Older messages are deleted automatically.">
          <span className="text-sm text-ink-2">{settings.data ? `${settings.data.retention_days} days` : "…"}</span>
        </SettingRow>
      </div>
    </Card>
  );
}

function SettingRow({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2.5 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center sm:gap-4">
      <div className="min-w-0 sm:flex-1 sm:basis-36">
        <p className="break-words text-sm font-medium">{title}</p>
        {hint && <p className="mt-0.5 break-words text-xs text-ink-3">{hint}</p>}
      </div>
      <div className="min-w-0 max-w-full sm:ml-auto">{children}</div>
    </div>
  );
}

function HealthCard() {
  const qc = useQueryClient();
  const health = useQuery(healthQuery);
  const [checking, setChecking] = useState(false);

  async function recheck() {
    if (checking) return;
    setChecking(true);
    try {
      qc.setQueryData(keys.health, await api.health(true));
      toast.success("Connection checked");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setChecking(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Connection health"
        subtitle={health.data ? `Checked ${fullTime(health.data.checked_at)}` : "Checking…"}
        right={<Button size="sm" onClick={recheck} loading={checking} icon={<RefreshCw />}>Re-check</Button>} />
      {health.isError && !health.data ? (
        <div className="p-4">
          <QueryError title="Couldn't check the connection" error={health.error}
            retrying={health.isFetching} onRetry={() => health.refetch()} />
        </div>
      ) : !health.data ? (
        <div className="space-y-3 p-4"><Skeleton className="h-5 w-1/2" /><Skeleton className="h-5 w-2/3" /></div>
      ) : (
        <HealthRows h={health.data} />
      )}
    </Card>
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
            {t.missing_scopes?.length ? <span className="block break-all text-critical">Missing permissions: {t.missing_scopes.join(", ")}</span> : null}
            {tokenWarn && <span className="block text-warning">Renew access soon: generate a new token in Graph API Explorer and update .env.</span>}
          </>
        )} />
      <Row ok={h.webhook.ok} label="Webhook subscription"
        detail={h.webhook.error ?? (
          <>
            <span className="break-all font-mono text-[11px]">{h.webhook.callback_url || "No callback URL"}</span>
            <span className="block">App fields: {h.webhook.app_fields?.join(", ") || "none"} · Page fields: {h.webhook.page_fields?.join(", ") || "none"}</span>
            {h.webhook.missing_fields?.length ? <span className="block text-critical">Missing fields (new users' first contact needs them): {h.webhook.missing_fields.join(", ")}. Run setup_page.py or add them in the Meta app.</span> : null}
            <span className="block">{h.webhook.last_at
              ? <>Last webhook from Meta: {fullTime(h.webhook.last_at)} · {h.webhook.last_items ?? 0} message(s) detected{h.webhook.last_kinds?.length ? <> · contained: {h.webhook.last_kinds.join(", ")}</> : null}</>
              : "No webhook received yet. If people message the Page and nothing arrives here, the Meta app is probably still in Development mode (only app-role accounts are delivered) or another app is the primary receiver."}</span>
            <span className="block text-ink-3">This checks the registration with Meta, not whether the address is reachable right now.</span>
          </>
        )} />
      <Row ok={h.llm.ok ?? true} label="AI model" detail={<>{h.llm.provider} · {h.llm.model || "no model chosen"}
        {h.llm.ok === false && <span className="block text-critical">No API key saved. Add one under Settings → AI model.</span>}</>} />
    </dl>
  );
}

function Row({ ok, warn, label, detail }: { ok: boolean; warn?: boolean; label: string; detail: ReactNode }) {
  const state = !ok ? "bad" : warn ? "warn" : "ok";
  return (
    <div className="flex items-start gap-3 px-4 py-3">
      {state === "bad"
        ? <XCircle className="mt-0.5 size-4 shrink-0 text-critical" aria-hidden />
        : <CheckCircle2 className={cn("mt-0.5 size-4 shrink-0", state === "warn" ? "text-warning" : "text-good")} aria-hidden />}
      <div className="min-w-0 flex-1">
        <dt className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
          <span className="min-w-0 break-words">{label}</span>
          <span className={cn("shrink-0 whitespace-nowrap rounded-full px-1.5 py-px text-[10px] font-semibold uppercase tracking-wide",
            state === "bad" ? "bg-critical/12 text-critical" : state === "warn" ? "bg-warning/12 text-warning" : "bg-good/12 text-good")}>
            {state === "bad" ? "Needs attention" : state === "warn" ? "Expiring" : "OK"}
          </span>
        </dt>
        <dd className="mt-1 break-words text-xs leading-relaxed text-ink-3">{detail}</dd>
      </div>
    </div>
  );
}
