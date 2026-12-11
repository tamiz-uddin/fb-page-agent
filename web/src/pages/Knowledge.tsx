import { BookOpen, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { PageHeader } from "../components/Layout";
import { Button, Card, Skeleton, timeAgo } from "../components/ui";

export function KnowledgePage() {
  const [content, setContent] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.knowledge().then((k) => {
      setContent(k.content);
      setSaved(k.content);
      setUpdatedAt(k.updated_at);
    }).catch((e) => setError(e.message));
  }, []);

  const dirty = content !== null && content !== saved;

  async function save() {
    if (content === null) return;
    setBusy(true);
    setError(null);
    try {
      const k = await api.saveKnowledge(content);
      setSaved(k.content);
      setUpdatedAt(k.updated_at);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (dirty) save();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="pb-10">
      <PageHeader
        title="Knowledge"
        subtitle="Facts the agent may use in replies: hours, prices, delivery, policies. It answers only from this."
        right={
          <div className="flex items-center gap-3">
            <span className="text-xs text-ink-3">
              {dirty ? "Unsaved changes" : updatedAt ? `Saved ${timeAgo(updatedAt)}` : ""}
            </span>
            <Button variant="primary" onClick={save} disabled={!dirty} loading={busy} icon={<Save className="size-4" />}>Save</Button>
          </div>
        }
      />
      <div className="px-6 lg:px-8">
        {error && <p className="mb-3 rounded-lg bg-critical/10 px-3 py-2 text-xs text-[#f07172] ring-1 ring-critical/30">{error}</p>}
        <Card>
          <div className="flex items-center gap-2 border-b border-line px-5 py-2.5 text-xs text-ink-3">
            <BookOpen className="size-3.5" /> knowledge.md · Markdown · changes apply to the next message
          </div>
          {content === null ? (
            <div className="space-y-2 p-5"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/3" /></div>
          ) : (
            <textarea
              value={content}
              onChange={(e) => setContent(e.target.value)}
              spellCheck={false}
              aria-label="Knowledge base"
              placeholder={"## Opening hours\nSat–Thu 10am–8pm\n\n## Delivery\nDhaka 1–2 days, 60 Tk"}
              className="block min-h-[60vh] w-full resize-y rounded-b-xl bg-transparent px-5 py-4 font-mono text-[13px] leading-6 text-ink outline-none placeholder:text-ink-3"
            />
          )}
        </Card>
        <p className="mt-3 text-xs text-ink-3">Do not put passwords, tokens or customers' personal details here: the text is sent to the language model with every message.</p>
      </div>
    </div>
  );
}
