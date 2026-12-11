import { CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, type AppSettings, type Health, type Mode } from "../api";
import { PageHeader } from "../components/Layout";
import { Button, Card, CardHeader, Skeleton, cx, fullTime } from "../components/ui";
import { useLive } from "../live";

const MODES: { value: Mode; title: string; body: string }[] = [
  { value: "auto", title: "Auto-reply", body: "The agent replies and hides spam on its own. Escalations come to your inbox." },
  { value: "review", title: "Review first", body: "The agent writes drafts. Nothing is posted until you approve it in the inbox." },
  { value: "dry_run", title: "Dry run", body: "The agent decides but never posts. Use it to watch behaviour safely." },
];

export function SettingsPage() {
  const live = useLive();
  const [s, setS] = useState<AppSettings | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [checking, setChecking] = useState(false);
  const [saving, setSaving] = useState<Mode | null>(null);

  useEffect(() => {
    api.settings().then(setS).catch(() => {});
    api.health().then(setHealth).catch(() => {});
  }, []);

  const mode = live.mode ?? s?.mode;

  async function choose(m: Mode) {
    if (m === mode) return;
    setSaving(m);
    try {
      const next = await api.setMode(m);
      setS(next);
      live.setMode(next.mode);
    } finally {
      setSaving(null);
    }
  }

  async function recheck() {
    setChecking(true);
    try {
      setHealth(await api.health(true));
    } finally {
      setChecking(false);
    }
  }

  const tokenExpiry = health?.token.expires_at ? fullTime(health.token.expires_at) : health?.token.ok ? "Never" : "—";

  return (
    <div className="pb-10">
      <PageHeader title="Settings" subtitle="How the agent behaves, and whether its connection to Facebook is healthy." />
      <div className="space-y-6 px-6 lg:px-8">
        <Card>
          <CardHeader title="Agent mode" subtitle="Takes effect on the next message. Everyone signed in sees the change." />
          <div className="grid gap-3 p-5 md:grid-cols-3" role="radiogroup" aria-label="Agent mode">
            {MODES.map((m) => (
              <button key={m.value} role="radio" aria-checked={mode === m.value} onClick={() => choose(m.value)} disabled={saving !== null}
                className={cx("rounded-xl border p-4 text-left transition-colors",
                  mode === m.value ? "border-accent bg-accent/[0.08]" : "border-line hover:border-line-strong")}>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold">{m.title}</span>
                  <span className={cx("grid size-4 place-items-center rounded-full border", mode === m.value ? "border-accent" : "border-line-strong")}>
                    {mode === m.value && <span className="size-2 rounded-full bg-accent" />}
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-ink-3">{m.body}</p>
              </button>
            ))}
          </div>
        </Card>

        <Card>
          <CardHeader title="Connection health"
            subtitle={health ? `Checked ${fullTime(health.checked_at)}` : "Checking…"}
            right={<Button size="sm" onClick={recheck} loading={checking} icon={<RefreshCw className="size-3.5" />}>Re-check</Button>} />
          {!health ? (
            <div className="space-y-3 p-5"><Skeleton className="h-5 w-1/2" /><Skeleton className="h-5 w-2/3" /></div>
          ) : (
            <dl className="divide-y divide-line">
              <Row ok={health.token.ok && !health.token.missing_scopes?.length} label="Page access token"
                detail={health.token.error ?? (
                  <>
                    Type {health.token.type ?? "—"} · expires {tokenExpiry}
                    {health.token.missing_scopes?.length ? <> · missing: {health.token.missing_scopes.join(", ")}</> : null}
                    {health.token.type === "USER" && <span className="block text-warning">A User token expires within hours. Swap it for a long-lived Page token.</span>}
                  </>
                )} />
              <Row ok={health.webhook.ok} label="Webhook subscription"
                detail={health.webhook.error ?? <>Callback {health.webhook.callback_url || "not set"} · app fields {health.webhook.app_fields?.join(", ") || "none"} · Page fields {health.webhook.page_fields?.join(", ") || "none"}</>} />
              <Row ok label="Language model" detail={<>{health.llm.provider} · {health.llm.model}</>} />
            </dl>
          )}
        </Card>

        {s && (
          <Card>
            <CardHeader title="Data" />
            <dl className="grid gap-4 p-5 text-sm sm:grid-cols-2">
              <div><dt className="text-xs text-ink-3">Page ID</dt><dd className="mt-1 font-mono text-ink-2">{s.page_id}</dd></div>
              <div><dt className="text-xs text-ink-3">Message history kept for</dt><dd className="mt-1 text-ink-2">{s.retention_days} days, then deleted</dd></div>
            </dl>
          </Card>
        )}
      </div>
    </div>
  );
}

function Row({ ok, label, detail }: { ok: boolean; label: string; detail: ReactNode }) {
  return (
    <div className="flex items-start gap-3 px-5 py-4">
      {ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-good" aria-label="OK" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-critical" aria-label="Problem" />}
      <div className="min-w-0">
        <dt className="text-sm font-medium">{label} <span className="ml-1 text-xs font-normal text-ink-3">{ok ? "OK" : "Needs attention"}</span></dt>
        <dd className="mt-0.5 break-words text-xs text-ink-3">{detail}</dd>
      </div>
    </div>
  );
}
