import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AudioLines, Image as ImageIcon, KeyRound, PlugZap, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Alert, QueryError, Skeleton } from "@/components/ui/misc";
import { api, type MediaConfig, type MediaDraft } from "@/lib/api";
import { keys } from "@/lib/queries";

/** Voice-note transcription + image understanding (off by default).
 *  Media bytes are never stored; only the transcript/description text is. */
export function MediaCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.media, queryFn: api.media });
  const cfg = q.data;
  const [d, setD] = useState<MediaDraft | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (cfg && !d) {
      setD({
        voice_enabled: cfg.voice_enabled, image_enabled: cfg.image_enabled,
        transcribe_base_url: cfg.transcribe_base_url, transcribe_model: cfg.transcribe_model,
        transcribe_api_key: "",
      });
    }
  }, [cfg, d]);

  const dirty = !!cfg && !!d && (d.voice_enabled !== cfg.voice_enabled || d.image_enabled !== cfg.image_enabled
    || d.transcribe_base_url !== cfg.transcribe_base_url || d.transcribe_model !== cfg.transcribe_model
    || !!d.transcribe_api_key);
  const set = (patch: Partial<MediaDraft>) => { setD((x) => (x ? { ...x, ...patch } : x)); setResult(null); };
  const onError = (e: Error) => setResult({ ok: false, text: e.message });
  const done = (next: MediaConfig, msg: string) => {
    qc.setQueryData(keys.media, next);
    setD({
      voice_enabled: next.voice_enabled, image_enabled: next.image_enabled,
      transcribe_base_url: next.transcribe_base_url, transcribe_model: next.transcribe_model,
      transcribe_api_key: "",
    });
    toast.success(msg, { description: "Used from the next message." });
  };

  const save = useMutation({
    mutationFn: () => api.saveMedia({ ...d!, transcribe_api_key: d!.transcribe_api_key?.trim() || null }),
    onSuccess: (n) => done(n, "Voice & images saved"), onError,
  });
  const forget = useMutation({
    mutationFn: api.forgetMediaKey, onSuccess: (n) => done(n, "Transcription key removed"), onError,
  });
  const test = useMutation({
    mutationFn: (kind: "vision" | "transcription") => api.testMedia(kind),
    onSuccess: (r, kind) => setResult(r.ok
      ? { ok: true, text: kind === "vision"
          ? `Your chat model can see images${r.description ? ` (test image: “${r.description}”)` : ""}.`
          : `Transcription address answered in ${((r.ms ?? 0) / 1000).toFixed(1)} s. Send yourself a voice note to check Bangla quality.` }
      : { ok: false, text: r.error ?? "Test failed" }),
    onError,
  });

  if (q.isError && !cfg) {
    return (
      <Card className="p-4">
        <QueryError title="Couldn't load voice & image settings" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      </Card>
    );
  }
  if (!cfg || !d) return <Card className="p-4"><Skeleton className="h-32 w-full" /></Card>;

  return (
    <Card className="@container">
      <CardHeader title="Voice & images" icon={<AudioLines />}
        subtitle="Let the agent hear voice notes and see images instead of reacting to placeholders. Off by default; any failure falls back to today's behaviour." />
      <div className="space-y-4 p-4">
        <label className="flex items-start gap-2.5 text-sm text-ink-2">
          <input type="checkbox" checked={d.voice_enabled} className="mt-0.5 shrink-0 accent-[var(--accent)]"
            onChange={(e) => set({ voice_enabled: e.target.checked })} />
          <span className="min-w-0"><strong className="font-medium text-ink">Transcribe voice notes</strong>
            <span className="block text-xs text-ink-3">
              Needs its own OpenAI-compatible transcription endpoint + key (Claude has no audio API).
              The transcript is stored on the message; the audio never is.
            </span></span>
        </label>

        {d.voice_enabled && (
          <div className="grid gap-4 @min-[32rem]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <div className="min-w-0 space-y-1.5">
              <Label htmlFor="media-url">Transcription address</Label>
              <Input id="media-url" value={d.transcribe_base_url} placeholder="https://api.openai.com/v1"
                spellCheck={false} onChange={(e) => set({ transcribe_base_url: e.target.value })} />
            </div>
            <div className="min-w-0 space-y-1.5">
              <Label htmlFor="media-model">Transcription model</Label>
              <Input id="media-model" value={d.transcribe_model} placeholder="whisper-1" spellCheck={false}
                onChange={(e) => set({ transcribe_model: e.target.value })} />
            </div>
            <div className="min-w-0 space-y-1.5 @min-[32rem]:col-span-2">
              <Label htmlFor="media-key" className="flex items-center justify-between gap-2">
                <span>Transcription API key</span>
                {cfg.has_transcribe_key && (
                  <span className="flex items-center gap-2 font-normal text-ink-3">
                    <span className="inline-flex items-center gap-1 text-good"><KeyRound className="size-3" />Saved</span>
                    <button type="button" className="hover:text-critical disabled:pointer-events-none disabled:opacity-50"
                      disabled={forget.isPending || save.isPending}
                      onClick={() => forget.mutate()}>{forget.isPending ? "Removing…" : "Remove"}</button>
                  </span>
                )}
              </Label>
              <Input id="media-key" type="password" autoComplete="off" spellCheck={false}
                value={d.transcribe_api_key ?? ""}
                placeholder={cfg.has_transcribe_key ? "Leave empty to keep the saved key" : "Paste the transcription API key"}
                onChange={(e) => set({ transcribe_api_key: e.target.value })} />
              <p className="text-[11px] text-ink-3">Stored encrypted, bound to the address above; never shown again.</p>
            </div>
          </div>
        )}

        <label className="flex items-start gap-2.5 text-sm text-ink-2">
          <input type="checkbox" checked={d.image_enabled} className="mt-0.5 shrink-0 accent-[var(--accent)]"
            onChange={(e) => set({ image_enabled: e.target.checked })} />
          <span className="min-w-0"><strong className="font-medium text-ink">Understand images</strong>
            <span className="block text-xs text-ink-3">
              <ImageIcon className="mr-1 inline size-3.5 align-[-2px]" />
              Uses your chat model above — it must be vision-capable. Test it before relying on it;
              only the description text is stored.
            </span></span>
        </label>

        {result && <Alert tone={result.ok ? "info" : "critical"}>{result.text}</Alert>}

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
          <p className="mr-auto min-w-0 text-[11px] text-ink-3">
            Voice notes/images are sent to the provider only when enabled.
          </p>
          {d.voice_enabled && (
            <Button icon={<PlugZap />} loading={test.isPending && test.variables === "transcription"}
              disabled={dirty || save.isPending} onClick={() => test.mutate("transcription")}>
              Test transcription
            </Button>
          )}
          {d.image_enabled && (
            <Button icon={<PlugZap />} loading={test.isPending && test.variables === "vision"}
              disabled={save.isPending} onClick={() => test.mutate("vision")}>
              Test vision
            </Button>
          )}
          <Button variant="primary" icon={<Save />} loading={save.isPending}
            disabled={!dirty || test.isPending || forget.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </div>
      </div>
    </Card>
  );
}
