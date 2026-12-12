import { Link, useSearch } from "@tanstack/react-router";
import { Bot, CheckCheck, Clock, EyeOff, Send, Sparkles, TriangleAlert, User } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { CloseButton, Dialog, DialogDescription, SheetContent } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/input";
import { Alert, Avatar, Kbd, QueryError, Skeleton } from "@/components/ui/misc";
import { api, ApiError, avatarUrl, type AgentEvent } from "@/lib/api";
import { formatMs, fullTime, timeAgo, useNow } from "@/lib/format";
import { useLive } from "@/lib/live";
import { useEventDetail } from "@/lib/queries";
import { cn, modKey } from "@/lib/utils";
import { useOpenEvent } from "@/router";
import { CHANNEL, ChannelIcon, CriticBadge, criticFlags, PLATFORM, senderName, StatusBadge } from "./status";

// Meta only allows standard replies within 24 hours of the person's last message.
export const MESSAGING_WINDOW_S = 24 * 3600;

/** Conversation panel, opened by ?event=<id> on any page. */
export function EventSheet() {
  const { event: eventId } = useSearch({ strict: false }) as { event?: number };
  const openEvent = useOpenEvent();
  return (
    <Dialog open={eventId != null} onOpenChange={(o) => !o && openEvent(undefined)}>
      <SheetContent title="Conversation" aria-describedby={undefined}>
        {eventId != null && <EventBody key={eventId} eventId={eventId} />}
      </SheetContent>
    </Dialog>
  );
}

