import { Bot, CheckCheck, EyeOff, Send, Sparkles, User, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, ApiError, type AgentEvent } from "../api";
import { useLive } from "../live";
import { Button, ChannelBadge, StatusBadge, cx, formatMs, fullTime, timeAgo, useNow } from "./ui";

const MESSENGER_WINDOW_S = 24 * 3600;

export function EventDrawer({ eventId, onClose }: { eventId: number | null; onClose: () => void }) {
  const { events, upsert } = useLive();
  const now = useNow();
  const [detail, setDetail] = useState<{ event: AgentEvent; history: AgentEvent[] } | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Prefer the live copy so the drawer updates while open.
  const live = events.find((e) => e.id === eventId);
  const ev = live ?? detail?.event ?? null;

  useEffect(() => {
    if (eventId == null) return;
    setDetail(null);
    setError(null);
    api.event(eventId).then((d) => {
      setDetail(d);
      setDraft(d.event.reply ?? "");
    }).catch((e) => setError(e.message));
  }, [eventId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (eventId == null) return null;

  async function run(name: string, fn: () => Promise<AgentEvent>) {
    setBusy(name);
    setError(null);
    try {
      upsert(await fn());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong");
    } finally {
      setBusy(null);
    }
  }

  const done = ev && ["sent", "hidden", "resolved"].includes(ev.status);
  const canApprove = ev && !done && (ev.action === "reply" || ev.action === "hide") && ev.status !== "thinking";
  const outsideWindow = ev?.channel === "messenger" && now / 1000 - ev.created_at > MESSENGER_WINDOW_S;
  const draftChanged = ev && draft.trim() !== (ev.reply ?? "").trim();

  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-label="Event details">
      <button className="absolute inset-0 bg-black/50 backdrop-blur-[2px]" onClick={onClose} aria-label="Close" />
      <aside className="drawer-enter relative flex h-full w-full max-w-xl flex-col border-l border-line bg-panel shadow-2xl">
        <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
          <div className="flex min-w-0 items-center gap-3">
            {ev && <ChannelBadge channel={ev.channel} compact />}
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold">
                {ev?.sender_name || (ev?.channel === "messenger" ? "Messenger user" : "Commenter")}
              </p>
              {ev && <p className="text-xs text-ink-3" title={fullTime(ev.created_at)}>#{ev.id} · {timeAgo(ev.created_at, now)}</p>}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {ev && <StatusBadge status={ev.status} />}
            <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close" icon={<X className="size-4" />} />
          </div>
        </header>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5">
          {!ev && !error && <p className="text-sm text-ink-3">Loading…</p>}
          {ev && (
            <>
              <section>
                <Label icon={<User className="size-3.5" />}>{ev.channel === "messenger" ? "Message" : "Comment"}</Label>
                <div className="whitespace-pre-wrap rounded-lg bg-panel-2 px-4 py-3 text-sm leading-relaxed ring-1 ring-line">
                  {ev.text}
                </div>
              </section>

              <section>
                <Label icon={<Sparkles className="size-3.5" />}>Agent decision</Label>
                <div className="rounded-lg px-4 py-3 ring-1 ring-line">
                  {ev.status === "thinking" ? (
                    <p className="text-sm text-ink-3">Deciding…</p>
                  ) : (
                    <dl className="grid grid-cols-[112px_1fr] gap-y-2 text-sm">
                      <dt className="text-ink-3">Action</dt>
                      <dd className="font-medium capitalize">{ev.action ?? "—"}</dd>
                      <dt className="text-ink-3">Reason</dt>
                      <dd className="text-ink-2">{ev.reason ?? "—"}</dd>
                      <dt className="text-ink-3">Response time</dt>
                      <dd className="text-ink-2">{formatMs(ev.latency_ms)}</dd>
                      <dt className="text-ink-3">Handled by</dt>
                      <dd className="flex items-center gap-1.5 text-ink-2">
                        {ev.handled_by === "agent" ? <Bot className="size-3.5" /> : <User className="size-3.5" />}
                        {ev.handled_by ?? "—"}
                      </dd>
                    </dl>
                  )}
                </div>
                {ev.error && (
                  <p className="mt-2 rounded-lg bg-critical/10 px-3 py-2 text-xs text-[#f07172] ring-1 ring-critical/30">
                    Facebook error: {ev.error}
                  </p>
                )}
              </section>

              {!done && (
                <section>
                  <Label icon={<Send className="size-3.5" />}>
                    {ev.channel === "comment" ? "Public reply" : "Reply"}
                  </Label>
                  <textarea
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    rows={4}
                    maxLength={2000}
                    placeholder={ev.channel === "comment" ? "Everyone can see a comment reply…" : "Write a reply…"}
                    className="w-full resize-y rounded-lg bg-panel-2 px-4 py-3 text-sm leading-relaxed ring-1 ring-line outline-none placeholder:text-ink-3 focus:ring-accent"
                  />
                  <div className="mt-1 flex justify-between text-[11px] text-ink-3">
                    <span>{outsideWindow ? "Over 24 hours old: Messenger may refuse a standard reply." : ""}</span>
                    <span>{draft.length}/2000</span>
                  </div>
                </section>
              )}

              {done && ev.reply && ev.action === "reply" && (
                <section>
                  <Label icon={<Send className="size-3.5" />}>Sent reply</Label>
                  <div className="whitespace-pre-wrap rounded-lg bg-accent/10 px-4 py-3 text-sm ring-1 ring-accent/25">{ev.reply}</div>
                </section>
              )}

              {error && <p className="rounded-lg bg-critical/10 px-3 py-2 text-xs text-[#f07172] ring-1 ring-critical/30">{error}</p>}

              {detail && detail.history.length > 0 && (
                <section>
                  <Label>Earlier from this person</Label>
                  <ul className="space-y-2">
                    {detail.history.slice(0, 8).map((h) => (
                      <li key={h.id} className="rounded-lg px-3 py-2 text-xs ring-1 ring-line">
                        <div className="mb-1 flex items-center justify-between gap-2 text-ink-3">
                          <span>{timeAgo(h.created_at, now)}</span>
                          <StatusBadge status={h.status} />
                        </div>
                        <p className="line-clamp-2 text-ink-2">{h.text}</p>
                        {h.reply && h.status === "sent" && <p className="mt-1 line-clamp-2 text-ink-3">↳ {h.reply}</p>}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </>
          )}
        </div>

        {ev && !done && (
          <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-line px-5 py-3.5">
            <Button variant="ghost" size="sm" loading={busy === "resolve"} icon={<CheckCheck className="size-4" />}
              onClick={() => run("resolve", () => api.resolve(ev.id))}>
              Mark resolved
            </Button>
            {ev.channel === "comment" && (
              <Button variant="danger" size="sm" loading={busy === "hide"} icon={<EyeOff className="size-4" />}
                onClick={() => run("hide", () => api.hide(ev.id))}>
                Hide comment
              </Button>
            )}
            {canApprove && !draftChanged ? (
              <Button variant="primary" size="sm" loading={busy === "approve"} icon={<Send className="size-4" />}
                onClick={() => run("approve", () => api.approve(ev.id))}>
                Approve {ev.action === "hide" ? "hide" : "& send"}
              </Button>
            ) : (
              <Button variant="primary" size="sm" disabled={!draft.trim()} loading={busy === "reply"}
                icon={<Send className="size-4" />} onClick={() => run("reply", () => api.reply(ev.id, draft.trim()))}>
                Send reply
              </Button>
            )}
          </footer>
        )}
      </aside>
    </div>
  );
}

function Label({ children, icon }: { children: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <h3 className={cx("mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-3")}>
      {icon}
      {children}
    </h3>
  );
}
