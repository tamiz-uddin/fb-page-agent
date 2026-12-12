import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AudioLines, BookOpen, Save, Sparkles, Trash2, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { TrainingCard } from "@/components/app/TrainingCard";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { Alert, Empty, QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { keys } from "@/lib/queries";

export function VoicePage() {
  const qc = useQueryClient();
  const voice = useQuery({ queryKey: keys.voice, queryFn: api.voice });
  const examples = useQuery({ queryKey: keys.voiceExamples, queryFn: () => api.voiceExamples(30) });
  const [profile, setProfile] = useState<string | null>(null);
  const v = voice.data;

  useEffect(() => {
    if (v && profile === null) setProfile(v.profile);
  }, [v, profile]);

  const save = useMutation({
    mutationFn: api.saveVoice,
    onSuccess: (s) => { qc.setQueryData(keys.voice, s); toast.success("Saved"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const learn = useMutation({
    mutationFn: api.learnVoice,
    onSuccess: (s) => {
      qc.setQueryData(keys.voice, s);
      setProfile(s.profile);
      toast.success("Style profile updated", { description: "Read it below and adjust anything that is off." });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const [importText, setImportText] = useState("");
  const importExamples = useMutation({
    mutationFn: (text: string) => api.importVoiceExamples(text),
    onSuccess: (res) => {
      setImportText("");
      qc.invalidateQueries({ queryKey: keys.voiceExamples });
      qc.invalidateQueries({ queryKey: keys.voice });
      toast.success(res.added ? `Imported ${res.added} example${res.added === 1 ? "" : "s"}` : "Nothing imported",
        { description: res.notes.join(" · ") || undefined });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const removeExample = useMutation({
    mutationFn: (id: number) => api.deleteVoiceExample(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.voiceExamples });
      qc.invalidateQueries({ queryKey: keys.voice });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const pretraining = useQuery({ queryKey: keys.pretraining, queryFn: api.pretraining });
  const [pack, setPack] = useState<string | null>(null);
  useEffect(() => {
    if (pretraining.data && pack === null) setPack(pretraining.data.content);
  }, [pretraining.data, pack]);
  const savePack = useMutation({
    mutationFn: (text: string) => api.savePretraining(text),
    onSuccess: (p) => {
      qc.setQueryData(keys.pretraining, p);
      toast.success("Pretraining saved", { description: "Used from the next message in personal mode." });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const packDirty = pack !== null && pretraining.data && pack !== pretraining.data.content;

  const dirty = profile !== null && v && profile !== v.profile;

  return (
    <div>
      <PageHeader
        title="Training"
        subtitle="Teach the agent how to talk to people: what it handles, its personality, your rules and your voice."
        right={v && (
          <Segmented label="Use my voice in replies" value={v.enabled ? "on" : "off"} disabled={save.isPending}
            onChange={(x) => save.mutate({ enabled: x === "on" })}
            options={[{ value: "on", label: "On" }, { value: "off", label: "Off" }]} />
        )}
      />
      <div className="page-body space-y-4">
        {voice.isError && (
          <QueryError title="Couldn't load your voice profile" error={voice.error}
            retrying={voice.isFetching} onRetry={() => voice.refetch()} />
        )}
        {pretraining.isError && (
          <QueryError title="Couldn't load the pretraining pack" error={pretraining.error}
            retrying={pretraining.isFetching} onRetry={() => pretraining.refetch()} />
        )}
        {examples.isError && (
          <QueryError title="Couldn't load voice examples" error={examples.error}
            retrying={examples.isFetching} onRetry={() => examples.refetch()} />
        )}
        <TrainingCard />
        <h2 className="pt-2 text-sm font-semibold tracking-tight">Your voice</h2>
        <div className="grid grid-cols-3 gap-3">
          <Stat label="Examples to learn from (live + imported)" value={v?.examples ?? (voice.isError ? "—" : undefined)} />
          <Stat label="Drafts you rewrote" value={v?.edits ?? (voice.isError ? "—" : undefined)} />
          <Stat label="Profile last learned" value={v ? (v.learned_at ? timeAgo(v.learned_at) : "Never") : voice.isError ? "—" : undefined} />
        </div>

        <Card>
          <CardHeader title="Your style profile" icon={<AudioLines />}
            subtitle="Sent to the model with every message. Learned automatically after every 10 new replies of yours; edit it freely."
            right={
              <div className="flex gap-2">
                <Button size="sm" icon={<Sparkles />} onClick={() => learn.mutate()} loading={learn.isPending}
                  disabled={save.isPending || profile === null}>Learn now</Button>
                <Button size="sm" variant="primary" icon={<Save />} disabled={!dirty || learn.isPending}
                  onClick={() => profile !== null && save.mutate({ profile })} loading={save.isPending}>Save</Button>
              </div>
            } />
          <div className="p-4">
            {profile === null ? (voice.isError
              ? <p className="text-sm text-ink-3">Nothing loaded — use Retry above.</p>
              : <Skeleton className="h-32 w-full" />) : (
              <Textarea value={profile} onChange={(e) => setProfile(e.target.value)} rows={10} maxLength={4000}
                aria-label="Style profile"
                placeholder={"- Starts with \"Assalamualaikum\" or \"Hi bhai/apu\"\n- Replies in the customer's language; Banglish when they use it\n- One or two short sentences, no emoji\n- Ends with \"Dhonnobad\""}
                className="font-mono text-[13px] leading-6" />
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Pretraining pack" icon={<BookOpen />}
            subtitle="pretraining.md — built-in playbooks for personal mode: tone per relationship (friend, girlfriend, bhai/bon, elders, colleagues), language/script matching (Bangla, Banglish, English), light flirting with hard limits, and how to keep conversations flowing. Sent with every message; your voice profile and examples decide the exact wording. Edit it to match how YOU actually talk."
            right={<Button size="sm" variant="primary" icon={<Save />} disabled={!packDirty}
              onClick={() => pack !== null && savePack.mutate(pack)} loading={savePack.isPending}>Save</Button>} />
          <div className="p-4">
            {pack === null ? (pretraining.isError
              ? <p className="text-sm text-ink-3">Nothing loaded — use Retry above.</p>
              : <Skeleton className="h-40 w-full" />) : (
              <Textarea value={pack} onChange={(e) => setPack(e.target.value)} rows={16} maxLength={100_000}
                aria-label="Pretraining pack (Markdown)"
                className="font-mono text-[13px] leading-6" />
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Import past chats" icon={<Upload />}
            subtitle="Paste an old conversation so the agent learns your style from day one, not just from new replies. One message per line: 'them:' for the other person, 'me:' for you. Put 'draft:' before a 'me:' line to record an assistant draft you rewrote. Or paste a JSON list of {incoming, reply}."
            right={<Button size="sm" icon={<Upload />} disabled={!importText.trim()} loading={importExamples.isPending}
              onClick={() => importExamples.mutate(importText)}>Import</Button>} />
          <div className="p-4">
            <Textarea value={importText} onChange={(e) => setImportText(e.target.value)} rows={8}
              aria-label="Paste a past chat"
              placeholder={"them: assalamualaikum\nme: wa alaikumussalam! kemon acho?\nthem: valo, tui?\nme: ei asi, tumi kemon?"}
              className="font-mono text-[13px] leading-6" />
          </div>
        </Card>

        <Card>
          <CardHeader title="Examples the agent learns from"
            subtitle="Replies you sent yourself, plus imported past chats. When you changed the agent's draft, its version is shown crossed out." />
          {examples.isLoading ? <div className="p-4"><Skeleton className="h-20 w-full" /></div>
            : !examples.data?.length ? (examples.isError ? (
              <p className="px-4 py-3 text-sm text-ink-3">Nothing loaded — use Retry above.</p>
            ) : (
              <Empty icon={<AudioLines />} title="No examples yet"
                hint="Import a past chat above, or reply to a few messages yourself from the Inbox or Telegram. Each one becomes an example." />
            )) : (
              <ul className="divide-y divide-line">
                {examples.data.map((e) => (
                  <li key={`${e.source}:${e.id}`} className="grid gap-2 px-4 py-2.5.5 text-sm md:grid-cols-[1fr_1fr_auto]">
                    <p className="text-ink-2"><span className="text-xs text-ink-3">They wrote · </span>{e.text}</p>
                    <div>
                      {e.draft && <p className="text-ink-3 line-through decoration-ink-3/60">{e.draft}</p>}
                      <p className="text-ink">{e.reply}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={`rounded-full px-2 py-0.5 text-[11px] ${e.source === "import" ? "bg-accent/10 text-accent" : "bg-panel-2 text-ink-3"}`}>
                        {e.source === "import" ? "imported" : "live"}
                      </span>
                      {e.source === "import" && (
                        <button aria-label="Delete example" title="Delete example" disabled={removeExample.isPending}
                          className="grid size-8 shrink-0 place-items-center rounded-md text-ink-3 hover:bg-hover hover:text-critical disabled:pointer-events-none disabled:opacity-50"
                          onClick={() => removeExample.mutate(e.id)}><Trash2 className="size-4" /></button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
        </Card>

        <Alert tone="info">
          Examples teach style only. Facts in replies still come from Knowledge, so the agent will not repeat an old price
          just because you once wrote it.
        </Alert>
      </div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number | string | undefined }) {
  return (
    <Card className="px-4 py-3">
      <p className="text-xs text-ink-3">{label}</p>
      {value === undefined ? <Skeleton className="mt-2 h-7 w-16" /> : <p className="tabular mt-1 text-xl font-semibold">{value}</p>}
    </Card>
  );
}