function EventBody({ eventId }: { eventId: number }) {
  const now = useNow();
  const { events, upsert } = useLive();
  const detail = useEventDetail(eventId);
  // Prefer the live copy so the panel updates while open.
  const ev = events.find((e) => e.id === eventId) ?? detail.data?.event ?? null;
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    if (detail.data) {
      // A follow_up's reply is the holding reply that already went out; never prefill it
      // as if it were a draft to approve. The follow-up itself starts empty.
      setDraft(detail.data.event.status === "follow_up" ? "" : detail.data.event.reply ?? "");
    }
  }, [detail.data?.event.id]);

  if (detail.isError && !ev) {
    return (
      <div className="p-6">
        <QueryError title="Couldn't load this conversation" retrying={detail.isFetching}
          onRetry={() => detail.refetch()}
          error={detail.error instanceof ApiError && detail.error.status === 404
            ? new Error("This conversation no longer exists. It may have been deleted by the retention policy.")
            : detail.error} />
      </div>
    );
  }
  if (!ev) {
    return (
      <div className="space-y-4 p-6">
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-24 w-4/5" />
        <Skeleton className="ml-auto h-16 w-3/5" />
      </div>
    );
  }

  async function run(name: string, fn: () => Promise<AgentEvent>, success: string, after?: () => void) {
    if (busy) return;
    setBusy(name);
    try {
      upsert(await fn());
      toast.success(success);
      after?.();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Something went wrong");
    } finally {
      setBusy(null);
    }
  }

  const name = senderName(ev);
  const done = ["sent", "hidden", "resolved"].includes(ev.status);
  const isFollowUp = ev.status === "follow_up";
  // sending/merged: the backend 409s any further action on this event.
  const inFlight = ev.status === "sending" || ev.status === "merged";
  // follow_up already had its holding reply sent, so there is nothing to approve:
  // the owner writes a new follow-up, sent via POST /events/{id}/reply.
  // Instagram comments cannot be hidden, so a proposed hide there is not approvable either.
  const canApprove = !done && !isFollowUp && !inFlight && ev.status !== "thinking"
    && (ev.action === "reply" || (ev.action === "hide" && ev.platform !== "instagram"));
  const canHide = ev.channel === "comment" && ev.platform !== "instagram";
  const outsideWindow = ev.channel === "dm" && now / 1000 - ev.created_at > MESSAGING_WINDOW_S;
  const draftChanged = draft.trim() !== (ev.reply ?? "").trim();
  const history = [...(detail.data?.history ?? [])].reverse().slice(-8);

  const send = () => {
    if (canApprove && !draftChanged) run("approve", () => api.approve(ev.id), ev.action === "hide" ? "Comment hidden" : "Reply sent");
    else if (draft.trim()) {
      run("reply", () => api.reply(ev.id, draft.trim()), isFollowUp ? "Follow-up sent" : "Reply sent",
        () => setDraft(""));
    }
  };

  return (
    <>
      <header className="flex items-center gap-3 border-b border-line px-4 py-3">
        <div className="relative">
          <Avatar name={name} src={detail.data?.contact ? avatarUrl(detail.data.contact.id) : null} className="size-10 text-sm" />
          <ChannelIcon channel={ev.channel} className="absolute -bottom-0.5 -right-0.5 size-4 [&_svg]:size-2.5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold">{name}</p>
          <DialogDescription className="text-xs text-ink-3">
            {PLATFORM[ev.platform]?.label} {CHANNEL[ev.channel].label.toLowerCase()} · <span title={fullTime(ev.created_at)}>{timeAgo(ev.created_at, now)}</span> · #{ev.id}
          </DialogDescription>
        </div>
        {ev.sender_id && (
          <Link to="/inbox" search={{ thread: `${ev.platform}:${ev.sender_id}` }}
            className="hidden text-xs font-medium text-accent hover:underline sm:inline">Full thread</Link>
        )}
        <StatusBadge status={ev.status} />
        <CloseButton />
      </header>

      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-5">
        {detail.isError && (
          <QueryError title="Couldn't refresh this conversation" error={detail.error}
            retrying={detail.isFetching} onRetry={() => detail.refetch()} />
        )}
        <section aria-label="Conversation" className="space-y-3">
          {history.map((h) => <Exchange key={h.id} ev={h} now={now} faded />)}
          {history.length > 0 && (
            <div className="flex items-center gap-3 text-[11px] text-ink-3">
              <span className="h-px flex-1 bg-line" />Latest<span className="h-px flex-1 bg-line" />
            </div>
          )}
          <Exchange ev={ev} now={now} />
        </section>

        <section aria-label="Agent decision" className="rounded-xl border border-line bg-panel-2/50 p-4">
          <h3 className="mb-3 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-3">
            <Sparkles className="size-3.5 text-accent" />Agent decision
          </h3>
          {ev.status === "thinking" ? (
            <p className="text-sm text-ink-3">Deciding…</p>
          ) : (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:grid-cols-4">
              <Fact label="Action"><span className="font-medium capitalize">{ev.action ?? "—"}</span></Fact>
              <Fact label="Response time"><span className="tabular">{formatMs(ev.latency_ms)}</span></Fact>
              <Fact label="Handled by">
                <span className="inline-flex items-center gap-1">
                  {ev.handled_by === "agent" ? <Bot className="size-3.5 text-ink-3" /> : <User className="size-3.5 text-ink-3" />}
                  {ev.handled_by ?? "—"}
                </span>
              </Fact>
              <Fact label="Received"><span className="tabular">{new Date(ev.created_at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</span></Fact>
              {ev.topic && <Fact label="Topic"><span className="capitalize">{ev.topic}</span></Fact>}
              {ev.confidence && <Fact label="Confidence"><span className="capitalize">{ev.confidence}</span></Fact>}
              {ev.critic_verdict && (
                <Fact label="Self-check">
                  <span className="inline-flex flex-wrap items-center gap-1.5">
                    <span className="capitalize">{ev.critic_verdict === "escalate" ? "Held for you" : ev.critic_verdict}</span>
                    <CriticBadge event={ev} />
                    {criticFlags(ev).length > 0 && (
                      <span className="text-xs text-ink-3">{criticFlags(ev).join(", ")}</span>
                    )}
                  </span>
                </Fact>
              )}
              <div className="col-span-full">
                <dt className="text-[11px] text-ink-3">Reason</dt>
                <dd className="mt-0.5 text-ink-2">{ev.reason ?? "—"}</dd>
              </div>
            </dl>
          )}
          {ev.error && <Alert className="mt-3" icon={<TriangleAlert />}><strong>Facebook error:</strong> {ev.error}</Alert>}
          {ev.draft && (
            <p className="mt-3 text-xs text-ink-3">
              {ev.critic_verdict === "revised" && ev.handled_by === "agent"
                ? "Original draft before the critic revised it: "
                : "Agent's draft before you rewrote it: "}
              <span className="line-through">{ev.draft}</span>
            </p>
          )}
        </section>

        {detail.data?.contact && (detail.data.contact.summary || detail.data.contact.notes || detail.data.contact.tags) && (
          <section aria-label="About this person" className="rounded-xl border border-line p-4 text-sm">
            <h3 className="mb-2 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-ink-3">
              About this person
              <Link to="/people" search={{}} className="font-medium normal-case tracking-normal text-accent hover:underline">Open in People</Link>
            </h3>
            {detail.data.contact.summary && <p className="text-ink-2">{detail.data.contact.summary}</p>}
            {detail.data.contact.notes && <p className="mt-1.5 text-ink-2"><span className="text-ink-3">Your notes: </span>{detail.data.contact.notes}</p>}
            {detail.data.contact.tags && <p className="mt-1.5 text-xs text-ink-3">Tags: {detail.data.contact.tags.replaceAll(",", ", ")}</p>}
          </section>
        )}
      </div>

      {!done && inFlight && (
        <footer className="border-t border-line bg-panel p-4">
          <p className="text-sm text-ink-3">
            {ev.status === "sending"
              ? "This reply is being sent…"
              : "This message was answered together with a later one. Reply from that message instead."}
          </p>
        </footer>
      )}
      {!done && !inFlight && (
        <footer className="border-t border-line bg-panel p-4">
          <div className="rounded-xl border border-line bg-panel-2/40 focus-within:border-accent focus-within:ring-3 focus-within:ring-ring/30">
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); send(); } }}
              rows={3}
              maxLength={2000}
              aria-label={isFollowUp ? "Follow-up" : ev.channel === "comment" ? "Public reply" : "Reply"}
              placeholder={isFollowUp
                ? "Write the follow-up you promised…"
                : ev.channel === "comment" ? "Write a public reply — everyone can see it…" : "Write a reply…"}
              className="border-0 bg-transparent shadow-none focus-visible:ring-0"
            />
            <div className="flex items-center justify-between gap-2 px-3 pb-2 text-[11px] text-ink-3">
              <span className="inline-flex items-center gap-1">
                {outsideWindow ? (
                  <span className="inline-flex items-center gap-1 text-warning"><Clock className="size-3" />Over 24 h old: the platform may refuse a reply</span>
                ) : (<><Kbd>{modKey}</Kbd><Kbd>Enter</Kbd> to send</>)}
              </span>
              <span className="tabular">{draft.length}/2000</span>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
            <Button variant="ghost" size="sm" loading={busy === "resolve"} disabled={busy !== null} icon={<CheckCheck />}
              onClick={() => run("resolve", () => api.resolve(ev.id), "Marked resolved")}>
              Mark resolved
            </Button>
            {canHide && (
              <Button variant="danger" size="sm" loading={busy === "hide"} disabled={busy !== null} icon={<EyeOff />}
                onClick={() => run("hide", () => api.hide(ev.id), "Comment hidden")}>
                Hide comment
              </Button>
            )}
            <Button variant="primary" size="sm" icon={<Send />}
              loading={busy === "approve" || busy === "reply"}
              disabled={busy !== null || (!(canApprove && !draftChanged) && !draft.trim())}
              onClick={send}>
              {canApprove && !draftChanged
                ? (ev.action === "hide" ? "Approve hide" : "Approve & send")
                : isFollowUp ? "Send follow-up" : "Send reply"}
            </Button>
          </div>
        </footer>
      )}
    </>
  );
}

