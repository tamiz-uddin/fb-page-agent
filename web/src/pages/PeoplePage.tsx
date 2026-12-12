import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, Pause, Play, RefreshCw, Save, Search, Trash2, Users, X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/app/ConfirmDialog";
import { PageHeader } from "@/components/app/EventList";
import { PlatformTag, StatusBadge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Avatar, Empty, QueryError, Skeleton } from "@/components/ui/misc";
import { Select } from "@/components/ui/select";
import { api, avatarUrl, type Contact, type Relationship } from "@/lib/api";
import { shortDate, timeAgo } from "@/lib/format";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { useOpenEvent } from "@/router";

const displayName = (c: Pick<Contact, "name" | "sender_id">) => c.name || `Person …${c.sender_id.slice(-4)}`;
const tagList = (tags: string) => tags.split(",").map((t) => t.trim()).filter(Boolean);

const RELATIONSHIPS: { value: Relationship | "unset"; label: string }[] = [
  { value: "unset", label: "Not set" },
  { value: "partner", label: "Partner / girlfriend" },
  { value: "family", label: "Family" },
  { value: "friend", label: "Friend" },
  { value: "colleague", label: "Colleague" },
  { value: "other", label: "Other" },
];
const RELATIONSHIP_LABEL: Record<string, string> = Object.fromEntries(RELATIONSHIPS.map((r) => [r.value, r.label]));

