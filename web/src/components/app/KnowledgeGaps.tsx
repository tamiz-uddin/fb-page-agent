import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lightbulb, Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/misc";
import { api, type KnowledgeGap } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { keys } from "@/lib/queries";

/** Questions the agent had to hand over, so the owner can answer them once in knowledge.md. */
export function KnowledgeGaps({ onAdded }: { onAdded: (content: string) => void }) {
  const qc = useQueryClient();
  const data = useQuery({ queryKey: keys.suggestions, queryFn: api.knowledgeSuggestions });
  const refresh = useMutation({
    mutationFn: api.refreshKnowledgeSuggestions,
    onSuccess: (d) => {
      qc.setQueryData(keys.suggestions, d);
      if (!d.suggestions.length) toast.success("No gaps found in the last 14 days");
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const list = data.data?.suggestions ?? [];

  return (
    <Card>
      <CardHeader title="Questions you could answer once" icon={<Lightbulb />}
        subtitle={data.data?.generated_at
          ? `From messages handed to you in the last 14 days · checked ${timeAgo(data.data.generated_at)}`
          : "Finds questions the agent could not answer, so you can add the answer here."}
        right={<Button size="sm" icon={<RefreshCw />} loading={refresh.isPending} onClick={() => refresh.mutate()}>Find gaps</Button>} />
      {data.isError && (
        <div className="px-4 py-2.5.5">
          <QueryError title="Couldn't load knowledge gaps" error={data.error}
            retrying={data.isFetching} onRetry={() => data.refetch()} />
        </div>
      )}
      {list.length > 0 && (
        <ul className="divide-y divide-line">
          {list.map((g) => <GapRow key={g.question} gap={g} onAdded={onAdded} />)}
        </ul>
      )}
    </Card>
  );
}

function GapRow({ gap, onAdded }: { gap: KnowledgeGap; onAdded: (content: string) => void }) {
  const qc = useQueryClient();
  const [answer, setAnswer] = useState("");
  const add = useMutation({
    mutationFn: () => api.addKnowledge(gap.question, answer.trim()),
    onSuccess: (k) => {
      qc.setQueryData(keys.knowledge, k);
      qc.invalidateQueries({ queryKey: keys.suggestions });
      onAdded(k.content);
      toast.success("Added to knowledge", { description: "The agent can answer this from the next message." });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <li className="space-y-2 px-4 py-2.5.5">
      <p className="text-sm font-medium">
        {gap.question} <span className="ml-1 text-xs font-normal text-ink-3">asked {gap.count}×</span>
      </p>
      {gap.example && <p className="text-xs text-ink-3">e.g. "{gap.example}"</p>}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (answer.trim() && !add.isPending) add.mutate(); }}>
        <Input value={answer} onChange={(e) => setAnswer(e.target.value)} maxLength={2000}
          placeholder="Your answer" aria-label={`Answer to: ${gap.question}`} />
        <Button type="submit" size="md" icon={<Plus />} disabled={!answer.trim() || add.isPending} loading={add.isPending}>Add</Button>
      </form>
    </li>
  );
}
