import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Timer } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Card, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type ReplyTiming } from "@/lib/api";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Preset = "instant" | "quick" | "natural" | "relaxed" | "custom";

const PRESETS: Record<Exclude<Preset, "custom">, Partial<ReplyTiming>> = {
  instant: { enabled: false },
  quick: { enabled: true, min_seconds: 3, max_seconds: 15, busy_chance: 0.05 },
  natural: { enabled: true, min_seconds: 8, max_seconds: 30, busy_chance: 0.2 },
  relaxed: { enabled: true, min_seconds: 15, max_seconds: 30, busy_chance: 0.35 },
};
const HINT: Record<Preset, string> = {
  instant: "Replies go out as soon as the agent decides.",
  quick: "A few seconds, like someone with the chat open.",
  natural: "Reads, thinks, types — always out within 30 seconds.",
  relaxed: "Like a busy person, but never more than 30 seconds.",
  custom: "Your own limits below.",
};

function presetOf(t: ReplyTiming): Preset {
  if (!t.enabled) return "instant";
  for (const [name, p] of Object.entries(PRESETS) as [Preset, Partial<ReplyTiming>][]) {
    if (p.enabled && p.min_seconds === t.min_seconds && p.max_seconds === t.max_seconds && p.busy_chance === t.busy_chance) return name;
  }
  return "custom";
}

const fmt = (s: number) => (s >= 60 ? `${Math.round(s / 60)} min` : `${s} s`);

