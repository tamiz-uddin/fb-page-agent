import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Save, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { KnowledgeGaps } from "@/components/app/KnowledgeGaps";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, Kbd, QueryError, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { keys, knowledgeQuery } from "@/lib/queries";
import { modKey } from "@/lib/utils";

export function KnowledgePage() {
  const qc = useQueryClient();
  const knowledge = useQuery(knowledgeQuery);
  const [content, setContent] = useState<string | null>(null);
  // The server content the editor started from. Saving compares against this so a
  // Q&A added meanwhile (here or elsewhere) is merged in, not silently deleted.
  const [base, setBase] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);

  useEffect(() => {
    if (knowledge.data && content === null) {
      setContent(knowledge.data.content);
      setBase(knowledge.data.content);
    }
  }, [knowledge.data, content]);

  const save = useMutation({
    mutationFn: async ({ text, from }: { text: string; from: string }) => {
      const server = await api.knowledge();
      qc.setQueryData(keys.knowledge, server);
      if (server.content === from || server.content === text) {
        return server.content === text ? server : api.saveKnowledge(text);
      }
      // The server copy moved since the editor loaded. Appended Q&As (the
      // /knowledge/add path) merge cleanly onto the edited text; anything else
      // is a real conflict and must not overwrite the newer copy.
      const fromTrimmed = from.replace(/\n+$/, "");
      if (server.content.startsWith(fromTrimmed)) {
        const addition = server.content.slice(fromTrimmed.length);
        if (addition.trim() && !text.includes(addition.trim())) {
          return api.saveKnowledge(text.replace(/\n+$/, "") + addition);
        }
        return api.saveKnowledge(text);
      }
      throw new Error(
        "Knowledge changed on the server since you opened it, so saving would overwrite the newer copy. " +
        "Your edits are still here — load the latest version and re-apply them.");
    },
    onSuccess: (k) => {
      qc.setQueryData(keys.knowledge, k);
      setContent(k.content);
      setBase(k.content);
      setConflict(false);
      toast.success("Knowledge saved", { description: "The agent uses it from the next message." });
    },
    onError: (e) => {
      if (e.message.startsWith("Knowledge changed on the server")) setConflict(true);
      toast.error(e.message);
    },
  });

  const dirty = content !== null && base !== null && content !== base;
  const startSave = () => {
    if (dirty && content !== null && base !== null && !save.isPending) {
      save.mutate({ text: content, from: base });
    }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        startSave();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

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
            <Button variant="primary" onClick={startSave} disabled={!dirty}
              loading={save.isPending} icon={<Save />}>Save</Button>
          </div>
        }
      />
      <div className="space-y-4 px-4 lg:px-8">
        {knowledge.isError && (
          <QueryError title="Couldn't load knowledge" error={knowledge.error}
            retrying={knowledge.isFetching} onRetry={() => knowledge.refetch()} />
        )}
        {conflict && (
          <Alert tone="warning">
            <strong>Knowledge changed on the server.</strong> Saving now would overwrite the newer copy,
            so it was stopped. Your edits are still in the editor below.{" "}
            <button className="font-medium underline" disabled={save.isPending}
              onClick={async () => {
                const latest = await api.knowledge().catch(() => null);
                if (latest) {
                  qc.setQueryData(keys.knowledge, latest);
                  setContent(latest.content);
                  setBase(latest.content);
                  setConflict(false);
                }
              }}>Discard my edits and load the latest</button>
          </Alert>
        )}
        <KnowledgeGaps onAdded={(c) => {
          // Keep `base` untouched while dirty: save-time merging then preserves the added Q&A.
          if (!dirty) { setContent(c); setBase(c); }
          else toast.info("Added to knowledge. It will be kept when you save your edits.");
        }} />
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-line bg-panel-2/50 px-5 py-2.5 text-xs text-ink-3">
            <BookOpen className="size-3.5" />
            <span className="font-mono">knowledge.md</span>
            <span className="ml-auto tabular">{lines} lines · {content?.length ?? 0} characters</span>
            <span className="hidden items-center gap-1 sm:inline-flex"><Kbd>{modKey}</Kbd><Kbd>S</Kbd> save</span>
          </div>
          {content === null ? (knowledge.isError ? (
            <p className="p-5 text-sm text-ink-3">Nothing loaded — use Retry above.</p>
          ) : (
            <div className="space-y-2 p-5"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/3" /></div>
          )) : (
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