export function PeoplePage() {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [tag, setTag] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  // Small screens show the list OR the person (with a back button), not both stacked.
  const [showDetail, setShowDetail] = useState(false);

  useEffect(() => {
    const t = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  const people = useQuery({ queryKey: keys.people(query, tag), queryFn: () => api.people({ q: query, tag }) });
  const list = people.data ?? [];
  const current = selected ?? list[0]?.id ?? null;

  return (
    <div>
      <PageHeader title="People"
        subtitle="Everyone who messaged or commented, and what the assistant remembers about them." />
      <div className="page-body grid gap-4 lg:grid-cols-[minmax(0,21rem)_minmax(0,1fr)]">
        <Card className={cn("max-h-[calc(100dvh-13rem)] flex-col overflow-hidden lg:flex lg:max-h-[calc(100dvh-10rem)]", showDetail ? "hidden" : "flex")}>
          <div className="space-y-2 border-b border-line p-3">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-3" />
              <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search names, notes, summaries"
                aria-label="Search people" className="pl-9" />
            </div>
            {tag && (
              <button onClick={() => setTag("")}
                className="inline-flex min-h-8 items-center gap-1 rounded-full bg-accent/12 px-2.5 py-0.5 text-xs text-accent">
                Tag: {tag} <X className="size-3" />
              </button>
            )}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {people.isError && list.length > 0 && (
              <div className="p-3 pb-0">
                <QueryError title="Couldn't refresh people" error={people.error}
                  retrying={people.isFetching} onRetry={() => people.refetch()} />
              </div>
            )}
            {people.isLoading ? (
              <div className="space-y-3 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
            ) : people.isError && !list.length ? (
              <div className="p-4">
                <QueryError title="Couldn't load people" error={people.error}
                  retrying={people.isFetching} onRetry={() => people.refetch()} />
              </div>
            ) : !list.length ? (
              <Empty icon={<Users />} title={query || tag ? "Nobody matches" : "No one yet"}
                hint={query || tag ? undefined : "People appear here after their first message or comment."} />
            ) : (
              <ul>
                {list.map((c) => (
                  <li key={c.id}>
                    <button onClick={() => { setSelected(c.id); setShowDetail(true); }} aria-current={current === c.id ? "true" : undefined}
                      className={cn("flex w-full items-start gap-3 border-b border-line px-3.5 py-2.5 text-left transition-colors hover:bg-hover",
                        current === c.id && "bg-active")}>
                      <Avatar name={displayName(c)} src={avatarUrl(c.id)} />
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-2">
                          <span className="truncate text-sm font-medium">{displayName(c)}</span>
                          <span className="ml-auto shrink-0 text-[11px] text-ink-3">{timeAgo(c.last_seen)}</span>
                        </span>
                        <span className="mt-0.5 line-clamp-1 text-xs text-ink-3">
                          {c.summary || `${c.message_count} message${c.message_count === 1 ? "" : "s"}`}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Card>

        <div className={cn("min-w-0", !showDetail && "hidden lg:block")}>
          <Button variant="ghost" size="sm" className="mb-2 lg:hidden" icon={<ArrowLeft />}
            onClick={() => setShowDetail(false)}>All people</Button>
          {current != null ? <PersonDetail key={current} id={current} onTag={setTag}
              onGone={() => { setSelected(null); setShowDetail(false); }} />
            : !people.isLoading && !people.isError && <div />}
        </div>
      </div>
    </div>
  );
}

function PersonDetail({ id, onTag, onGone }: { id: number; onTag: (t: string) => void; onGone: () => void }) {
  const qc = useQueryClient();
  const openEvent = useOpenEvent();
  const detail = useQuery({ queryKey: keys.person(id), queryFn: () => api.person(id) });
  type PersonForm = { name: string; tags: string; notes: string; summary: string; relationship: Relationship | "unset" };
  const [form, setForm] = useState<PersonForm | null>(null);
  // Snapshot the form started from: only fields changed against this are sent, so an
  // agent-updated summary/notes in the meantime is never overwritten by stale values.
  const [base, setBase] = useState<PersonForm | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [exporting, setExporting] = useState(false);
  const c = detail.data?.contact;
  const formOf = (x: Contact): PersonForm => ({
    name: x.name ?? "", tags: x.tags.replaceAll(",", ", "), notes: x.notes, summary: x.summary,
    relationship: x.relationship || "unset",
  });

  useEffect(() => {
    if (c && form === null) { setForm(formOf(c)); setBase(formOf(c)); }
    // formOf is rebuilt each render; only the first loaded contact should seed the form.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c, form]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["people"] });
    qc.invalidateQueries({ queryKey: keys.person(id) });
  };
  const save = useMutation({
    mutationFn: async () => {
      const f = form!, b = base!;
      const tagsOf = (t: string) => t.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean).sort().join(",");
      const patch: Parameters<typeof api.updatePerson>[1] = {};
      if (f.name !== b.name) patch.name = f.name;
      if (f.notes !== b.notes) patch.notes = f.notes;
      if (f.summary !== b.summary) patch.summary = f.summary;
      if (tagsOf(f.tags) !== tagsOf(b.tags)) patch.tags = f.tags.split(",").map((t) => t.trim()).filter(Boolean);
      if (f.relationship !== b.relationship) patch.relationship = f.relationship === "unset" ? "" : f.relationship;
      if (!Object.keys(patch).length) return c!;
      // Refetch first: if a field being saved changed on the server since the form
      // loaded (e.g. the agent rewrote the summary), stop instead of overwriting it.
      const fresh = (await api.person(id)).contact;
      const serverNow: Record<string, string> = {
        name: fresh.name ?? "", notes: fresh.notes, summary: fresh.summary,
        tags: tagsOf(fresh.tags), relationship: fresh.relationship,
      };
      const baseVal: Record<string, string> = {
        name: b.name, notes: b.notes, summary: b.summary,
        tags: tagsOf(b.tags), relationship: b.relationship === "unset" ? "" : b.relationship,
      };
      const patchVal: Record<string, string> = {
        name: f.name, notes: f.notes, summary: f.summary,
        tags: tagsOf(f.tags), relationship: f.relationship === "unset" ? "" : f.relationship,
      };
      for (const k of Object.keys(patch)) {
        if (serverNow[k] !== baseVal[k] && serverNow[k] !== patchVal[k]) {
          qc.setQueryData(keys.person(id), (old: typeof detail.data) =>
            old ? { ...old, contact: fresh } : old);
          throw new Error(
            `This person's ${k} changed since you opened the form, so saving would overwrite the newer value. ` +
            "Reload the person and re-apply your change.");
        }
      }
      return api.updatePerson(id, patch);
    },
    onSuccess: (updated) => {
      // Rebase onto the saved values, keeping anything typed while the save ran.
      setBase(formOf(updated));
      setForm((f) => (f ? { ...formOf(updated), ...Object.fromEntries(
        (Object.keys(f) as (keyof PersonForm)[])
          .filter((k) => base && f[k] !== base[k] && f[k] !== formOf(updated)[k])
          .map((k) => [k, f[k]])) } : f));
      invalidate();
      toast.success("Saved");
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const refresh = useMutation({
    mutationFn: () => api.refreshPerson(id),
    onSuccess: (c) => {
      invalidate();
      qc.invalidateQueries({ queryKey: ["threads"] });
      setForm((f) => (f ? { ...f, name: c.name ?? "" } : f));
      setBase((b) => (b ? { ...b, name: c.name ?? "" } : b));
      toast.success(c.name ? `Updated: ${c.name}` : "Facebook shared no profile for this person");
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const forgetFact = useMutation({
    mutationFn: (factId: number) => api.forgetFact(id, factId),
    onSuccess: invalidate,
    onError: (e: Error) => toast.error(e.message),
  });
  const forget = useMutation({
    mutationFn: () => api.forgetPerson(id),
    onSuccess: () => {
      setConfirm(false);
      qc.invalidateQueries({ queryKey: ["people"] });
      qc.invalidateQueries({ queryKey: ["events"] });
      toast.success("Everything about this person was deleted");
      onGone();
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const pause = useMutation({
    mutationFn: (hours: number) => api.pausePerson(id, hours),
    onSuccess: () => { invalidate(); toast.success("Agent paused for this person — their messages become drafts for you"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const resume = useMutation({
    mutationFn: () => api.resumePerson(id),
    onSuccess: () => { invalidate(); toast.success("Agent resumed for this person"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const paused = !!c && c.paused_until !== null && c.paused_until * 1000 > Date.now();

  async function exportData() {
    if (exporting) return;
    setExporting(true);
    try {
      const data = await api.exportPerson(id);
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: `person-${id}.json` });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setExporting(false);
    }
  }

  if (detail.isError && !c) {
    return (
      <Card className="p-4">
        <QueryError title="Couldn't load this person" error={detail.error}
          retrying={detail.isFetching} onRetry={() => detail.refetch()} />
      </Card>
    );
  }
  if (!c || !form || !base) {
    return <Card className="space-y-3 p-4"><Skeleton className="h-8 w-48" /><Skeleton className="h-24 w-full" /></Card>;
  }
  const dirty = form.name !== base.name || form.notes !== base.notes || form.summary !== base.summary
    || form.tags.split(",").map((t) => t.trim()).filter(Boolean).join(",")
      !== base.tags.split(",").map((t) => t.trim()).filter(Boolean).join(",")
    || form.relationship !== base.relationship;

  return (
    <div className="min-w-0 space-y-4">
      <Card>
        <div className="flex flex-wrap items-center gap-4 border-b border-line px-4 py-3">
          <Avatar name={displayName(c)} src={avatarUrl(c.id)} className="size-11 text-sm" />
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-base font-semibold">{displayName(c)}</h2>
            <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-ink-3">
              <PlatformTag platform={c.platform} />
              {c.relationship && (
                <span className="rounded-full bg-accent/12 px-2 py-0.5 text-[11px] text-accent">
                  {RELATIONSHIP_LABEL[c.relationship] ?? c.relationship}
                </span>
              )}
              {paused && (
                <span className="rounded-full bg-warning/15 px-2 py-0.5 text-[11px] text-warning">
                  agent paused until {new Date(c.paused_until! * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                </span>
              )}
              <span>{c.message_count} message{c.message_count === 1 ? "" : "s"}</span>
              <span>· first {shortDate(c.first_seen)}</span>
              <span>· last {timeAgo(c.last_seen)}</span>
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" icon={<RefreshCw />} loading={refresh.isPending}
              disabled={save.isPending || pause.isPending || resume.isPending} onClick={() => refresh.mutate()}>
              Refresh from Facebook
            </Button>
            {paused ? (
              <Button size="sm" icon={<Play />} loading={resume.isPending} disabled={pause.isPending} onClick={() => resume.mutate()}>Resume agent</Button>
            ) : (
              <>
                <Button size="sm" icon={<Pause />} loading={pause.isPending && pause.variables === 8}
                  disabled={pause.isPending || resume.isPending} onClick={() => pause.mutate(8)}>Pause 8h</Button>
                <Button size="sm" icon={<Pause />} loading={pause.isPending && pause.variables === 24}
                  disabled={pause.isPending || resume.isPending} onClick={() => pause.mutate(24)}>Pause 24h</Button>
              </>
            )}
            <Button size="sm" icon={<Download />} loading={exporting} onClick={exportData}>Export</Button>
            <Button size="sm" variant="danger" icon={<Trash2 />} disabled={forget.isPending} onClick={() => setConfirm(true)}>Forget</Button>
          </div>
        </div>
        <div className="grid gap-4 p-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="p-name">Name</Label>
            <Input id="p-name" value={form.name} maxLength={255} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </div>
          <div className="space-y-1.5">
            <Label>Relationship to you</Label>
            <Select label="Relationship to you" value={form.relationship} className="w-full"
              onChange={(v) => setForm({ ...form, relationship: v })} options={RELATIONSHIPS} />
            <p className="text-xs text-ink-3">The agent picks its tone from this (friend, family, partner …) in personal mode.</p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="p-tags">Tags (comma separated)</Label>
            <Input id="p-tags" value={form.tags} placeholder="vip, wholesale" onChange={(e) => setForm({ ...form, tags: e.target.value })} />
            <div className="flex flex-wrap gap-1">
              {tagList(c.tags).map((t) => (
                <button key={t} onClick={() => onTag(t)} className="rounded-full bg-panel-2 px-2 py-0.5 text-[11px] text-ink-2 hover:text-ink">
                  {t}
                </button>
              ))}
            </div>
          </div>
          <div className="space-y-1.5 md:col-span-2">
            <Label htmlFor="p-summary">Summary (written by the assistant, yours to correct)</Label>
            <Textarea id="p-summary" rows={2} maxLength={1000} value={form.summary}
              onChange={(e) => setForm({ ...form, summary: e.target.value })} />
          </div>
          <div className="space-y-1.5 md:col-span-2">
            <Label htmlFor="p-notes">Your notes (the agent reads these in direct messages)</Label>
            <Textarea id="p-notes" rows={3} maxLength={4000} value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>
          <div className="md:col-span-2">
            <Button variant="primary" size="sm" icon={<Save />} disabled={!dirty || save.isPending} loading={save.isPending}
              onClick={() => save.mutate()}>Save</Button>
          </div>
        </div>
      </Card>

      <Card>
        <CardHeader title="What the assistant remembers"
          subtitle="Facts picked up from direct messages. Remove anything wrong or that should not be kept." />
        {!detail.data?.facts.length ? (
          <p className="px-4 py-3 text-sm text-ink-3">Nothing yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {detail.data.facts.map((f) => (
              <li key={f.id} className="flex items-start gap-3 px-4 py-2 text-sm">
                <span className="flex-1">{f.text}</span>
                <span className="shrink-0 text-xs text-ink-3">{shortDate(f.created_at)}</span>
                <button aria-label="Remove this fact" disabled={forgetFact.isPending}
                  onClick={() => forgetFact.mutate(f.id)}
                  className="rounded p-0.5 text-ink-3 hover:bg-hover hover:text-critical disabled:pointer-events-none disabled:opacity-50">
                  <X className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card>
        <CardHeader title="Conversation" subtitle="Most recent first. Open one to reply." />
        <ul className="divide-y divide-line">
          {detail.data?.events.map((e) => (
            <li key={e.id}>
              <button onClick={() => openEvent(e.id)} className="flex w-full items-start gap-3 px-4 py-2.5 text-left text-sm hover:bg-hover">
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-1">{e.text}</span>
                  {e.reply && <span className="mt-0.5 line-clamp-1 text-xs text-ink-3">↳ {e.reply}</span>}
                </span>
                <StatusBadge status={e.status} />
                <span className="shrink-0 text-xs text-ink-3">{timeAgo(e.created_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      </Card>

      <ConfirmDialog open={confirm} onOpenChange={setConfirm} title={`Forget ${displayName(c)}?`}
        description="This permanently deletes their profile, your notes, the remembered facts and every stored message from them. It cannot be undone. Nothing is deleted on Facebook."
        action="Delete everything" loading={forget.isPending} onConfirm={() => forget.mutate()} />
    </div>
  );
}
