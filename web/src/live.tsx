// Live state shared by every page: recent events (kept fresh over SSE),
// the current agent mode, and the stream's connection status.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type AgentEvent, type Mode } from "./api";

type Conn = "connecting" | "live" | "offline";

interface LiveState {
  events: AgentEvent[]; // newest first, most recent ~200
  conn: Conn;
  mode: Mode | null;
  setMode: (m: Mode) => void;
  upsert: (e: AgentEvent) => void;
  version: number; // bumps on every change, for pages that refetch (stats)
}

const LiveContext = createContext<LiveState | null>(null);
const KEEP = 200;

export function LiveProvider({ children }: { children: ReactNode }) {
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [conn, setConn] = useState<Conn>("connecting");
  const [mode, setMode] = useState<Mode | null>(null);
  const [version, setVersion] = useState(0);
  const reloadTimer = useRef<number | undefined>(undefined);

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
    setVersion((v) => v + 1);
  }, []);

  const loadInitial = useCallback(async () => {
    const [list, s] = await Promise.all([api.events({ limit: 100 }), api.settings()]);
    setEvents(list);
    setMode(s.mode);
    setVersion((v) => v + 1);
  }, []);

  useEffect(() => {
    loadInitial().catch(() => {});
    const es = new EventSource("/api/stream", { withCredentials: true });
    es.onopen = () => {
      setConn("live");
      // After a reconnect, catch up on anything missed while offline.
      window.clearTimeout(reloadTimer.current);
      reloadTimer.current = window.setTimeout(() => loadInitial().catch(() => {}), 300);
    };
    es.onerror = () => setConn(es.readyState === EventSource.CLOSED ? "offline" : "connecting");
    es.onmessage = (msg) => {
      try {
        const { type, data } = JSON.parse(msg.data);
        if (type === "event" && data) upsert(data as AgentEvent);
        if (type === "settings" && data?.mode) setMode(data.mode as Mode);
      } catch {
        /* ignore malformed frames */
      }
    };
    return () => {
      es.close();
      window.clearTimeout(reloadTimer.current);
    };
  }, [loadInitial, upsert]);

  const value = useMemo(
    () => ({ events, conn, mode, setMode, upsert, version }),
    [events, conn, mode, upsert, version],
  );
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function useLive() {
  const ctx = useContext(LiveContext);
  if (!ctx) throw new Error("useLive outside LiveProvider");
  return ctx;
}
