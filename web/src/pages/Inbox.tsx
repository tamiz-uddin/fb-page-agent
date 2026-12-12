import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { ArrowLeft, Check, CheckCheck, CheckCircle2, Clock, EyeOff, MessageSquareText, Pause, PenLine, Search, Send, X } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Bubble, MESSAGING_WINDOW_S } from "@/components/app/EventSheet";
import { PlatformTag, senderName, StatusBadge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Avatar, Empty, Kbd, QueryError, Skeleton } from "@/components/ui/misc";
import { Segmented } from "@/components/ui/segmented";
import { api, ApiError, avatarUrl, type AgentEvent, type Platform, type Thread } from "@/lib/api";
import { fullTime, timeAgo, useNow } from "@/lib/format";
import { useLive } from "@/lib/live";
import { keys } from "@/lib/queries";
import { cn, modKey } from "@/lib/utils";
import type { InboxSearch } from "@/router";

const PENDING = new Set(["escalated", "draft", "error", "follow_up", "waiting"]);
const isPending = (e: AgentEvent) => PENDING.has(e.status);
const threadKey = (t: Pick<Thread, "platform" | "sender_id">) => `${t.platform}:${t.sender_id}`;
const threadName = (t: Thread) => t.name || senderName(t.last);

export function InboxPage() {
  const search = useSearch({ strict: false }) as InboxSearch;
  const navigate = useNavigate();
  const show = search.show ?? "needs";
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    const t = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  const threads = useQuery({
    queryKey: keys.threads(query, show === "needs"),
    queryFn: () => api.threads({ q: query, needs: show === "needs" }),
  });
  const list = threads.data ?? [];
  const selected = search.thread ?? (list[0] ? threadKey(list[0]) : undefined);
  const go = (next: InboxSearch) => navigate({ to: "/inbox", search: (prev) => ({ ...prev, ...next }) });

  return (
    <div className="page-wrap flex h-[calc(100dvh-3rem)] flex-col py-3 pb-[calc(4.5rem+env(safe-area-inset-bottom))] lg:py-4">
      <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[minmax(0,21rem)_minmax(0,1fr)] lg:gap-4">
        {/* Thread list: hidden on small screens while a thread is open */}
        <Card className={cn("flex min-h-0 flex-col overflow-hidden", search.thread && "hidden lg:flex")}>
          <div className="space-y-2.5 border-b border-line p-3">
            <div className="flex items-center justify-between gap-2">
              <h1 className="text-base font-semibold tracking-tight">Inbox</h1>
              <Segmented label="Which conversations" value={show}
                onChange={(v) => go({ show: v === "all" ? "all" : undefined, thread: undefined })}
                options={[{ value: "needs", label: "Needs you" }, { value: "all", label: "All" }]} />
            </div>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-3" />
              <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search people and messages"
                aria-label="Search conversations" className="pl-9" />
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {threads.isError && list.length > 0 && (
              <div className="p-3 pb-0">
                <QueryError title="Couldn't refresh conversations" error={threads.error}
                  retrying={threads.isFetching} onRetry={() => threads.refetch()} />
              </div>
            )}
            {threads.isPending ? (
              <div className="space-y-3 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
            ) : threads.isError && !list.length ? (
              <div className="p-4">
                <QueryError title="Couldn't load conversations" error={threads.error}
                  retrying={threads.isFetching} onRetry={() => threads.refetch()} />
              </div>
            ) : !list.length ? (
              show === "needs" && !query ? (
                <Empty icon={<CheckCircle2 className="text-good" />} title="All caught up"
                  hint="Nobody is waiting for you."
                  action={<Button size="sm" onClick={() => go({ show: "all" })}>Show all conversations</Button>} />
              ) : <Empty icon={<MessageSquareText />} title="No conversations" hint={query ? "Nothing matches that search." : undefined} />
            ) : (
              <ul>
                {list.map((t) => (
                  <ThreadRow key={threadKey(t)} t={t} active={selected === threadKey(t)}
                    onOpen={() => go({ thread: threadKey(t) })} />
                ))}
              </ul>
            )}
          </div>
        </Card>

        <Card className={cn("flex min-h-0 flex-col overflow-hidden", !search.thread && "hidden lg:flex")}>
          {selected ? (
            <ThreadView key={selected} id={selected} onBack={() => go({ thread: undefined })} />
          ) : (
            <Empty icon={<MessageSquareText />} title="No conversation selected" hint="Pick someone on the left." />
          )}
        </Card>
      </div>
    </div>
  );
}

