import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import {
  ChartColumn, Clock, ExternalLink, Eye, EyeOff, Heart, IdCard, MessageSquare, Newspaper, PenLine, RefreshCw,
  Reply, Save, Share2, Trash2,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/app/ConfirmDialog";
import { PageHeader } from "@/components/app/EventList";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Alert, Avatar, Empty, QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, pageImage, type PageComment, type PagePost, type PageProfile } from "@/lib/api";
import { timeAgo, useNow } from "@/lib/format";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Tab = "posts" | "profile" | "insights";
const TABS: Tab[] = ["posts", "profile", "insights"];
const iso = (t?: string | null) => (t ? Date.parse(t) / 1000 : 0);

export function PagePage() {
  const [tab, setTab] = useState<Tab>(() => (TABS.find((t) => t === window.location.hash.slice(1)) ?? "posts"));
  const profile = useQuery({ queryKey: keys.pageProfile, queryFn: api.pageProfile });
  const choose = (t: Tab) => { setTab(t); window.history.replaceState(null, "", `#${t}`); };

  return (
    <div>
      <PageHeader title={profile.data?.name ?? "Your Page"}
        subtitle="Everything on your Facebook Page: posts, comments, profile and insights."
        right={
          <Segmented<Tab> label="Page section" value={tab} onChange={choose}
            options={[
              { value: "posts", label: <><Newspaper className="size-4" />Posts</> },
              { value: "profile", label: <><IdCard className="size-4" />Profile</> },
              { value: "insights", label: <><ChartColumn className="size-4" />Insights</> },
            ]} />
        } />
      <div className="page-body">
        {profile.error && (
          <QueryError className="mb-4" title="Couldn't load your Page" error={profile.error}
            retrying={profile.isFetching} onRetry={() => profile.refetch()} />
        )}
        {tab === "posts" && <PostsTab />}
        {tab === "profile" && <ProfileTab />}
        {tab === "insights" && <InsightsTab />}
      </div>
    </div>
  );
}

function PostsTab() {
  const now = useNow();
  const [selected, setSelected] = useState<string | null>(null);
  const list = useInfiniteQuery({
    queryKey: keys.pagePosts,
    queryFn: ({ pageParam }) => api.pagePosts(pageParam || undefined),
    initialPageParam: "",
    getNextPageParam: (last) => last.next ?? undefined,
  });
  const scheduled = useQuery({ queryKey: keys.pageScheduled, queryFn: api.pageScheduled });
  const posts = list.data?.pages.flatMap((p) => p.posts) ?? [];
  const post = posts.find((p) => p.id === selected) ?? null;

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="space-y-3">
        {(scheduled.data?.length ?? 0) > 0 && (
          <Card className="p-4">
            <p className="mb-2 flex items-center gap-2 text-sm font-medium"><Clock className="size-4 text-ink-3" />Scheduled on Facebook</p>
            {scheduled.data!.map((p) => (
              <p key={p.id} className="truncate text-xs text-ink-3">
                {p.scheduled_for ? new Date(p.scheduled_for * 1000).toLocaleString() : ""} · {p.message || "(no text)"}
              </p>
            ))}
          </Card>
        )}
        {scheduled.isError && (
          <QueryError title="Couldn't load scheduled posts" error={scheduled.error}
            retrying={scheduled.isFetching} onRetry={() => scheduled.refetch()} />
        )}
        {list.isLoading && <Card className="space-y-3 p-4"><Skeleton className="h-16" /><Skeleton className="h-16" /></Card>}
        {list.error && (
          <QueryError title="Couldn't load posts" error={list.error}
            retrying={list.isFetching} onRetry={() => list.refetch()} />
        )}
        {!list.isLoading && posts.length === 0 && !list.error && (
          <Empty icon={<Newspaper />} title="No posts yet" hint="Write one in Studio; it shows up here once published." />
        )}
        {posts.map((p) => (
          <button key={p.id} onClick={() => setSelected(p.id)}
            className={cn("flex w-full gap-3 rounded-xl border bg-panel p-3 text-left shadow-card transition-colors",
              selected === p.id ? "border-accent ring-1 ring-accent/40" : "border-line hover:border-line-strong")}>
            {p.picture
              ? <img src={pageImage(p.picture)!} alt="" className="size-16 shrink-0 rounded-lg object-cover" loading="lazy" />
              : <div className="grid size-16 shrink-0 place-items-center rounded-lg bg-panel-2 text-ink-3"><Newspaper className="size-5" /></div>}
            <div className="min-w-0 flex-1">
              <p className="line-clamp-2 text-sm">{p.message || <span className="text-ink-3">({p.type?.replaceAll("_", " ") ?? "post"} without text)</span>}</p>
              <p className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px] text-ink-3">
                <span>{timeAgo(iso(p.created_time), now)}</span>
                <span className="inline-flex items-center gap-1"><Heart className="size-3" />{p.reactions}</span>
                <span className="inline-flex items-center gap-1"><MessageSquare className="size-3" />{p.comments}</span>
                <span className="inline-flex items-center gap-1"><Share2 className="size-3" />{p.shares}</span>
              </p>
            </div>
          </button>
        ))}
        {list.hasNextPage && (
          <Button className="w-full" loading={list.isFetchingNextPage} disabled={list.isFetchingNextPage}
            onClick={() => { if (!list.isFetchingNextPage) void list.fetchNextPage(); }}>Load older posts</Button>
        )}
      </div>
      <div className="lg:sticky lg:top-4 lg:self-start">
        {post ? <PostPanel key={post.id} post={post} onDeleted={() => setSelected(null)} />
          : <Card className="p-8 text-center text-sm text-ink-3">Choose a post to see its comments, edit or delete it.</Card>}
      </div>
    </div>
  );
}

