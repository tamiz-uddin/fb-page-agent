// Live updates over Server-Sent Events. Keeps a rolling list of recent events
// for the live feed, and pushes every change into the TanStack Query cache so
// lists, counters and open details refresh by themselves.
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type AgentEvent, type AppSettings, type Mode } from "./api";
import { keys } from "./queries";

export type Conn = "connecting" | "live" | "offline";

interface LiveState {
  events: AgentEvent[]; // newest first, most recent ~200
  conn: Conn;
  upsert: (e: AgentEvent) => void;
  /** ids that arrived over the stream in this session, for a subtle highlight */
  fresh: Set<number>;
}

const LiveContext = createContext<LiveState | null>(null);
const KEEP = 200;

export function LiveProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [conn, setConn] = useState<Conn>("connecting");
  const [fresh, setFresh] = useState<Set<number>>(() => new Set());
  const reloadTimer = useRef<number | undefined>(undefined);
  const invalidateTimer = useRef<number | undefined>(undefined);

  // Many events can arrive together; refresh lists and stats at most every 400 ms.
  const scheduleInvalidate = useCallback(() => {
    window.clearTimeout(invalidateTimer.current);
    invalidateTimer.current = window.setTimeout(() => {
      qc.invalidateQueries({ queryKey: ["events"] });
      qc.invalidateQueries({ queryKey: ["threads"] });
      qc.invalidateQueries({ queryKey: ["thread"] });
      qc.invalidateQueries({ queryKey: keys.stats });
    }, 400);
  }, [qc]);

  const upsert = useCallback((e: AgentEvent) => {
    setEvents((prev) => {
      const i = prev.findIndex((p) => p.id === e.id);
      if (i >= 0) {
        const next = prev.slice();
        next[i] = e;
        return next;
      }
      return [e, ...prev].sort((a, b) => b.id - a.id).slice(0, KEEP);
    });
    qc.setQueryData<{ event: AgentEvent; history: AgentEvent[] }>(keys.event(e.id), (old) =>
      old ? { ...old, event: e } : old,
    );
    scheduleInvalidate();
  }, [qc, scheduleInvalidate]);

  const loadInitial = useCallback(async () => {
    setEvents(await api.events({ limit: 100 }));
  }, []);

  useEffect(() => {
    loadInitial().catch(() => {});
    const es = new EventSource("/api/stream", { withCredentials: true });
    let connectedBefore = false;
    es.onopen = () => {
      setConn("live");
      // After a reconnect (not the first connection), catch up on anything missed while offline.
      if (!connectedBefore) {
        connectedBefore = true;
        return;
      }
      window.clearTimeout(reloadTimer.current);
      reloadTimer.current = window.setTimeout(() => {
        loadInitial().catch(() => {});
        scheduleInvalidate();
      }, 300);
    };
    es.onerror = () => setConn(es.readyState === EventSource.CLOSED ? "offline" : "connecting");
    es.onmessage = (msg) => {
      try {
        const { type, data } = JSON.parse(msg.data);
        if (type === "event" && data) {
          const ev = data as AgentEvent;
          setFresh((s) => (s.has(ev.id) ? s : new Set(s).add(ev.id)));
          upsert(ev);
        }
        if (type === "telegram") qc.invalidateQueries({ queryKey: keys.telegram });
        if (type === "post") qc.invalidateQueries({ queryKey: keys.posts });
        if (type === "people") qc.invalidateQueries({ queryKey: ["people"] });
        if (type === "event") {
          qc.invalidateQueries({ queryKey: ["people"] });
          qc.invalidateQueries({ queryKey: ["person"] });
        }
        if (type === "settings" && data?.mode) {
          qc.setQueryData<AppSettings>(keys.settings, (old) => (old ? { ...old, mode: data.mode as Mode } : old));
        }
      } catch {
        /* ignore malformed frames */
      }
    };
    return () => {
      es.close();
      window.clearTimeout(reloadTimer.current);
      window.clearTimeout(invalidateTimer.current);
    };
  }, [loadInitial, upsert, scheduleInvalidate, qc]);

  const value = useMemo(() => ({ events, conn, upsert, fresh }), [events, conn, upsert, fresh]);
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function useLive() {
  const ctx = useContext(LiveContext);
  if (!ctx) throw new Error("useLive outside LiveProvider");
  return ctx;
}
