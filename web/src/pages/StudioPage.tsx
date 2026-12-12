import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Check, ExternalLink, Send, Sparkles, SquarePen, Trash2, Undo2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/app/ConfirmDialog";
import { PageHeader } from "@/components/app/EventList";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Alert, Empty, QueryError, Skeleton } from "@/components/ui/misc";
import { api, type Post, type PostStatus } from "@/lib/api";
import { fullTime, timeAgo } from "@/lib/format";
import { healthQuery, keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

const GROUPS: { status: PostStatus[]; title: string; hint: string }[] = [
  { status: ["pending"], title: "Waiting for your approval", hint: "Also sent to Telegram with Approve and Discard buttons." },
  { status: ["scheduled", "publishing"], title: "Scheduled", hint: "Published by the server at the set time." },
  { status: ["draft", "failed"], title: "Drafts", hint: "Not sent anywhere yet." },
  { status: ["published"], title: "Published", hint: "Live on your Page." },
];

const STATUS_STYLE: Record<PostStatus, string> = {
  draft: "bg-panel-2 text-ink-2",
  pending: "bg-warning/12 text-warning",
  scheduled: "bg-accent/12 text-accent",
  publishing: "bg-accent/12 text-accent",
  published: "bg-good/12 text-good",
  failed: "bg-critical/12 text-critical",
};

/** <input type="datetime-local"> value in the browser's time zone. */
function toLocalInput(ts: number | null) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}
const fromLocalInput = (v: string) => (v ? new Date(v).getTime() / 1000 : null);

