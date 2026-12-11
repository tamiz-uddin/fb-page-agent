import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AudioLines, Save, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { TrainingCard } from "@/components/app/TrainingCard";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { Alert, Empty, Skeleton } from "@/components/ui/misc";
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

  const dirty = profile !== null && v && profile !== v.profile;

  return (
    <div className="pb-12">
      <PageHeader
        title="Training"
        subtitle="Teach the agent how to talk to people: what it handles, its personality, your rules and your voice."
        right={v && (
          <Segmented label="Use my voice in replies" value={v.enabled ? "on" : "off"}
            onChange={(x) => save.mutate({ enabled: x === "on" })}
            options={[{ value: "on", label: "On" }, { value: "off", label: "Off" }]} />
        )}
      />
      <div className="space-y-6 px-4 lg:px-8">
        <TrainingCard />
        <h2 className="pt-2 text-sm font-semibold tracking-tight">Your voice</h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <Stat label="Your replies to learn from" value={v?.examples} />
          <Stat label="Drafts you rewrote" value={v?.edits} />
          <Stat label="Profile last learned" value={v ? (v.learned_at ? timeAgo(v.learned_at) : "Never") : undefined} />
        </div>

        <Card>
          <CardHeader title="Your style profile" icon={<AudioLines />}
            subtitle="Sent to the model with every message. Learned automatically after every 10 new replies of yours; edit it freely."
            right={
              <div className="flex gap-2">
                <Button size="sm" icon={<Sparkles />} onClick={() => learn.mutate()} loading={learn.isPending}>Learn now</Button>
                <Button size="sm" variant="primary" icon={<Save />} disabled={!dirty}
                  onClick={() => profile !== null && save.mutate({ profile })} loading={save.isPending}>Save</Button>
              </div>
            } />
          <div className="p-5">
            {profile === null ? <Skeleton className="h-32 w-full" /> : (
              <Textarea value={profile} onChange={(e) => setProfile(e.target.value)} rows={10} maxLength={4000}
                aria-label="Style profile"
                placeholder={"- Starts with \"Assalamualaikum\" or \"Hi bhai/apu\"\n- Replies in the customer's language; Banglish when they use it\n- One or two short sentences, no emoji\n- Ends with \"Dhonnobad\""}
                className="font-mono text-[13px] leading-6" />
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Examples the agent learns from"
            subtitle="Replies you sent yourself. When you changed the agent's draft, its version is shown crossed out." />
          {examples.isLoading ? <div className="p-5"><Skeleton className="h-20 w-full" /></div>
            : !examples.data?.length ? (
              <Empty icon={<AudioLines />} title="No replies from you yet"
                hint="Reply to a few messages from the Inbox or Telegram. Each one becomes an example." />
            ) : (
              <ul className="divide-y divide-line">
                {examples.data.map((e) => (
                  <li key={e.id} className="grid gap-2 px-5 py-3.5 text-sm md:grid-cols-2">
                    <p className="text-ink-2"><span className="text-xs text-ink-3">They wrote · </span>{e.text}</p>
                    <div>
                      {e.draft && <p className="text-ink-3 line-through decoration-ink-3/60">{e.draft}</p>}
                      <p className="text-ink">{e.reply}</p>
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
    <Card className="px-5 py-4">
      <p className="text-xs text-ink-3">{label}</p>
      {value === undefined ? <Skeleton className="mt-2 h-7 w-16" /> : <p className="tabular mt-1 text-2xl font-semibold">{value}</p>}
    </Card>
  );
}