function ThreadRow({ t, active, onOpen }: { t: Thread; active: boolean; onOpen: () => void }) {
  const now = useNow(30_000);
  const name = threadName(t);
  const last = t.last;
  const preview = last.reply && ["sent", "draft"].includes(last.status)
    ? `${last.status === "sent" ? "You" : "Draft"}: ${last.reply}` : last.text;
  return (
    <li>
      <button onClick={onOpen} aria-current={active ? "true" : undefined}
        className={cn("flex w-full items-start gap-3 border-b border-line px-3.5 py-2.5 text-left transition-colors hover:bg-hover",
          active && "bg-active")}>
        <Avatar name={name} src={t.contact_id ? avatarUrl(t.contact_id) : null} />
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className={cn("truncate text-sm", t.pending ? "font-semibold" : "font-medium")}>{name}</span>
            <span className="ml-auto shrink-0 text-[11px] text-ink-3">{timeAgo(last.created_at, now)}</span>
          </span>
          <span className="mt-0.5 flex items-center gap-2">
            <span className={cn("line-clamp-1 flex-1 text-xs", t.pending ? "text-ink-2" : "text-ink-3")}>
              {last.channel === "comment" && <MessageSquareText className="mr-1 inline size-3 -translate-y-px" />}
              {preview}
            </span>
            {t.pending > 0 && (
              <span className="tabular shrink-0 rounded-full bg-warning/15 px-1.5 text-[11px] font-semibold text-warning"
                aria-label={`${t.pending} waiting for you`}>{t.pending}</span>
            )}
          </span>
        </span>
      </button>
    </li>
  );
}

function dayLabel(ts: number) {
  const d = new Date(ts * 1000);
  const today = new Date();
  const yesterday = new Date(Date.now() - 86_400_000);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === yesterday.toDateString()) return "Yesterday";
  return d.toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}

