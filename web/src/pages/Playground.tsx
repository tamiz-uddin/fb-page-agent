import { useMutation } from "@tanstack/react-query";
import { FlaskConical, MessageCircle, MessageSquareText, RotateCcw, Send, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Bubble } from "@/components/app/EventSheet";
import { PageHeader } from "@/components/app/EventList";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { Alert, Empty, Kbd } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, type Action, type Channel, type Decision, type Turn } from "@/lib/api";
import { formatMs } from "@/lib/format";
import { cn, modKey } from "@/lib/utils";

const SAMPLES = [
  "Assalamualaikum bhai, kemon achen?",
  "Delivery charge koto Dhaka te?",
  "3 din hoye gelo order ashe nai, khub e birokto lagche",
  "Ajke amar birthday 🎉",
  "Are you a real person or a bot?",
  "Earn $500 daily click here bit.ly/xyz",
];

const ACTION: Record<Action, { label: string; cls: string }> = {
  reply: { label: "Reply", cls: "bg-good/12 text-good ring-good/25" },
  hide: { label: "Hide", cls: "bg-critical/12 text-critical ring-critical/25" },
  escalate: { label: "Hand to you", cls: "bg-warning/12 text-warning ring-warning/25" },
  ignore: { label: "Ignore", cls: "bg-active text-ink-2 ring-line-strong" },
};

interface Entry {
  customer: string;
  decision?: Decision;
  error?: string;
}

