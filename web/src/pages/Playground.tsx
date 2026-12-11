import { useMutation } from "@tanstack/react-query";
import { FlaskConical, MessageCircle, MessageSquareText, Play, Sparkles } from "lucide-react";
import { useState } from "react";
import { PageHeader } from "@/components/app/EventList";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { Alert, Empty, Kbd } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type Action, type Channel, type Decision } from "@/lib/api";
import { formatMs } from "@/lib/format";
import { cn, modKey } from "@/lib/utils";

const SAMPLES = [
  "Apnader shop kokhon khola thake?",
  "Delivery charge koto Dhaka te?",
  "Amar order ta ekhono ashe nai, refund chai",
  "Earn $500 daily click here bit.ly/xyz",
];

const ACTION: Record<Action, { label: string; cls: string }> = {
  reply: { label: "Reply", cls: "bg-good/12 text-good ring-good/25" },
  hide: { label: "Hide", cls: "bg-critical/12 text-critical ring-critical/25" },
  escalate: { label: "Escalate to you", cls: "bg-warning/12 text-warning ring-warning/25" },
  ignore: { label: "Ignore", cls: "bg-active text-ink-2 ring-line-strong" },
};

export function PlaygroundPage() {
  const [channel, setChannel] = useState<Channel>("dm");
  const [text, setText] = useState("");
  const [compare, setCompare] = useState(false);
  const run = useMutation({
    mutationFn: async () => {
      const t = text.trim();
      return compare
        ? Promise.all([api.playground(channel, t, "facebook", true), api.playground(channel, t, "facebook", false)])
        : [await api.playground(channel, t)];
    },
  });
  const result = run.data?.[0];
  const plain = run.data?.[1];
  const go = () => text.trim() && !run.isPending && run.mutate();

  return (
    <div className="pb-12">
      <PageHeader title="Playground" subtitle="Try a message and see what the agent would do. Nothing is posted to Facebook or saved." />
      <div className="grid gap-6 px-4 lg:grid-cols-2 lg:px-8">
        <Card>
          <CardHeader title="Test message" icon={<FlaskConical />} />
          <div className="space-y-4 p-5">
            <Segmented label="Channel" value={channel} onChange={setChannel} className="w-full"
              options={[
                { value: "dm", label: <><MessageCircle className="size-4" />Direct message</> },
                { value: "comment", label: <><MessageSquareText className="size-4" />Comment</> },
              ]} />
            <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={6} maxLength={2000}
              onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") go(); }}
              placeholder="Type what someone might write…" aria-label="Test message" />
            <div>
              <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-ink-3">Try an example</p>
              <div className="flex flex-wrap gap-2">
                {SAMPLES.map((s) => (
                  <button key={s} onClick={() => setText(s)}
                    className="rounded-full border border-line bg-panel-2/50 px-3 py-1 text-xs text-ink-2 transition-colors hover:border-line-strong hover:text-ink">
                    {s.length > 34 ? s.slice(0, 32) + "…" : s}
                  </button>
                ))}
              </div>
            </div>
            <label className="flex items-center gap-2 text-sm text-ink-2">
              <input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)}
                className="size-4 accent-[var(--color-accent)]" />
              Compare with and without your voice
            </label>
            <div className="flex items-center justify-between border-t border-line pt-4">
              <span className="inline-flex items-center gap-1 text-xs text-ink-3"><Kbd>{modKey}</Kbd><Kbd>Enter</Kbd> to run</span>
              <Button variant="primary" onClick={go} loading={run.isPending} disabled={!text.trim()} icon={<Play />}>Run</Button>
            </div>
          </div>
        </Card>

        <Card>
          <CardHeader title="Agent decision" icon={<Sparkles />} subtitle={result ? `Answered in ${formatMs(result.latency_ms)}` : undefined} />
          {run.isError && <Alert className="m-5">{run.error.message}</Alert>}
          {!result && !run.isError && (
            <Empty icon={<Sparkles className={cn(run.isPending && "animate-pulse text-accent")} />}
              title={run.isPending ? "Thinking…" : "No result yet"}
              hint="Run a message to see the action, the reason and the reply." />
          )}
          {result && (
            <div className="space-y-6 p-5">
              <DecisionView d={result} title={plain ? "With your voice" : undefined} />
              {plain && <DecisionView d={plain} title="Without your voice" muted />}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

function DecisionView({ d, title, muted }: { d: Decision; title?: string; muted?: boolean }) {
  return (
    <div className="space-y-4">
      {title && <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-3">{title}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn("rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset", ACTION[d.action].cls)}>
          {ACTION[d.action].label}
        </span>
        <span className="rounded-full bg-panel-2 px-2 py-0.5 text-xs text-ink-2">{d.topic} · {d.confidence} confidence</span>
        <span className="text-sm text-ink-2">{d.reason}</span>
      </div>
      {d.reply && (
        <div className="flex justify-end">
          <div className={cn("max-w-[90%] whitespace-pre-wrap rounded-2xl rounded-br-md px-4 py-3 text-sm leading-relaxed",
            muted ? "bg-panel-2 text-ink" : "bg-accent text-accent-ink")}>
            {d.reply}
          </div>
        </div>
      )}
    </div>
  );
}