function ThreadView({ id, onBack }: { id: string; onBack: () => void }) {
  const [platform, senderId] = [id.slice(0, id.indexOf(":")) as Platform, id.slice(id.indexOf(":") + 1)];
  const now = useNow();
  const qc = useQueryClient();
  const { upsert } = useLive();
  const thread = useQuery({ queryKey: keys.thread(platform, senderId), queryFn: () => api.thread(platform, senderId) });
  const events = useMemo(() => thread.data?.events ?? [], [thread.data]);
  const [targetId, setTargetId] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  // Reply target: what the owner picked, else the newest message waiting for them, else the newest message.
  const target = events.find((e) => e.id === targetId)
    ?? [...events].reverse().find(isPending) ?? events[events.length - 1];
  const lastId = events[events.length - 1]?.id;

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [lastId]);

  if (thread.isError && !thread.data) {
    return (
      <div className="p-4">
        <QueryError title="Couldn't load this conversation" retrying={thread.isFetching}
          onRetry={() => thread.refetch()}
          error={thread.error instanceof ApiError && thread.error.status === 404
            ? new Error("This conversation no longer exists. It may have been deleted by the retention policy.")
            : thread.error} />
      </div>
    );
  }
  if (!thread.data || !target) {
    return <div className="space-y-4 p-6"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-20 w-3/5" /><Skeleton className="ml-auto h-14 w-1/2" /></div>;
  }

  const contact = thread.data.contact;
  const name = contact?.name || senderName(events[events.length - 1]);
  const pendingCount = events.filter(isPending).length;

  async function act(key: string, fn: () => Promise<AgentEvent>, success: string, after?: () => void) {
    if (busy) return;
    setBusy(key);
    try {
      upsert(await fn());
      await qc.invalidateQueries({ queryKey: keys.thread(platform, senderId) });
      qc.invalidateQueries({ queryKey: ["threads"] });
      toast.success(success);
      after?.();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Something went wrong");
    } finally {
      setBusy(null);
    }
  }

  const send = () => {
    const body = text.trim();
    if (!body || busy) return;
    act(`reply-${target.id}`, () => api.reply(target.id, body),
      target.status === "follow_up" ? "Follow-up sent" : "Reply sent",
      () => { setText(""); setTargetId(null); });
  };
  const edit = (e: AgentEvent) => {
    setTargetId(e.id);
    setText(e.reply ?? "");
    window.setTimeout(() => box.current?.focus(), 0);
  };
  const replyTo = (e: AgentEvent) => {
    setTargetId(e.id);
    // A follow-up starts empty: e.reply is the holding reply that already went out.
    if (e.status === "follow_up") setText("");
    window.setTimeout(() => box.current?.focus(), 0);
  };
  const outsideWindow = target.channel === "dm" && now / 1000 - target.created_at > MESSAGING_WINDOW_S;
  const targetIsLatest = target.id === lastId;

  return (
    <>
      <header className="flex items-center gap-3 border-b border-line px-4 py-3">
        <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Back to conversations" onClick={onBack} icon={<ArrowLeft />} />
        <Avatar name={name} src={contact ? avatarUrl(contact.id) : null} className="size-10 text-sm" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold">{name}</p>
          <p className="flex flex-wrap items-center gap-2 text-xs text-ink-3">
            <PlatformTag platform={platform} />
            <span>{events.length} message{events.length === 1 ? "" : "s"}</span>
            {pendingCount > 0 && <span className="text-warning">· {pendingCount} waiting for you</span>}
          </p>
        </div>
        {contact && <Link to="/people" className="text-xs font-medium text-accent hover:underline">Profile</Link>}
      </header>
      {contact?.summary && (
        <p className="border-b border-line bg-panel-2/40 px-4 py-2 text-xs text-ink-2">
          <span className="text-ink-3">Assistant's note: </span>{contact.summary}
        </p>
      )}
      {thread.isError && (
        <div className="border-b border-line px-4 py-2">
          <QueryError title="Couldn't refresh this conversation" error={thread.error}
            retrying={thread.isFetching} onRetry={() => thread.refetch()} />
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto px-3.5 py-3 sm:px-4" aria-label="Conversation">
        {events.map((e, i) => {
          const newDay = i === 0 || dayLabel(events[i - 1].created_at) !== dayLabel(e.created_at);
          return (
            <Fragment key={e.id}>
              {newDay && (
                <div className="my-4 flex items-center gap-3 text-[11px] text-ink-3">
                  <span className="h-px flex-1 bg-line" />{dayLabel(e.created_at)}<span className="h-px flex-1 bg-line" />
                </div>
              )}
              <Message e={e} now={now} targeted={e.id === target.id && !targetIsLatest} busy={busy}
                onApprove={() => act(`approve-${e.id}`, () => api.approve(e.id), e.action === "hide" ? "Comment hidden" : "Reply sent")}
                onResolve={() => act(`resolve-${e.id}`, () => api.resolve(e.id), "Marked resolved")}
                onHold={() => act(`hold-${e.id}`, () => api.hold(e.id), "Held as a draft")}
                onHide={() => act(`hide-${e.id}`, () => api.hide(e.id), "Comment hidden")}
                onEdit={() => edit(e)} onReply={() => replyTo(e)} />
            </Fragment>
          );
        })}
        <div ref={bottom} />
      </div>

      <footer className="border-t border-line p-3">
        {(!targetIsLatest || target.channel === "comment") && (
          <div className="mb-2 flex items-center gap-2 rounded-lg bg-panel-2/60 px-3 py-1.5 text-xs text-ink-2">
            <span className="truncate">
              {target.channel === "comment" ? "Public reply to comment: " : "Replying to: "}
              <span className="text-ink-3">{target.text}</span>
            </span>
            {targetId != null && (
              <button className="-my-1 ml-auto grid size-8 shrink-0 place-items-center rounded-md text-ink-3 hover:bg-hover hover:text-ink" aria-label="Reply to the latest message instead"
                onClick={() => setTargetId(null)}><X className="size-3.5" /></button>
            )}
          </div>
        )}
        <div className="flex items-end gap-2">
          <Textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000}
            onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); send(); } }}
            aria-label={target.channel === "comment" ? "Public reply" : "Reply"}
            placeholder={target.status === "follow_up"
              ? `Write the follow-up you promised ${name}…`
              : target.channel === "comment" ? "Write a public reply. Everyone can see it." : `Message ${name}…`}
            className="min-h-[2.75rem] flex-1 resize-none" />
          <Button variant="primary" icon={<Send />} disabled={!text.trim() || busy !== null} loading={busy === `reply-${target.id}`}
            onClick={send} aria-label={target.status === "follow_up" ? "Send follow-up" : "Send reply"}>
            {target.status === "follow_up" ? "Send follow-up" : "Send"}
          </Button>
        </div>
        <p className="mt-1.5 flex justify-between text-[11px] text-ink-3">
          {outsideWindow
            ? <span className="inline-flex items-center gap-1 text-warning"><Clock className="size-3" />Over 24 h since their message: the platform may refuse a reply</span>
            : <span className="inline-flex items-center gap-1"><Kbd>{modKey}</Kbd><Kbd>Enter</Kbd> to send</span>}
          <span className="tabular">{text.length}/2000</span>
        </p>
      </footer>
    </>
  );
}

