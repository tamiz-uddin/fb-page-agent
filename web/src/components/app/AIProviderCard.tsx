import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, KeyRound, ListRestart, PlugZap, RotateCcw, Save } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Alert, QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { api, type AIConfig, type AIDraft, type AIProviderId } from "@/lib/api";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

const SHORT: Record<AIProviderId, string> = { mistral: "Mistral", anthropic: "Claude", openai: "OpenAI-compatible" };
const KEY_HINT: Record<AIProviderId, string> = {
  mistral: "From console.mistral.ai → API keys",
  anthropic: "From console.anthropic.com. Leave empty to use ANTHROPIC_API_KEY on the server.",
  openai: "From your provider's dashboard",
};

/** Which language model the agent uses. Keys are write-only: the server never sends them back. */
export function AIProviderCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.ai, queryFn: api.ai });
  const cfg = q.data;
  const [d, setD] = useState<AIDraft | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (cfg && !d) setD({ provider: cfg.provider, model: cfg.model, base_url: cfg.base_url, json_mode: cfg.json_mode, api_key: "" });
  }, [cfg, d]);

  const provider = cfg?.providers.find((p) => p.id === d?.provider);
  const keySaved = !!cfg && !!d && cfg.saved_keys[d.provider] && (d.provider !== cfg.provider || d.base_url === cfg.base_url);
  const dirty = !!cfg && !!d && (d.provider !== cfg.provider || d.model !== cfg.model || (d.base_url ?? "") !== cfg.base_url
    || d.json_mode !== cfg.json_mode || !!d.api_key);

  const set = (patch: Partial<AIDraft>) => { setD((x) => (x ? { ...x, ...patch } : x)); setResult(null); };
  const pickProvider = (id: AIProviderId) => {
    if (!cfg) return;
    const same = id === cfg.provider;
    const p = cfg.providers.find((x) => x.id === id)!;
    set({ provider: id, base_url: same ? cfg.base_url : p.default_url, model: same ? cfg.model : "", api_key: "" });
    setModels([]);
  };

  const body = (): AIDraft => ({ ...d!, api_key: d!.api_key?.trim() || null });
  const onError = (e: Error) => setResult({ ok: false, text: e.message });

  const load = useMutation({
    mutationFn: () => api.aiModels(body()),
    onSuccess: (r) => {
      setModels(r.models);
      setResult({ ok: true, text: `${r.models.length} models available to this key.` });
    },
    onError,
  });
  const test = useMutation({
    mutationFn: () => api.testAI(body()),
    onSuccess: (r) => setResult(r.ok ? { ok: true, text: `Working · answered in ${((r.ms ?? 0) / 1000).toFixed(1)} s` } : { ok: false, text: r.error ?? "Failed" }),
    onError,
  });
  const done = (next: AIConfig, msg: string) => {
    qc.setQueryData(keys.ai, next);
    qc.invalidateQueries({ queryKey: keys.settings });
    qc.invalidateQueries({ queryKey: keys.health });
    setD({ provider: next.provider, model: next.model, base_url: next.base_url, json_mode: next.json_mode, api_key: "" });
    toast.success(msg, { description: "Used from the next message." });
  };
  const save = useMutation({ mutationFn: () => api.saveAI(body()), onSuccess: (n) => done(n, "AI model saved"), onError });
  const reset = useMutation({ mutationFn: api.resetAI, onSuccess: (n) => done(n, "Using .env settings"), onError });
  const forget = useMutation({ mutationFn: () => api.forgetAIKey(d!.provider), onSuccess: (n) => done(n, "Saved key removed"), onError });

  const modelOptions = useMemo(() => (d?.model && !models.includes(d.model) ? [d.model, ...models] : models), [models, d?.model]);

  if (q.isError && !cfg) {
    return (
      <Card className="p-4">
        <QueryError title="Couldn't load AI model settings" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      </Card>
    );
  }
  if (!cfg || !d || !provider) return <Card className="p-4"><Skeleton className="h-32 w-full" /></Card>;

  return (
    <Card className="@container">
      <CardHeader title="AI model" icon={<Cpu />}
        subtitle={<>Now using <strong className="break-all font-medium text-ink-2">{SHORT[cfg.provider]} · {cfg.model || "no model"}</strong> from {cfg.source === ".env" ? "the .env file" : "this page"}</>}
        right={cfg.source === "dashboard" && (
          <Button size="sm" variant="ghost" icon={<RotateCcw />} loading={reset.isPending}
            disabled={save.isPending || forget.isPending} onClick={() => reset.mutate()}>Use .env</Button>
        )} />
      <div className="space-y-4 p-4">
        <Segmented<AIProviderId> label="Provider" value={d.provider} onChange={pickProvider} className="w-full flex-wrap"
          options={cfg.providers.map((p) => ({ value: p.id, label: SHORT[p.id] }))} />

        <div className="grid gap-4 @min-[32rem]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          {d.provider !== "anthropic" && (
            <div className="min-w-0 space-y-1.5">
              <Label htmlFor="ai-url">{provider.urls.length ? "Region" : "API address"}</Label>
              {provider.urls.length ? (
                <Select label="Region" value={d.base_url || provider.default_url} onChange={(v) => set({ base_url: v })} className="w-full"
                  options={provider.urls.map((u) => ({ value: u.url, label: u.label }))} />
              ) : (
                <Input id="ai-url" value={d.base_url ?? ""} placeholder="https://api.openai.com/v1" spellCheck={false}
                  onChange={(e) => set({ base_url: e.target.value })} />
              )}
            </div>
          )}

          <div className={cn("min-w-0 space-y-1.5", d.provider === "anthropic" && "@min-[32rem]:col-span-2")}>
            <Label htmlFor="ai-key" className="flex items-center justify-between gap-2">
              <span>API key</span>
              {keySaved && (
                <span className="flex items-center gap-2 font-normal text-ink-3">
                  <span className="inline-flex items-center gap-1 text-good"><KeyRound className="size-3" />Saved</span>
                  {cfg.source === "dashboard" && (
                    <button type="button" className="hover:text-critical disabled:pointer-events-none disabled:opacity-50"
                      disabled={forget.isPending || save.isPending || reset.isPending}
                      onClick={() => forget.mutate()}>{forget.isPending ? "Removing…" : "Remove"}</button>
                  )}
                </span>
              )}
            </Label>
            <Input id="ai-key" type="password" autoComplete="off" spellCheck={false} value={d.api_key ?? ""}
              placeholder={keySaved ? "Leave empty to keep the saved key" : "Paste your API key"}
              onChange={(e) => set({ api_key: e.target.value })} />
            <p className="text-[11px] text-ink-3">{KEY_HINT[d.provider]}. Stored encrypted; never shown again.</p>
          </div>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="ai-model">Model</Label>
          <div className="flex gap-2">
            {modelOptions.length ? (
              <Select label="Model" value={d.model} onChange={(v) => set({ model: v })} className="min-w-0 flex-1"
                options={modelOptions.map((m) => ({ value: m, label: m }))} />
            ) : (
              <Input id="ai-model" value={d.model} spellCheck={false} placeholder="Load the list, or type a model ID"
                onChange={(e) => set({ model: e.target.value })} className="flex-1" />
            )}
            <Button icon={<ListRestart />} loading={load.isPending} disabled={test.isPending || save.isPending}
              onClick={() => load.mutate()}>Load models</Button>
          </div>
        </div>

        {d.provider === "openai" && (
          <label className="flex items-center gap-2 text-xs text-ink-2">
            <input type="checkbox" checked={d.json_mode} onChange={(e) => set({ json_mode: e.target.checked })} className="accent-[var(--accent)]" />
            Ask for JSON output (turn off if the provider rejects it)
          </label>
        )}

        {result && <Alert tone={result.ok ? "info" : "critical"}>{result.text}</Alert>}

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
          <p className="mr-auto min-w-0 text-[11px] text-ink-3">Every message the agent handles is sent to this provider.</p>
          <Button icon={<PlugZap />} loading={test.isPending} disabled={!d.model || load.isPending || save.isPending} onClick={() => test.mutate()}>Test</Button>
          <Button variant="primary" icon={<Save />} loading={save.isPending}
            disabled={!dirty || !d.model || load.isPending || test.isPending || reset.isPending || forget.isPending}
            onClick={() => save.mutate()}>Save</Button>
        </div>
      </div>
    </Card>
  );
}