function PostPanel({ post, onDeleted }: { post: PagePost; onDeleted: () => void }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(post.message);
  const [confirm, setConfirm] = useState(false);
  const stats = useQuery({ queryKey: ["page", "post-insights", post.id], queryFn: () => api.postInsights(post.id) });
  const refresh = () => qc.invalidateQueries({ queryKey: keys.pagePosts });

  const save = useMutation({
    mutationFn: () => api.editPagePost(post.id, text),
    onSuccess: () => { setEditing(false); refresh(); toast.success("Post updated"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const del = useMutation({
    mutationFn: () => api.deletePagePost(post.id),
    onSuccess: () => { setConfirm(false); onDeleted(); refresh(); toast.success("Post deleted from Facebook"); },
    onError: (e: Error) => toast.error(e.message),
  });

  const metric = (k: string) => {
    const v = stats.data?.metrics[k];
    return typeof v === "number" ? v : typeof v === "object" && v ? Object.values(v as Record<string, number>).reduce((a, b) => a + b, 0) : null;
  };

  return (
    <Card>
      <CardHeader title="Post" subtitle={new Date(iso(post.created_time) * 1000).toLocaleString()}
        right={post.permalink_url && (
          <a href={post.permalink_url} target="_blank" rel="noreferrer noopener"
            className="inline-flex items-center gap-1 text-xs text-accent hover:underline">Open on Facebook<ExternalLink className="size-3" /></a>
        )} />
      <div className="space-y-4 p-4">
        {post.picture && <img src={pageImage(post.picture)!} alt="" className="max-h-64 w-full rounded-lg object-cover" />}
        {editing ? (
          <div className="space-y-2">
            <Textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} aria-label="Post text" />
            <p className="text-[11px] text-ink-3">Facebook only allows editing posts that were made with this tool.</p>
            <div className="flex justify-end gap-2">
              <Button onClick={() => { setEditing(false); setText(post.message); }}>Cancel</Button>
              <Button variant="primary" icon={<Save />} loading={save.isPending} disabled={!text.trim() || text === post.message}
                onClick={() => save.mutate()}>Save</Button>
            </div>
          </div>
        ) : (
          <p className="whitespace-pre-wrap text-sm">{post.message || <span className="text-ink-3">No text</span>}</p>
        )}

        {stats.isError && (
          <QueryError title="Couldn't load post insights" error={stats.error}
            retrying={stats.isFetching} onRetry={() => stats.refetch()} />
        )}
        <div className="grid grid-cols-2 gap-2 text-center min-[420px]:grid-cols-4">
          <Stat label="Views" value={metric("post_media_view")} />
          <Stat label="Reach" value={metric("post_total_media_view_unique")} />
          <Stat label="Clicks" value={metric("post_clicks")} />
          <Stat label="Reactions" value={metric("post_reactions_by_type_total") ?? post.reactions} />
        </div>

        {!editing && (
          <div className="flex justify-end gap-2">
            <Button size="sm" icon={<PenLine />} disabled={save.isPending || del.isPending} onClick={() => setEditing(true)}>Edit</Button>
            <Button size="sm" variant="danger" icon={<Trash2 />} disabled={save.isPending || del.isPending} onClick={() => setConfirm(true)}>Delete</Button>
          </div>
        )}
        <Comments postId={post.id} />
      </div>
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} title="Delete this post from Facebook?"
        description="It is removed from your Page with its comments and reactions. This cannot be undone."
        action="Delete post" loading={del.isPending} onConfirm={() => del.mutate()} />
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="rounded-lg bg-panel-2/60 px-2 py-2">
      <p className="tabular text-base font-semibold">{value ?? "–"}</p>
      <p className="text-[11px] text-ink-3">{label}</p>
    </div>
  );
}

function Comments({ postId }: { postId: string }) {
  const qc = useQueryClient();
  const now = useNow();
  const key: QueryKey = keys.pageComments(postId);
  const q = useQuery({ queryKey: key, queryFn: () => api.pageComments(postId) });
  const [replyTo, setReplyTo] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [toDelete, setToDelete] = useState<PageComment | null>(null);
  const done = (msg: string) => { qc.invalidateQueries({ queryKey: key }); toast.success(msg); };
  const onError = (e: Error) => toast.error(e.message);

  const reply = useMutation({
    mutationFn: () => api.replyComment(replyTo!, text),
    onSuccess: () => { setReplyTo(null); setText(""); done("Reply posted"); }, onError,
  });
  const hide = useMutation({
    mutationFn: (c: PageComment) => api.hideComment(c.id, !c.hidden),
    onSuccess: (_, c) => done(c.hidden ? "Comment visible again" : "Comment hidden"), onError,
  });
  const del = useMutation({
    mutationFn: (c: PageComment) => api.deleteComment(c.id),
    onSuccess: () => { setToDelete(null); done("Comment deleted"); }, onError,
  });

  const items = q.data?.comments ?? [];
  return (
    <div className="border-t border-line pt-4">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-sm font-medium">Comments</p>
        <Button size="sm" variant="ghost" icon={<RefreshCw />} loading={q.isFetching} onClick={() => q.refetch()}>Refresh</Button>
      </div>
      {q.isLoading && <Skeleton className="h-12" />}
      {q.error && (
        <QueryError title="Couldn't load comments" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      )}
      {!q.isLoading && items.length === 0 && !q.error && <p className="text-xs text-ink-3">No comments.</p>}
      <ul className="space-y-2">
        {items.map((c) => (
          <li key={c.id} className={cn("rounded-lg border border-line p-3", c.parent_id && "ml-6", c.hidden && "opacity-60")}>
            <div className="flex items-start gap-2">
              <Avatar name={c.is_page ? "Page" : c.from.name ?? "Someone"} className="size-6 text-[10px]" />
              <div className="min-w-0 flex-1">
                <p className="text-xs"><span className="font-medium">{c.is_page ? "Your Page" : c.from.name ?? "Someone"}</span>
                  <span className="text-ink-3"> · {timeAgo(iso(c.created_time), now)}{c.hidden ? " · hidden" : ""}{c.likes ? ` · ${c.likes} likes` : ""}</span></p>
                <p className="mt-0.5 whitespace-pre-wrap text-sm">{c.message}</p>
                <div className="mt-1.5 flex flex-wrap gap-3 text-[11px] text-ink-3">
                  {c.can_reply && (
                    <button className="inline-flex min-h-8 items-center gap-1 px-1 hover:text-accent disabled:pointer-events-none disabled:opacity-50"
                      disabled={reply.isPending} onClick={() => { setReplyTo(c.id); setText(""); }}>
                      <Reply className="size-3" />Reply
                    </button>
                  )}
                  {c.can_hide && !c.is_page && (
                    <button className="inline-flex min-h-8 items-center gap-1 px-1 hover:text-ink disabled:pointer-events-none disabled:opacity-50"
                      disabled={hide.isPending} onClick={() => hide.mutate(c)}>
                      {c.hidden ? <><Eye className="size-3" />Unhide</> : <><EyeOff className="size-3" />Hide</>}
                    </button>
                  )}
                  {c.can_remove && (
                    <button className="inline-flex min-h-8 items-center gap-1 px-1 hover:text-critical disabled:pointer-events-none disabled:opacity-50"
                      disabled={del.isPending} onClick={() => setToDelete(c)}>
                      <Trash2 className="size-3" />Delete
                    </button>
                  )}
                </div>
                {replyTo === c.id && (
                  <div className="mt-2 flex gap-2">
                    <Input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Reply as your Page…" aria-label="Reply"
                      onKeyDown={(e) => { if (e.key === "Enter" && text.trim() && !reply.isPending) reply.mutate(); }} />
                    <Button variant="primary" size="sm" loading={reply.isPending} disabled={!text.trim() || reply.isPending} onClick={() => reply.mutate()}>Post</Button>
                  </div>
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>
      <ConfirmDialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)} title="Delete this comment?"
        description="It is removed from Facebook for everyone. Hiding keeps it visible only to the writer and their friends. Deleting cannot be undone."
        action="Delete comment" loading={del.isPending} onConfirm={() => toDelete && del.mutate(toDelete)} />
    </div>
  );
}

const DAYS: [string, string][] = [["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"],
  ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"]];

function ProfileTab() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.pageProfile, queryFn: api.pageProfile });
  const [f, setF] = useState<PageProfile | null>(null);
  useEffect(() => { if (q.data) setF((prev) => prev ?? q.data); }, [q.data]);

  const save = useMutation({
    mutationFn: () => {
      const d = q.data!, x = f!;
      const body: Parameters<typeof api.savePageProfile>[0] = {};
      for (const k of ["about", "description", "phone", "website"] as const) if (x[k] !== d[k]) body[k] = x[k];
      if (JSON.stringify(x.emails) !== JSON.stringify(d.emails)) body.emails = x.emails;
      if (JSON.stringify(x.hours) !== JSON.stringify(d.hours)) body.hours = Object.fromEntries(Object.entries(x.hours).filter(([, v]) => v));
      return api.savePageProfile(body);
    },
    onSuccess: (next) => { qc.setQueryData(keys.pageProfile, next); toast.success("Page updated on Facebook"); },
    onError: (e: Error) => toast.error(e.message),
  });

  if (q.error && !q.data) {
    return <QueryError title="Couldn't load Page details" error={q.error}
      retrying={q.isFetching} onRetry={() => q.refetch()} />;
  }
  if (!f || !q.data) return <Card className="p-4"><Skeleton className="h-48" /></Card>;
  const dirty = JSON.stringify(f) !== JSON.stringify(q.data);
  const set = (patch: Partial<PageProfile>) => setF({ ...f, ...patch });
  const hour = (k: string, v: string) => set({ hours: { ...f.hours, [k]: v } });

  return (
    <div className="grid max-w-5xl gap-4 lg:grid-cols-[17rem_minmax(0,1fr)]">
      <Card className="overflow-hidden lg:self-start">
        {f.cover ? <img src={pageImage(f.cover)!} alt="" className="h-24 w-full object-cover" /> : <div className="h-24 bg-panel-2" />}
        <div className="-mt-8 px-4 pb-4">
          {f.picture ? <img src={pageImage(f.picture)!} alt="" className="size-16 rounded-full border-4 border-panel object-cover" />
            : <Avatar name={f.name} className="size-16 border-4 border-panel" />}
          <p className="mt-2 font-semibold">{f.name}</p>
          <p className="text-xs text-ink-3">{f.category}{f.username ? ` · @${f.username}` : ""}</p>
          <p className="mt-2 text-xs text-ink-2">{f.followers ?? 0} followers · {f.likes ?? 0} likes</p>
          {f.link && <a href={f.link} target="_blank" rel="noreferrer noopener" className="mt-2 inline-flex items-center gap-1 text-xs text-accent hover:underline">Open Page<ExternalLink className="size-3" /></a>}
        </div>
      </Card>
      <Card>
        <CardHeader title="Page details" subtitle="Saved straight to Facebook. Name and category are changed on Facebook itself." />
        <div className="space-y-4 p-4">
          <Field label={`Short description · ${f.about.length}/100`}>
            <Input maxLength={100} value={f.about} onChange={(e) => set({ about: e.target.value })} />
          </Field>
          <Field label="More information">
            <Textarea rows={3} value={f.description} onChange={(e) => set({ description: e.target.value })} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Phone"><Input value={f.phone} onChange={(e) => set({ phone: e.target.value })} /></Field>
            <Field label="Website"><Input value={f.website} placeholder="https://" onChange={(e) => set({ website: e.target.value })} /></Field>
          </div>
          <Field label="Email">
            <Input type="email" value={f.emails[0] ?? ""} onChange={(e) => set({ emails: e.target.value ? [e.target.value] : [] })} />
          </Field>
          <div>
            <Label>Opening hours</Label>
            <div className="mt-1.5 divide-y divide-line rounded-lg border border-line">
              {DAYS.map(([d, name]) => (
                <div key={d} className="flex items-center gap-2 px-3 py-1.5 text-sm">
                  <span className="w-24 text-ink-2">{name}</span>
                  <Input type="time" aria-label={`${name} opens`} value={f.hours[`${d}_1_open`] ?? ""} className="h-10 w-32 sm:h-8 sm:w-28"
                    onChange={(e) => hour(`${d}_1_open`, e.target.value)} />
                  <span className="text-ink-3">–</span>
                  <Input type="time" aria-label={`${name} closes`} value={f.hours[`${d}_1_close`] ?? ""} className="h-10 w-32 sm:h-8 sm:w-28"
                    onChange={(e) => hour(`${d}_1_close`, e.target.value)} />
                  {!f.hours[`${d}_1_open`] && <span className="text-xs text-ink-3">Closed</span>}
                </div>
              ))}
            </div>
          </div>
          <div className="flex justify-end gap-2 border-t border-line pt-4">
            <Button disabled={!dirty || save.isPending} onClick={() => setF(q.data!)}>Discard</Button>
            <Button variant="primary" icon={<Save />} disabled={!dirty || save.isPending} loading={save.isPending} onClick={() => save.mutate()}>Save to Facebook</Button>
          </div>
        </div>
      </Card>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <div className="space-y-1.5"><Label>{label}</Label>{children}</div>;
}

const METRIC_LABEL: Record<string, string> = {
  views: "Views", reach: "People reached", profile_views: "Page visits", engagements: "Post engagement",
  new_follows: "New followers", unfollows: "Unfollows", reactions: "Reactions", video_views: "Video views",
};

function InsightsTab() {
  const [days, setDays] = useState(28);
  const q = useQuery({ queryKey: keys.pageInsights(days), queryFn: () => api.pageInsights(days) });
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-ink-3">{d ? `${d.followers ?? 0} followers · ${d.likes ?? 0} likes` : " "}</p>
        <Segmented<string> label="Period" value={String(days)} onChange={(v) => setDays(Number(v))}
          options={[{ value: "7", label: "7 days" }, { value: "28", label: "28 days" }, { value: "90", label: "90 days" }]} />
      </div>
      {q.isLoading && <Skeleton className="h-40" />}
      {q.error && (
        <QueryError title="Couldn't load Page insights" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      )}
      {d && !d.available && <Alert tone="info">{d.note}</Alert>}
      {d?.available && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(d.metrics).map(([k, m]) => (
            <Card key={k} className="p-4">
              <p className="text-xs text-ink-3">{METRIC_LABEL[k] ?? k}</p>
              <p className="tabular mt-1 text-xl font-semibold">{m.total.toLocaleString()}</p>
              <Bars series={m.series.map((s) => s.value)} />
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function Bars({ series }: { series: number[] }) {
  const max = Math.max(1, ...series);
  return (
    <div className="mt-3 flex h-10 items-end gap-px" aria-hidden>
      {series.map((v, i) => <span key={i} className="flex-1 rounded-sm bg-accent/60" style={{ height: `${Math.max(4, (v / max) * 100)}%` }} />)}
    </div>
  );
}