function Countdown({ at }: { at: number }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  const left = Math.max(0, Math.round(at - now));
  const text = left >= 3600 ? new Date(at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : left >= 60 ? `${Math.floor(left / 60)}m ${left % 60}s` : `${left}s`;
  return <>{left >= 3600 ? `Sends at ${text}` : left > 0 ? `Sends in ${text}` : "Sending…"}</>;
}

function Message({ e, now, targeted, busy, onApprove, onResolve, onHold, onHide, onEdit, onReply }: {
  e: AgentEvent; now: number; targeted: boolean; busy: string | null;
  onApprove: () => void; onResolve: () => void; onHold: () => void; onHide: () => void; onEdit: () => void; onReply: () => void;
}) {
  const pending = isPending(e);
  const waiting = e.status === "waiting";
  const proposed = e.action === "reply" && e.reply && !["sent", "resolved", "follow_up", "waiting", "sending", "merged"].includes(e.status);
  // follow_up: the holding reply was already sent, so approving would 409 ("Already done");
  // the owner sends a new follow-up via the composer instead. Instagram cannot hide comments.
  const canApprove = pending && e.status !== "follow_up"
    && (e.action === "reply" || (e.action === "hide" && e.platform !== "instagram"))
    && !!(e.action === "hide" || e.reply);
  const canHide = e.channel === "comment" && e.platform !== "instagram" && e.action !== "hide";
  const time = new Date(e.created_at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

  return (
    <div className={cn("mb-4 space-y-1.5 rounded-xl", targeted && "ring-2 ring-accent/40 ring-offset-4 ring-offset-panel")}>
      {e.text != null && (
        <div title={fullTime(e.created_at)}>
          <Bubble side="left" meta={`${e.channel === "comment" ? "Comment · " : ""}${time}${e.status === "hidden" ? " · hidden" : ""}${e.emotion && e.emotion !== "neutral" ? ` · ${e.emotion}` : ""}`}>
            {e.text}
          </Bubble>
        </div>
      )}
      {(e.status === "sent" || e.status === "follow_up" || (e.status === "resolved" && e.handled_by === "agent")) && e.reply && (
        <Bubble side="right" meta={`${e.handled_by === "agent" ? "Sent by the agent" : `Sent by ${e.handled_by ?? "you"}`}${e.text == null ? ` · ${time}` : ""}`}>{e.reply}</Bubble>
      )}
      {proposed && (
        <Bubble side="right" tone="draft" meta={e.status === "dry_run" ? "Dry run: not sent" : "Suggested reply, not sent"}>{e.reply}</Bubble>
      )}
      {(waiting || e.status === "sending") && e.reply && (
        <Bubble side="right" tone="draft" meta={waiting && e.send_at ? <Countdown at={e.send_at} /> : "Sending…"}>{e.reply}</Bubble>
      )}
      {e.status === "merged" && (
        <p className="text-right text-[11px] text-ink-3">Answered together with the next message</p>
      )}
      {pending && (
        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <StatusBadge status={e.status} />
          {e.reason && <span className="max-w-[28rem] truncate text-[11px] text-ink-3" title={e.reason}>{e.reason}</span>}
          {e.error && <span className="max-w-[28rem] truncate text-[11px] text-critical" title={e.error}>{e.error}</span>}
          {canApprove && (
            <Button size="sm" variant="primary" icon={e.action === "hide" ? <EyeOff /> : <Check />}
              loading={busy === `approve-${e.id}`} disabled={busy !== null} onClick={onApprove}>{e.action === "hide" ? "Hide" : waiting ? "Send now" : "Send"}</Button>
          )}
          {waiting && (
            <Button size="sm" variant="ghost" icon={<Pause />} loading={busy === `hold-${e.id}`} disabled={busy !== null} onClick={onHold}>Hold</Button>
          )}
          {e.action === "reply" && e.reply && e.status !== "follow_up"
            ? <Button size="sm" icon={<PenLine />} disabled={busy !== null} onClick={onEdit}>Edit</Button>
            : (
              <Button size="sm" variant={e.status === "follow_up" ? "primary" : "secondary"} icon={<PenLine />}
                disabled={busy !== null} onClick={onReply}>
                {e.status === "follow_up" ? "Send follow-up" : "Reply"}
              </Button>
            )}
          {canHide && (
            <Button size="sm" variant="ghost" icon={<EyeOff />} loading={busy === `hide-${e.id}`} disabled={busy !== null} onClick={onHide}>Hide</Button>
          )}
          {!waiting && (
            <Button size="sm" variant="ghost" icon={<CheckCheck />} loading={busy === `resolve-${e.id}`} disabled={busy !== null} onClick={onResolve}>
              {e.status === "escalated" || e.status === "follow_up" ? "Resolve" : "Skip"}
            </Button>
          )}
        </div>
      )}
      {!pending && e.channel === "comment" && e.status !== "hidden" && (
        <div className="flex justify-start pl-1">
          <button className="text-[11px] text-ink-3 hover:text-accent" onClick={onReply}>Reply to this comment</button>
        </div>
      )}
      {e.status === "thinking" && <p className="text-right text-[11px] text-ink-3">The agent is thinking… {timeAgo(e.created_at, now)}</p>}
    </div>
  );
}
