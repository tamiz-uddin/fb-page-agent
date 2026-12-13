import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain } from "lucide-react";
import { toast } from "sonner";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { api, type AssistantSettings, type CriticScope, type TrustRule } from "@/lib/api";
import { keys } from "@/lib/queries";

const RULES: { value: TrustRule; label: string }[] = [
  { value: "default", label: "Follow mode" },
  { value: "auto", label: "Send if sure" },
  { value: "review", label: "Always ask me" },
];
const CRITIC_SCOPES: { value: CriticScope; label: string }[] = [
  { value: "personal_dm", label: "Personal DMs" },
  { value: "dm", label: "All DMs" },
  { value: "all", label: "DMs + comments" },
];
const HOURS = Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: `${String(h).padStart(2, "0")}:00` }));

export function AssistantCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.assistant, queryFn: api.assistant });
  const save = useMutation({
    // The backend replaces the whole trust map, so a trust change is merged into a
    // freshly fetched copy — otherwise it would undo "learned from your edits" changes
    // made since this card loaded. Other fields are already partial updates.
    mutationFn: async (body: Partial<AssistantSettings> & { trustChange?: [string, TrustRule] }) => {
      const { trustChange, ...rest } = body;
      if (!trustChange) return api.saveAssistant(rest);
      const fresh = await api.assistant();
      qc.setQueryData(keys.assistant, fresh);
      const [topic, rule] = trustChange;
      return api.saveAssistant({ ...rest, trust: { ...fresh.trust, [topic]: rule } });
    },
    onSuccess: (s) => { qc.setQueryData(keys.assistant, s); toast.success("Saved"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const s = q.data;

  return (
    <Card className="@container">
      <CardHeader title="Assistant" icon={<Brain />}
        subtitle="How much the agent may do on its own, what it remembers, and the daily summary." />
      {q.isError && !s ? (
        <div className="p-4">
          <QueryError title="Couldn't load assistant settings" error={q.error}
            retrying={q.isFetching} onRetry={() => q.refetch()} />
        </div>
      ) : !s ? <div className="space-y-3 p-4"><Skeleton className="h-6 w-1/2" /><Skeleton className="h-40 w-full" /></div> : (
        // Two columns only when the card itself is wide enough for them: the
        // viewport is not a proxy, since the sidebar + settings nav leave this
        // card ~544px at lg. Below 42rem the sections stack full-width.
        <div className="grid gap-6 p-4 @min-[42rem]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div className="min-w-0">
            <p className="text-sm font-medium">Trust per topic</p>
            <p className="mb-3 mt-0.5 text-xs text-ink-3">
              "Send if sure" replies on its own when the agent is highly confident, even in Review first mode.
              "Always ask me" waits for you even in Auto-reply. Low-confidence answers always wait.
            </p>
            <ul className="divide-y divide-line rounded-xl border border-line">
              {Object.entries(s.trust).map(([topic, rule]) => (
                <li key={topic} className="flex items-center justify-between gap-3 px-3 py-1.5">
                  <span className="min-w-0 flex-1 break-words text-sm capitalize text-ink-2">{topic}</span>
                  <Select label={`Trust for ${topic}`} value={rule} options={RULES} className="h-8 w-36 shrink-0 text-xs sm:text-xs"
                    disabled={save.isPending}
                    onChange={(v) => save.mutate({ trustChange: [topic, v] })} />
                </li>
              ))}
            </ul>
          </div>
          <div className="min-w-0 space-y-4">
            <Row label="Remember people" hint="Keep a summary and facts about each person from direct messages.">
              <OnOff value={s.memory_enabled} label="Remember people" disabled={save.isPending} onChange={(v) => save.mutate({ memory_enabled: v })} />
            </Row>
            <Row label="Memory 2.0" hint="Dated facts, promises and open loops with follow-up drafts (you approve every draft; nothing auto-sends), plus recall of old conversations. Off keeps today's simple memory.">
              <OnOff value={s.memory2_enabled} label="Memory 2.0" disabled={save.isPending || !s.memory_enabled} onChange={(v) => save.mutate({ memory2_enabled: v })} />
            </Row>
            <Row label="Self-check before sending" hint="Checks each reply that would auto-send (repeated question, tui/tumi/apni register, length, assistant-speak, plan/money promises). Flagged replies are revised once or held for you; commitments always wait for you. Off sends exactly as today.">
              <OnOff value={s.critic_enabled} label="Self-check before sending" disabled={save.isPending} onChange={(v) => save.mutate({ critic_enabled: v })} />
            </Row>
            {s.critic_enabled && (
              <>
                <Row label="Self-check scope" hint="Which auto-send replies get checked. Personal DMs is the safe starting point.">
                  <Select label="Self-check scope" value={s.critic_scope} options={CRITIC_SCOPES} className="h-8 w-40 shrink-0 text-xs sm:text-xs"
                    disabled={save.isPending}
                    onChange={(v) => save.mutate({ critic_scope: v })} />
                </Row>
                <Row label="Checking-model calls per day" hint={`Only flagged or medium-confidence replies use the model (${s.critic_llm_calls_today} used today). 0 = free checks only; flagged replies then wait for you.`}>
                  <form onSubmit={(e) => {
                    e.preventDefault();
                    const n = Number(new FormData(e.currentTarget).get("cap"));
                    if (!save.isPending && Number.isInteger(n) && n >= 0 && n <= 1000) save.mutate({ critic_daily_cap: n });
                  }}>
                    <Label htmlFor="critic-cap" className="sr-only">Checking-model calls per day</Label>
                    <Input id="critic-cap" name="cap" type="number" min={0} max={1000} disabled={save.isPending} defaultValue={s.critic_daily_cap}
                      key={s.critic_daily_cap} className="w-20" onBlur={(e) => e.currentTarget.form?.requestSubmit()} />
                  </form>
                </Row>
              </>
            )}
            <Row label="Always reply in Review-first too"
              hint="Auto mode already replies to every genuine personal DM — partner, friend, family or unknown, mood-matched, sensitive questions included — with no ignore and no waiting. Turn this on only if Review-first should also send personal replies without your approval. Pause and Dry run still apply; spam/scam is not answered. Flirty matching only with a partner marked adult (18+) in People; money/plans get a non-committal reply flagged for you.">
              <OnOff value={s.always_reply_enabled} label="Always reply" disabled={save.isPending} onChange={(v) => save.mutate({ always_reply_enabled: v })} />
            </Row>
            <Row label="Write in my voice" hint="Use your style profile and past replies (see Training).">
              <OnOff value={s.voice_enabled} label="Write in my voice" disabled={save.isPending} onChange={(v) => save.mutate({ voice_enabled: v })} />
            </Row>
            <Row label="Automatic replies per person per hour" hint="Above this, replies wait for you. 0 means no limit.">
              <form onSubmit={(e) => {
                e.preventDefault();
                const n = Number(new FormData(e.currentTarget).get("limit"));
                if (!save.isPending && Number.isInteger(n) && n >= 0 && n <= 100) save.mutate({ rate_limit_per_hour: n });
              }}>
                <Label htmlFor="rate-limit" className="sr-only">Automatic replies per person per hour</Label>
                <Input id="rate-limit" name="limit" type="number" min={0} max={100} disabled={save.isPending} defaultValue={s.rate_limit_per_hour}
                  key={s.rate_limit_per_hour} className="w-20" onBlur={(e) => e.currentTarget.form?.requestSubmit()} />
              </form>
            </Row>
            <Row label="Daily summary on Telegram" hint="What came in, what was handled, and what is waiting (server time).">
              <div className="flex flex-wrap items-center justify-end gap-2">
                <OnOff value={s.digest_enabled} label="Daily summary" disabled={save.isPending} onChange={(v) => save.mutate({ digest_enabled: v })} />
                <Select label="Summary time" value={String(s.digest_hour)} options={HOURS} className="h-8 w-20 shrink-0 text-xs sm:text-xs"
                  disabled={save.isPending}
                  onChange={(v) => save.mutate({ digest_hour: Number(v) })} />
              </div>
            </Row>
            <p className="break-words text-xs text-ink-3">
              Safety: if several replies fail to send within 10 minutes, the agent switches itself to Review first and tells
              you on Telegram. Send /pause or /resume to the bot at any time.
            </p>
          </div>
        </div>
      )}
    </Card>
  );
}

function Row({ label, hint, children }: { label: string; hint: string; children: React.ReactNode }) {
  // The label must be flex-1/min-w-0 (basis 0), not sized by its long hint:
  // otherwise its max-content base size starves the control, and a segmented
  // control (overflow-x-auto => zero automatic minimum) shrinks and clips
  // its own options instead of the hint wrapping. The control never shrinks;
  // when label + control cannot share a line, the control wraps below.
  return (
    <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
      <div className="min-w-0 flex-1 basis-36">
        <p className="break-words text-sm font-medium">{label}</p>
        <p className="mt-0.5 break-words text-xs text-ink-3">{hint}</p>
      </div>
      <div className="ml-auto shrink-0">{children}</div>
    </div>
  );
}

function OnOff({ value, onChange, label, disabled }: {
  value: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean;
}) {
  return (
    <Segmented label={label} value={value ? "on" : "off"} disabled={disabled} onChange={(v) => onChange(v === "on")}
      options={[{ value: "on", label: "On" }, { value: "off", label: "Off" }]} />
  );
}
