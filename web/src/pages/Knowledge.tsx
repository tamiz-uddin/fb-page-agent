import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Save, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { KnowledgeGaps } from "@/components/app/KnowledgeGaps";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, Kbd, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { keys, knowledgeQuery } from "@/lib/queries";
import { modKey } from "@/lib/utils";

export function KnowledgePage() {
  const qc = useQueryClient();
  const knowledge = useQuery(knowledgeQuery);
  const [content, setContent] = useState<string | null>(null);

  useEffect(() => {
    if (knowledge.data && content === null) setContent(knowledge.data.content);
  }, [knowledge.data, content]);

  const save = useMutation({
    mutationFn: (text: string) => api.saveKnowledge(text),
    onSuccess: (k) => {
      qc.setQueryData(keys.knowledge, k);
      toast.success("Knowledge saved", { description: "The agent uses it from the next message." });
    },
    onError: (e) => toast.error(e.message),
  });

  const saved = knowledge.data?.content ?? "";
  const dirty = content !== null && content !== saved;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (dirty && content !== null) save.mutate(content);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dirty, content, save]);

  // Warn before leaving the tab with unsaved edits.
  useEffect(() => {
    if (!dirty) return;
    const onLeave = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", onLeave);
    return () => window.removeEventListener("beforeunload", onLeave);
  }, [dirty]);

  const lines = content?.split("\n").length ?? 0;

  return (
    <div className="pb-12">
      <PageHeader
        title="Knowledge"
        subtitle="Facts the agent may use in replies: hours, prices, delivery, policies. It answers only from this."
        right={
          <div className="flex items-center gap-3">
            <span className="text-xs text-ink-3" aria-live="polite">
              {dirty ? <span className="text-warning">Unsaved changes</span> : knowledge.data?.updated_at ? `Saved ${timeAgo(knowledge.data.updated_at)}` : ""}
            </span>
            <Button variant="primary" onClick={() => content !== null && save.mutate(content)} disabled={!dirty}
              loading={save.isPending} icon={<Save />}>Save</Button>
          </div>
        }
      />
      <div className="space-y-4 px-4 lg:px-8">
        <KnowledgeGaps onAdded={(c) => { if (!dirty) setContent(c); else toast.info("Added. Save or discard your edits to see it."); }} />
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-line bg-panel-2/50 px-5 py-2.5 text-xs text-ink-3">
            <BookOpen className="size-3.5" />
            <span className="font-mono">knowledge.md</span>
            <span className="ml-auto tabular">{lines} lines · {content?.length ?? 0} characters</span>
            <span className="hidden items-center gap-1 sm:inline-flex"><Kbd>{modKey}</Kbd><Kbd>S</Kbd> save</span>
          </div>
          {content === null ? (
            <div className="space-y-2 p-5"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/3" /></div>
          ) : (
            <textarea
              value={content}
              onChange={(e) => setContent(e.target.value)}
              spellCheck={false}
              aria-label="Knowledge base (Markdown)"
              placeholder={"## Opening hours\nSat–Thu 10am–8pm\n\n## Delivery\nDhaka 1–2 days, 60 Tk"}
              className="block min-h-[60vh] w-full resize-y bg-transparent px-5 py-4 font-mono text-[13px] leading-6 text-ink outline-none placeholder:text-ink-3"
            />
          )}
        </Card>
        <Alert tone="warning" icon={<ShieldAlert />}>
          <strong>Keep secrets out.</strong> Do not put passwords, tokens or customers' personal details here: this text is sent to the language model with every message.
        </Alert>
      </div>
    </div>
  );
}