export function PlaygroundPage() {
  const [channel, setChannel] = useState<Channel>("dm");
  const [useTraining, setUseTraining] = useState(true);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [text, setText] = useState("");
  const bottom = useRef<HTMLDivElement>(null);

  const run = useMutation({
    mutationFn: ({ message, history }: { message: string; history: Turn[] }) =>
      api.playground(channel, message, { useTraining, history }),
    onSuccess: (decision) => setEntries((es) => es.map((e, i) => (i === es.length - 1 ? { ...e, decision } : e))),
    onError: (err: Error) => setEntries((es) => es.map((e, i) => (i === es.length - 1 ? { ...e, error: err.message } : e))),
  });

  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [entries]);

  const send = (message = text) => {
    const m = message.trim();
    if (!m || run.isPending) return;
    // Earlier turns become the conversation so far; only replies the agent would actually send count.
    // The backend caps history at 40 turns, so send only the most recent ones
    // (otherwise every message after ~21 exchanges would be rejected).
    const history: Turn[] = channel === "dm" ? entries.flatMap((e) => [
      { role: "customer" as const, text: e.customer.slice(0, 2000) },
      ...(e.decision?.action === "reply" && e.decision.reply
        ? [{ role: "page" as const, text: e.decision.reply.slice(0, 2000) }] : []),
    ]).slice(-38) : [];
    setEntries((es) => [...es, { customer: m }]);
    setText("");
    run.mutate({ message: m, history });
  };
  const last = [...entries].reverse().find((e) => e.decision)?.decision;

  return (
    <div>
      <PageHeader title="Playground" subtitle="Chat with the agent as a customer or friend would. Nothing is posted to Facebook or saved." />
      <div className="page-body grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,20rem)]">
        <Card className="flex h-[calc(100dvh-14rem)] min-h-[22rem] flex-col overflow-hidden lg:h-[calc(100dvh-11rem)] lg:min-h-[26rem]">
          <CardHeader title="Conversation" icon={<FlaskConical />}
            right={
              <div className="flex items-center gap-2">
                <Segmented label="Channel" value={channel} disabled={run.isPending}
                  onChange={(c) => { setChannel(c); setEntries([]); }}
                  options={[
                    { value: "dm", label: <><MessageCircle className="size-4" />Message</> },
                    { value: "comment", label: <><MessageSquareText className="size-4" />Comment</> },
                  ]} />
                <Button size="sm" variant="ghost" icon={<RotateCcw />} disabled={!entries.length || run.isPending}
                  onClick={() => setEntries([])}>New chat</Button>
              </div>
            } />
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-3">
            {!entries.length && (
              <Empty icon={<Sparkles />} title="Start a conversation"
                hint={channel === "dm" ? "Write as the other person. Keep going to see how it follows the conversation." : "Each comment is answered on its own, as on a post."}
                action={
                  <div className="flex max-w-lg flex-wrap justify-center gap-2">
                    {SAMPLES.map((s) => (
                      <button key={s} onClick={() => send(s)} disabled={run.isPending}
                        className="inline-flex min-h-9 items-center rounded-full border border-line bg-panel-2/50 px-3 py-1 text-xs sm:min-h-8 text-ink-2 transition-colors hover:border-line-strong hover:text-ink disabled:pointer-events-none disabled:opacity-50">
                        {s}
                      </button>
                    ))}
                  </div>
                } />
            )}
            {entries.map((e, i) => (
              <div key={i} className="space-y-2">
                <Bubble side="left" meta={e.decision?.emotion && e.decision.emotion !== "neutral" ? e.decision.emotion : undefined}>{e.customer}</Bubble>
                {e.error && <Alert>{e.error}</Alert>}
                {!e.decision && !e.error && <p className="text-right text-xs text-ink-3"><Sparkles className="mr-1 inline size-3 animate-pulse text-accent" />Thinking…</p>}
                {e.decision && (e.decision.action === "reply" && e.decision.reply ? (
                  <Bubble side="right" meta={`${e.decision.follow_up ? "Would flag you to follow up · " : ""}${formatMs(e.decision.latency_ms)}`}>
                    {e.decision.reply}
                  </Bubble>
                ) : (
                  <p className="text-right text-xs text-ink-3">
                    <span className={cn("mr-2 rounded-full px-2 py-0.5 font-semibold ring-1 ring-inset", ACTION[e.decision.action].cls)}>
                      {ACTION[e.decision.action].label}
                    </span>
                    {e.decision.reason}
                  </p>
                ))}
              </div>
            ))}
            <div ref={bottom} />
          </div>
          <div className="border-t border-line p-3">
            <div className="flex items-end gap-2">
              <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000}
                onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); send(); } }}
                placeholder="Write as the other person…" aria-label="Their message" className="min-h-[2.75rem] flex-1 resize-none" />
              <Button variant="primary" icon={<Send />} onClick={() => send()} loading={run.isPending} disabled={!text.trim()}>Send</Button>
            </div>
            <div className="mt-2 flex items-center justify-between text-[11px] text-ink-3">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={useTraining} onChange={(e) => setUseTraining(e.target.checked)}
                  className="size-3.5 accent-[var(--color-accent)]" />
                Use my training (personality, rules, voice)
              </label>
              <span className="inline-flex items-center gap-1"><Kbd>{modKey}</Kbd><Kbd>Enter</Kbd> to send</span>
            </div>
          </div>
        </Card>

        <Card className="self-start">
          <CardHeader title="How it read the last message" icon={<Sparkles />} />
          {!last ? (
            <p className="p-4 text-sm text-ink-3">Send a message to see the agent's reading: action, mood, topic and confidence.</p>
          ) : (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-4 p-4 text-sm">
              <Fact label="Action">
                <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset", ACTION[last.action].cls)}>{ACTION[last.action].label}</span>
              </Fact>
              <Fact label="Mood"><span className="capitalize">{last.emotion}</span></Fact>
              <Fact label="Topic"><span className="capitalize">{last.topic}</span></Fact>
              <Fact label="Confidence"><span className="capitalize">{last.confidence}</span></Fact>
              <Fact label="Flags you" className="col-span-2">{last.follow_up ? "Yes, after its reply" : last.action === "escalate" ? "Yes, without replying" : "No"}</Fact>
              <Fact label="Reason" className="col-span-2"><span className="text-ink-2">{last.reason}</span></Fact>
            </dl>
          )}
        </Card>
      </div>
    </div>
  );
}

function Fact({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={className}>
      <dt className="text-[11px] text-ink-3">{label}</dt>
      <dd className="mt-1">{children}</dd>
    </div>
  );
}