export function StudioPage() {
  const posts = useQuery({ queryKey: keys.posts, queryFn: api.posts });
  const health = useQuery(healthQuery);
  const [editing, setEditing] = useState<Post | "new" | null>(null);
  const [seed, setSeed] = useState<{ text: string; brief: string } | null>(null);
  const cannotPublish = health.data?.token.ok && health.data.token.can_publish === false;

  return (
    <div className="pb-12">
      <PageHeader title="Studio" subtitle="Page posts written in your voice. Nothing is published until you approve it."
        right={<Button variant="primary" icon={<SquarePen />} onClick={() => { setSeed(null); setEditing("new"); }}>New post</Button>} />
      <div className="space-y-6 px-4 lg:px-8">
        {health.isError && (
          <QueryError title="Couldn't check publishing permission" error={health.error}
            retrying={health.isFetching} onRetry={() => health.refetch()} />
        )}
        {posts.isError && (
          <QueryError title="Couldn't load posts" error={posts.error}
            retrying={posts.isFetching} onRetry={() => posts.refetch()} />
        )}
        {cannotPublish && (
          <Alert tone="warning">
            <strong>Publishing is not allowed yet.</strong> The Page token lacks the <code>pages_manage_posts</code> permission.
            Generate a new token in the Graph API Explorer with that permission added, then restart the server. Drafts and
            approvals work meanwhile.
          </Alert>
        )}
        <Writer onUse={(text, brief) => { setSeed({ text, brief }); setEditing("new"); }} />
        {editing && <Editor key={editing === "new" ? `new-${seed?.text ?? ""}` : editing.id}
          post={editing === "new" ? null : editing} seed={seed} onClose={() => setEditing(null)} />}
        {posts.isLoading ? <Skeleton className="h-40 w-full" /> : !posts.data?.length ? (posts.isError ? null : (
          <Card><Empty icon={<SquarePen />} title="No posts yet" hint="Describe a post above and pick the draft you like." /></Card>
        )) : GROUPS.map((g) => {
          const items = posts.data.filter((p) => g.status.includes(p.status));
          if (!items.length) return null;
          return (
            <Card key={g.title}>
              <CardHeader title={`${g.title} · ${items.length}`} subtitle={g.hint} />
              <ul className="divide-y divide-line">
                {items.map((p) => <PostRow key={p.id} post={p} onEdit={() => setEditing(p)} />)}
              </ul>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

function Writer({ onUse }: { onUse: (text: string, brief: string) => void }) {
  const [brief, setBrief] = useState("");
  const gen = useMutation({
    mutationFn: () => api.generatePosts(brief.trim(), 3),
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <Card>
      <CardHeader title="Write with the assistant" icon={<Sparkles />}
        subtitle="Say what the post is about; include any facts (prices, dates) it should mention. It writes in your voice." />
      <div className="space-y-3 p-5">
        <Textarea rows={3} maxLength={2000} value={brief} onChange={(e) => setBrief(e.target.value)}
          aria-label="What the post is about"
          placeholder="Eid collection is in: 20 new panjabi designs, 10% off until 25 December, home delivery all over Dhaka" />
        <Button variant="primary" icon={<Sparkles />} disabled={brief.trim().length < 3} loading={gen.isPending}
          onClick={() => gen.mutate()}>Write 3 drafts</Button>
        {gen.data && (
          <div className="grid gap-3 lg:grid-cols-3">
            {gen.data.drafts.map((d, i) => (
              <div key={i} className="flex flex-col rounded-xl border border-line bg-panel-2/50 p-4">
                <p className="flex-1 whitespace-pre-wrap text-sm">{d}</p>
                <Button size="sm" className="mt-3 self-start" disabled={gen.isPending} onClick={() => onUse(d, brief)}>Use this</Button>
              </div>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}

function Editor({ post, seed, onClose }: { post: Post | null; seed: { text: string; brief: string } | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [text, setText] = useState(post?.text ?? seed?.text ?? "");
  const [link, setLink] = useState(post?.link ?? "");
  const [when, setWhen] = useState(toLocalInput(post?.scheduled_at ?? null));
  const [confirmPending, setConfirmPending] = useState<boolean | null>(null);
  const changed = !post || text.trim() !== post.text || link.trim() !== (post.link ?? "")
    || fromLocalInput(when) !== post.scheduled_at;
  const save = useMutation({
    mutationFn: async (submit: boolean) => {
      const body = { text: text.trim(), link: link.trim(), scheduled_at: fromLocalInput(when), brief: seed?.brief };
      if (post?.status === "pending" && changed) {
        // Editing a post that is awaiting approval must not leave it pending with the
        // Telegram approver looking at the old text: pull it back to drafts first
        // (existing unschedule endpoint), then save, then optionally re-submit so a
        // fresh approval message with the new text is sent.
        await api.unschedulePost(post.id);
      }
      const saved = post ? await api.updatePost(post.id, body) : await api.createPost(body);
      return submit ? api.submitPost(saved.id) : saved;
    },
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: keys.posts });
      setConfirmPending(null);
      toast.success(p.status === "pending" ? "Sent for approval" : "Draft saved",
        post?.status === "pending" && p.status !== "pending"
          ? { description: "Moved back to drafts — send it for approval again when ready." } : undefined);
      onClose();
    },
    onError: (e: Error) => { setConfirmPending(null); toast.error(e.message); },
  });
  const startSave = (submit: boolean) => {
    if (save.isPending || !text.trim() || (post && !changed && !submit)) return;
    if (post?.status === "pending") setConfirmPending(submit);
    else save.mutate(submit);
  };
  return (
    <Card className="border-accent/40">
      <CardHeader title={post ? `Edit post P${post.id}` : "New post"}
        subtitle={post?.status === "scheduled"
          ? "Saving moves it back to drafts; approve it again afterwards."
          : post?.status === "pending"
            ? "Waiting for approval on Telegram. Saving changes moves it back to drafts so the old text cannot be approved; send it for approval again afterwards."
            : undefined} />
      <div className="grid gap-4 p-5 md:grid-cols-[minmax(0,1fr)_16rem]">
        <div className="space-y-1.5">
          <Label htmlFor="post-text">Post</Label>
          <Textarea id="post-text" rows={8} maxLength={5000} value={text} onChange={(e) => setText(e.target.value)} />
          <p className="text-right text-xs text-ink-3 tabular">{text.length} / 5000</p>
        </div>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="post-link">Link (optional)</Label>
            <Input id="post-link" type="url" placeholder="https://" value={link} onChange={(e) => setLink(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="post-when">Publish at (empty: when approved)</Label>
            <Input id="post-when" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
          </div>
        </div>
      </div>
      <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">
        <Button disabled={save.isPending} onClick={onClose}>Cancel</Button>
        <Button disabled={!text.trim() || save.isPending || (!!post && !changed)}
          loading={save.isPending && save.variables === false} onClick={() => startSave(false)}>Save draft</Button>
        <Button variant="primary" icon={<Send />}
          disabled={!text.trim() || save.isPending || (!!post && !changed && post.status === "pending")}
          loading={save.isPending && save.variables === true}
          onClick={() => startSave(true)}>Send for approval</Button>
      </div>
      <ConfirmDialog open={confirmPending !== null} onOpenChange={(o) => !o && setConfirmPending(null)}
        danger={false}
        title="This post is waiting for approval"
        description={confirmPending
          ? "Saving pulls it back to drafts, applies your changes, then sends a fresh approval request with the new text. The old Telegram message still shows the previous text."
          : "Saving pulls it back to drafts and applies your changes. It will not be published until you send it for approval again. The old Telegram message still shows the previous text."}
        action={confirmPending ? "Save and re-send for approval" : "Save as draft"}
        loading={save.isPending}
        onConfirm={() => confirmPending !== null && save.mutate(confirmPending)} />
    </Card>
  );
}

function PostRow({ post, onEdit }: { post: Post; onEdit: () => void }) {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState<"approve" | "delete" | null>(null);
  const done = () => { qc.invalidateQueries({ queryKey: keys.posts }); setConfirm(null); };
  const run = useMutation({
    mutationFn: (op: "approve" | "submit" | "unschedule" | "delete"): Promise<Post | { ok: boolean }> =>
      op === "approve" ? api.approvePost(post.id) : op === "submit" ? api.submitPost(post.id)
        : op === "unschedule" ? api.unschedulePost(post.id) : api.deletePost(post.id),
    onSuccess: (r) => {
      done();
      if ("status" in r && r.status === "failed") toast.error(`Could not publish: ${r.error}`);
      else if ("status" in r) toast.success(r.status === "published" ? "Published" : r.status === "scheduled" ? "Scheduled" : "Updated");
    },
    onError: (e: Error) => { setConfirm(null); toast.error(e.message); },
  });
  const publishesNow = !post.scheduled_at || post.scheduled_at * 1000 < Date.now() + 30_000;

  return (
    <li className="flex flex-col gap-3 px-5 py-4 md:flex-row md:items-start">
      <div className="min-w-0 flex-1">
        <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs text-ink-3">
          <span className={cn("rounded-full px-2 py-0.5 font-medium capitalize", STATUS_STYLE[post.status])}>{post.status}</span>
          <span>P{post.id}</span>
          {post.scheduled_at && post.status !== "published" && (
            <span className="inline-flex items-center gap-1"><CalendarClock className="size-3.5" />{fullTime(post.scheduled_at)}</span>
          )}
          {post.published_at && <span>Published {timeAgo(post.published_at)}</span>}
          {post.fb_post_id && (
            <a className="inline-flex items-center gap-1 text-accent hover:underline" target="_blank" rel="noopener noreferrer"
              href={`https://www.facebook.com/${encodeURIComponent(post.fb_post_id)}`}>View<ExternalLink className="size-3" /></a>
          )}
        </div>
        <p className="line-clamp-4 whitespace-pre-wrap text-sm">{post.text}</p>
        {post.link && <p className="mt-1 truncate text-xs text-accent">{post.link}</p>}
        {post.error && <p className="mt-1 text-xs text-critical">{post.error}</p>}
      </div>
      <div className="flex shrink-0 flex-wrap gap-2">
        {(post.status === "pending" || post.status === "draft" || post.status === "failed") && (
          <Button size="sm" variant="primary" icon={<Check />} disabled={run.isPending}
            loading={run.isPending && run.variables === "approve"} onClick={() => setConfirm("approve")}>
            {publishesNow ? "Approve and publish" : "Approve"}
          </Button>
        )}
        {(post.status === "draft" || post.status === "failed") && (
          <Button size="sm" icon={<Send />} loading={run.isPending && run.variables === "submit"}
            disabled={run.isPending} onClick={() => run.mutate("submit")}>To Telegram</Button>
        )}
        {(post.status === "scheduled" || post.status === "pending") && (
          <Button size="sm" icon={<Undo2 />} loading={run.isPending && run.variables === "unschedule"}
            disabled={run.isPending} onClick={() => run.mutate("unschedule")}>Back to drafts</Button>
        )}
        {post.status !== "published" && post.status !== "publishing" && (
          <Button size="sm" disabled={run.isPending} onClick={onEdit}>Edit</Button>
        )}
        {post.status !== "publishing" && (
          <Button size="sm" variant="ghost" aria-label="Remove from studio" icon={<Trash2 />}
            disabled={run.isPending} onClick={() => setConfirm("delete")} />
        )}
      </div>
      <ConfirmDialog open={confirm !== null} onOpenChange={(o) => !o && setConfirm(null)}
        danger={confirm === "delete"}
        title={confirm === "delete" ? "Remove this post from the studio?" : publishesNow ? "Publish this post now?" : "Approve this post?"}
        description={confirm === "delete"
          ? (post.status === "published" ? "It stays on your Facebook Page; only the studio copy is removed." : "The draft is deleted. This cannot be undone.")
          : publishesNow ? "It goes live on your Facebook Page straight away, visible to the public."
            : `It will be published on ${fullTime(post.scheduled_at!)} while the server is running.`}
        action={confirm === "delete" ? "Remove" : publishesNow ? "Publish now" : "Approve"}
        loading={run.isPending} onConfirm={() => { if (confirm && !run.isPending) run.mutate(confirm); }} />
    </li>
  );
}
