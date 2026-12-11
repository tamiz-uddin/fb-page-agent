import { useMutation } from "@tanstack/react-query";
import { FlaskConical, MessageCircle, MessageSquareText, Play, Sparkles } from "lucide-react";
import { useState } from "react";
import { PageHeader } from "@/components/app/EventList";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { Alert, Empty, Kbd } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type Action, type Channel } from "@/lib/api";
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
  const [channel, setChannel] = useState<Channel>("messenger");
  const [text, setText] = useState("");
  const run = useMutation({ mutationFn: () => api.playground(channel, text.trim()) });
  const result = run.data;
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
                { value: "messenger", label: <><MessageCircle className="size-4" />Messenger</> },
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
            <div className="space-y-5 p-5">
              <div className="flex flex-wrap items-center gap-2">
                <span className={cn("rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset", ACTION[result.action].cls)}>
                  {ACTION[result.action].label}
                </span>
                <span className="text-sm text-ink-2">{result.reason}</span>
              </div>
              {result.reply && (
                <div>
                  <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-ink-3">Reply it would send</p>
                  <div className="flex justify-end">
                    <div className="max-w-[90%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-accent px-4 py-3 text-sm leading-relaxed text-accent-ink">
                      {result.reply}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