/** How fast replies go out: "seen", "typing..." and a human delay instead of instant answers. */
export function ReplyTimingCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.timing, queryFn: api.timing });
  const t = q.data;
  const [custom, setCustom] = useState(false);
  const [min, setMin] = useState("");
  const [max, setMax] = useState("");

  useEffect(() => {
    if (t) { setMin(String(t.min_seconds)); setMax(String(t.max_seconds)); }
  }, [t]);

  const save = useMutation({
    mutationFn: (body: Partial<ReplyTiming>) => api.saveTiming(body),
    onSuccess: (next) => { qc.setQueryData(keys.timing, next); toast.success("Reply timing saved"); },
    onError: (e: Error) => toast.error(e.message),
  });

  if (q.isError && !t) {
    return (
      <Card className="p-4">
        <QueryError title="Couldn't load reply timing" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      </Card>
    );
  }
  if (!t) return <Card className="p-4"><Skeleton className="h-24 w-full" /></Card>;
  const preset = custom ? "custom" : presetOf(t);
  const on = t.enabled;

  const saveLimits = () => {
    const lo = Number(min), hi = Number(max);
    if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo < 0 || hi < 5 || hi > 30 || lo > hi) {
      toast.error("Use a minimum of 0 or more and a maximum between 5 and 30 seconds, above the minimum.");
      return;
    }
    if (lo !== t.min_seconds || hi !== t.max_seconds) save.mutate({ enabled: true, min_seconds: lo, max_seconds: hi });
  };

  return (
    <Card>
      <CardHeader title="Reply timing" icon={<Timer />}
        subtitle="Answer like a person: show seen, type for a while, then send — never more than 30 seconds after the message arrives." />
      <div className="divide-y divide-line">
        <Row title="Speed" hint={HINT[preset]}>
          <Segmented<Preset> label="Reply speed" value={preset} disabled={save.isPending} className="flex-wrap"
            onChange={(p) => {
              setCustom(p === "custom");
              if (p !== "custom") save.mutate(PRESETS[p]);
            }}
            options={[
              { value: "instant", label: "Instant" }, { value: "quick", label: "Quick" },
              { value: "natural", label: "Natural" }, { value: "relaxed", label: "Relaxed" },
              { value: "custom", label: "Custom" },
            ]} />
        </Row>

        {on && preset === "custom" && (
          <Row title="Limits" hint="Every auto-reply waits at least the minimum and at most the maximum, in seconds (30 max, decision time included).">
            <div className="flex flex-wrap items-center justify-end gap-2 text-sm">
              <Input aria-label="Minimum seconds" type="number" min={0} max={30} value={min} disabled={save.isPending} className="w-20"
                onChange={(e) => setMin(e.target.value)} onBlur={saveLimits} />
              <span className="text-ink-3">to</span>
              <Input aria-label="Maximum seconds" type="number" min={5} max={30} value={max} disabled={save.isPending} className="w-24"
                onChange={(e) => setMax(e.target.value)} onBlur={saveLimits} />
              <span className="text-ink-3">s</span>
            </div>
          </Row>
        )}

        {on && (
          <>
            <Row title="Typing speed" hint={`About ${Math.round(t.typing_cps * 12)} words a minute. Longer replies take longer to "type".`}>
              <Segmented<string> label="Typing speed" value={String(t.typing_cps)} disabled={save.isPending} onChange={(v) => save.mutate({ typing_cps: Number(v) })}
                options={[{ value: "3", label: "Slow" }, { value: "5", label: "Normal" }, { value: "8", label: "Fast" }]} />
            </Row>
            <Row title="Combine quick messages" hint={`"hi" … "kemon acho?" … "free acho?" gets one reply to all of them, not three.`}>
              <Toggle label="Combine quick messages" checked={t.combine} disabled={save.isPending} onChange={(v) => save.mutate({ combine: v })} />
            </Row>
            <Row title="Sleep hours" hint={t.sleep_enabled
              ? `Auto-replies still go out within 30 seconds at night; sleep hours (${t.sleep_start}–${t.sleep_end}) only defer proactive follow-up drafts.`
              : "Reply at any hour. Turning this on only defers proactive follow-up drafts — auto-replies still go out within 30 seconds."}>
              <div className="flex flex-wrap items-center justify-end gap-2">
                {t.sleep_enabled && (
                  <>
                    <Input aria-label="Sleep from" type="time" value={t.sleep_start} disabled={save.isPending} className="w-32 max-w-full text-sm"
                      onChange={(e) => e.target.value && save.mutate({ sleep_start: e.target.value })} />
                    <span className="text-xs text-ink-3">to</span>
                    <Input aria-label="Sleep until" type="time" value={t.sleep_end} disabled={save.isPending} className="w-32 max-w-full text-sm"
                      onChange={(e) => e.target.value && save.mutate({ sleep_end: e.target.value })} />
                  </>
                )}
                <Toggle label="Sleep hours" checked={t.sleep_enabled} disabled={save.isPending} onChange={(v) => save.mutate({ sleep_enabled: v })} />
              </div>
            </Row>
            <p className="px-4 py-2.5 text-[11px] leading-relaxed text-ink-3">
              Upset or worried people get a quicker answer; a live back-and-forth is quicker too. Now: {fmt(t.min_seconds)} to {fmt(t.max_seconds)}.
              Waiting replies show in the Inbox with a countdown, Send now and Hold.
            </p>
          </>
        )}
      </div>
    </Card>
  );
}

function Row({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center">
      <div className="min-w-0 sm:flex-1 sm:basis-36">
        <p className="break-words text-sm font-medium">{title}</p>
        {hint && <p className="mt-0.5 break-words text-xs text-ink-3">{hint}</p>}
      </div>
      <div className="flex min-w-0 max-w-full justify-end sm:ml-auto">{children}</div>
    </div>
  );
}

function Toggle({ checked, onChange, label, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean;
}) {
  return (
    <button role="switch" aria-checked={checked} aria-label={label} disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn("relative h-5 w-9 shrink-0 rounded-full transition-colors disabled:pointer-events-none disabled:opacity-50",
        checked ? "bg-accent" : "bg-active ring-1 ring-inset ring-line-strong")}>
      <span className={cn("absolute top-0.5 size-4 rounded-full bg-white shadow transition-[left]", checked ? "left-[18px]" : "left-0.5")} />
    </button>
  );
}
