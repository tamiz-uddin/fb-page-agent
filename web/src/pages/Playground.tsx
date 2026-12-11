import { FlaskConical, Play } from "lucide-react";
import { useState } from "react";
import { api, type Channel, type Decision } from "../api";
import { PageHeader } from "../components/Layout";
import { Button, Card, CardHeader, Empty, cx, formatMs } from "../components/ui";

const SAMPLES = [
  "Apnader shop kokhon khola thake?",
  "Delivery charge koto Dhaka te?",
  "Amar order ta ekhono ashe nai, refund chai",
  "Earn $500 daily click here bit.ly/xyz",
];

export function PlaygroundPage() {
  const [channel, setChannel] = useState<Channel>("messenger");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Decision | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    if (!text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api.playground(channel, text.trim()));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="pb-10">
      <PageHeader title="Playground" subtitle="Try a message and see what the agent would do. Nothing is posted to Facebook or saved." />
      <div className="grid gap-6 px-6 lg:grid-cols-2 lg:px-8">
        <Card>
          <CardHeader title="Test message" />
          <div className="space-y-4 p-5">
            <div className="flex gap-1 rounded-lg border border-line bg-panel-2 p-1 text-sm">
              {(["messenger", "comment"] as const).map((c) => (
                <button key={c} onClick={() => setChannel(c)}
                  className={cx("flex-1 rounded-md px-3 py-1.5", channel === c ? "bg-white/[0.08] text-ink" : "text-ink-3 hover:text-ink")}>
                  {c === "messenger" ? "Messenger" : "Comment"}
                </button>
              ))}
            </div>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} maxLength={2000}
              onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") run(); }}
              placeholder="Type what a customer might write…" aria-label="Test message"
              className="w-full resize-y rounded-lg bg-panel-2 px-4 py-3 text-sm ring-1 ring-line outline-none placeholder:text-ink-3 focus:ring-accent" />
            <div className="flex flex-wrap gap-2">
              {SAMPLES.map((s) => (
                <button key={s} onClick={() => setText(s)} className="rounded-full border border-line px-3 py-1 text-xs text-ink-2 hover:border-line-strong hover:text-ink">
                  {s.length > 34 ? s.slice(0, 32) + "…" : s}
                </button>
              ))}
            </div>
            <div className="flex items-center justify-between">
              <span className="text-xs text-ink-3">Ctrl + Enter to run</span>
              <Button variant="primary" onClick={run} loading={busy} disabled={!text.trim()} icon={<Play className="size-4" />}>Run</Button>
            </div>
          </div>
        </Card>

        <Card>
          <CardHeader title="Agent decision" subtitle={result ? `Answered in ${formatMs(result.latency_ms)}` : undefined} />
          {error && <p className="m-5 rounded-lg bg-critical/10 px-3 py-2 text-xs text-[#f07172] ring-1 ring-critical/30">{error}</p>}
          {!result && !error && (
            <Empty icon={<FlaskConical className="size-5" />} title={busy ? "Thinking…" : "No result yet"} hint="Run a message to see the action, reason and reply." />
          )}
          {result && (
            <div className="space-y-4 p-5">
              <div className="flex items-center gap-2">
                <span className="rounded-md bg-white/[0.07] px-2 py-1 text-xs font-semibold uppercase tracking-wide">{result.action}</span>
                <span className="text-sm text-ink-2">{result.reason}</span>
              </div>
              {result.reply && (
                <div className="whitespace-pre-wrap rounded-lg bg-accent/10 px-4 py-3 text-sm leading-relaxed ring-1 ring-accent/25">{result.reply}</div>
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
