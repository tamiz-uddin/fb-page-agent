import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { HeartHandshake, Plus, Save, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { QueryError, Skeleton } from "@/components/ui/misc";
import { api, type Training } from "@/lib/api";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

const SCOPES: { value: Training["scope"]; title: string; body: string }[] = [
  {
    value: "personal",
    title: "Personal account",
    body: "Replies as you, to friends, family and your partner: casual, in your own style, never like an assistant. Plans, money, arguments, serious moments and \"is this really you?\" come to you.",
  },
  {
    value: "conversation",
    title: "Business, full conversation",
    body: "Handles the whole relationship: greetings, small talk, thanks, emotions, good and bad news, and business questions. Sends a kind holding reply and flags you when it needs you.",
  },
  {
    value: "business",
    title: "Business, questions only",
    body: "Answers business questions from Knowledge. Small talk and anything personal comes to you.",
  },
];

const ABOUT_ME_EXAMPLE =
  "I'm Rafi, 24, software engineer in Dhaka. Close friends call me \"dost\". With friends I use \"tui\", with elders \"apni\". I joke a lot, keep texts short, use \"haha\" not emoji. My girlfriend is Nusrat.";

const PERSONA_EXAMPLE =
  "Warm and respectful, like a helpful older brother. Calls men \"bhai\" and women \"apu\". Light humour when the other person jokes. Patient with first-time buyers. Never pushy.";

export function TrainingCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.training, queryFn: api.training });
  const [persona, setPersona] = useState<string | null>(null);
  const [rule, setRule] = useState("");
  const t = q.data;

  useEffect(() => {
    if (t && persona === null) setPersona(t.persona);
  }, [t, persona]);

  const save = useMutation({
    mutationFn: (body: Partial<Training>) => api.saveTraining(body),
    onSuccess: (next) => { qc.setQueryData(keys.training, next); toast.success("Saved", { description: "Used from the next message." }); },
    onError: (e: Error) => toast.error(e.message),
  });

  const addRule = (e: FormEvent) => {
    e.preventDefault();
    if (!t || !rule.trim() || save.isPending) return;
    save.mutate({ rules: [...t.rules, rule.trim()] }, { onSuccess: () => setRule("") });
  };

  const personal = t?.scope === "personal";

  if (q.isError && !t) {
    return (
      <Card className="p-5">
        <QueryError title="Couldn't load training settings" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      </Card>
    );
  }
  if (!t || persona === null) return <Card className="p-5"><Skeleton className="h-40 w-full" /></Card>;

  return (
    <Card>
      <CardHeader title="Conversation skills" icon={<HeartHandshake />}
        subtitle="What the agent handles on its own, how it comes across, and your rules. Facts always come from Knowledge." />
      <div className="space-y-6 p-5">
        <div role="radiogroup" aria-label="What the agent handles" className="grid gap-3 md:grid-cols-3">
          {SCOPES.map((s) => (
            <button key={s.value} role="radio" aria-checked={t.scope === s.value} disabled={save.isPending}
              onClick={() => save.mutate({ scope: s.value })}
              className={cn("rounded-xl border p-4 text-left transition-colors disabled:pointer-events-none disabled:opacity-60",
                t.scope === s.value ? "border-accent bg-accent/8 ring-1 ring-accent/40" : "border-line hover:bg-hover")}>
              <p className="text-sm font-semibold">{s.title}</p>
              <p className="mt-1 text-xs leading-relaxed text-ink-3">{s.body}</p>
            </button>
          ))}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="persona">{personal ? "About you" : "Personality"}</Label>
          <Textarea id="persona" rows={3} maxLength={3000} value={persona} placeholder={personal ? ABOUT_ME_EXAMPLE : PERSONA_EXAMPLE}
            onChange={(e) => setPersona(e.target.value)} />
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs text-ink-3">{personal
              ? "Who you are and how you talk to people. Note who each person is to you (best friend, mother, partner) on the People page."
              : "How it should come across. Your style profile below covers wording; this covers attitude."}</p>
            <Button size="sm" variant="primary" icon={<Save />} disabled={persona === t.persona} loading={save.isPending}
              onClick={() => save.mutate({ persona })}>Save</Button>
          </div>
        </div>

        <div className="space-y-2">
          <Label htmlFor="new-rule">Your rules</Label>
          {t.rules.length > 0 && (
            <ul className="divide-y divide-line rounded-xl border border-line">
              {t.rules.map((r, i) => (
                <li key={`${i}-${r}`} className="flex items-start gap-3 px-3 py-2 text-sm">
                  <span className="flex-1">{r}</span>
                  <button aria-label={`Remove rule: ${r}`} disabled={save.isPending}
                    className="rounded p-0.5 text-ink-3 hover:bg-hover hover:text-critical disabled:pointer-events-none disabled:opacity-50"
                    onClick={() => save.mutate({ rules: t.rules.filter((_, j) => j !== i) })}><X className="size-4" /></button>
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={addRule} className="flex gap-2">
            <Input id="new-rule" value={rule} maxLength={300} onChange={(e) => setRule(e.target.value)}
              placeholder={personal ? "e.g. Never reply to my boss, leave it for me · Call my mother \"ammu\"" : "e.g. Never promise same-day delivery · Always thank people for reviews"} />
            <Button type="submit" icon={<Plus />} disabled={!rule.trim() || save.isPending} loading={save.isPending}>Add</Button>
          </form>
        </div>

        <p className="rounded-xl bg-panel-2/60 px-4 py-3 text-xs leading-relaxed text-ink-3">
          {personal
            ? "Always on: it never makes up where you are or what you're doing, never agrees to plans, money or favours for you, never denies being an AI if someone sincerely asks (it leaves that to you), and leaves arguments, bad news and anything intimate to you."
            : "Always on, whatever you set: it never invents prices or policies, never decides refunds itself, tells people honestly that it is the Page's assistant if they sincerely ask, and flags crises, legal threats and harassment to you after a caring reply."}
        </p>
      </div>
    </Card>
  );
}