function Exchange({ ev, now, faded }: { ev: AgentEvent; now: number; faded?: boolean }) {
  const sentLike = ev.status === "sent" || ev.status === "follow_up";
  const replied = ev.reply && (sentLike || (!faded && ev.action === "reply"));
  return (
    <div className={cn("space-y-2", faded && "opacity-70")}>
      <Bubble side="left" meta={timeAgo(ev.created_at, now)}>
        {ev.text}
        {ev.media_text && (
          <span className="mt-1.5 block border-t border-line pt-1.5 text-[13px] text-ink-2">
            {ev.media_text}
          </span>
        )}
        {ev.media_kind && ev.media_status === "failed" && (
          <span className="mt-1 block text-[11px] text-ink-3">Could not transcribe/describe this {ev.media_kind}.</span>
        )}
      </Bubble>
      {replied && (
        <Bubble side="right" tone={sentLike ? "sent" : "draft"}
          meta={ev.status === "follow_up"
            ? "Holding reply sent — your follow-up is still needed"
            : ev.status === "sent" ? `Sent by ${ev.handled_by ?? "agent"}` : "Proposed reply, not sent"}>
          {ev.reply}
        </Bubble>
      )}
    </div>
  );
}

export function Bubble({ side, tone = "sent", meta, children }: { side: "left" | "right"; tone?: "sent" | "draft"; meta?: ReactNode; children: ReactNode }) {
  return (
    <div className={cn("flex flex-col", side === "right" ? "items-end" : "items-start")}>
      <div className={cn(
        "max-w-[85%] whitespace-pre-wrap break-words px-3.5 py-2.5 text-sm leading-relaxed",
        side === "left" && "rounded-2xl rounded-bl-md border border-line bg-panel-2 text-ink",
        side === "right" && tone === "sent" && "rounded-2xl rounded-br-md bg-accent text-accent-ink",
        side === "right" && tone === "draft" && "rounded-2xl rounded-br-md border border-dashed border-accent/50 bg-accent-soft text-ink",
      )}>
        {children}
      </div>
      {meta && <span className="mt-1 px-1 text-[11px] text-ink-3">{meta}</span>}
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-[11px] text-ink-3">{label}</dt>
      <dd className="mt-0.5 text-ink">{children}</dd>
    </div>
  );
}
