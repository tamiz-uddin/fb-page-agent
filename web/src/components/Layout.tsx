import { Activity, BookOpen, FlaskConical, Inbox, LayoutDashboard, LogOut, Menu, Settings } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useLive } from "../live";
import { cx } from "./ui";

export type Route = "/" | "/inbox" | "/activity" | "/knowledge" | "/playground" | "/settings";

const NAV: { path: Route; label: string; icon: typeof Inbox }[] = [
  { path: "/", label: "Overview", icon: LayoutDashboard },
  { path: "/inbox", label: "Inbox", icon: Inbox },
  { path: "/activity", label: "Activity", icon: Activity },
  { path: "/knowledge", label: "Knowledge", icon: BookOpen },
  { path: "/playground", label: "Playground", icon: FlaskConical },
  { path: "/settings", label: "Settings", icon: Settings },
];

const MODE_LABEL = { auto: "Auto-reply", review: "Review first", dry_run: "Dry run" } as const;

export function Layout({ route, navigate, user, onLogout, children }: {
  route: Route; navigate: (r: Route) => void; user: string; onLogout: () => void; children: ReactNode;
}) {
  const { conn, mode, events } = useLive();
  const [open, setOpen] = useState(false);
  const attention = events.filter((e) => ["escalated", "draft", "error"].includes(e.status)).length;

  const nav = (
    <nav className="flex flex-1 flex-col gap-0.5 px-3">
      {NAV.map(({ path, label, icon: Icon }) => (
        <a
          key={path}
          href={path}
          onClick={(e) => { e.preventDefault(); navigate(path); setOpen(false); }}
          className={cx(
            "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
            route === path ? "bg-white/[0.07] font-medium text-ink" : "text-ink-2 hover:bg-white/[0.04] hover:text-ink",
          )}
          aria-current={route === path ? "page" : undefined}
        >
          <Icon className="size-4" aria-hidden />
          <span className="flex-1">{label}</span>
          {path === "/inbox" && attention > 0 && (
            <span className="rounded-full bg-warning/15 px-1.5 text-[11px] font-semibold text-warning">{attention}</span>
          )}
        </a>
      ))}
    </nav>
  );

  const sidebar = (
    <div className="flex h-full flex-col gap-6 py-5">
      <div className="flex items-center gap-2.5 px-6">
        <div className="grid size-8 place-items-center rounded-lg bg-accent">
          <svg viewBox="0 0 32 32" className="size-5" aria-hidden><path d="M8 11h16M8 16h11M8 21h7" stroke="white" strokeWidth="2.6" strokeLinecap="round" /></svg>
        </div>
        <div>
          <p className="text-sm font-semibold leading-tight">Page Agent</p>
          <p className="text-[11px] text-ink-3">Facebook automation</p>
        </div>
      </div>
      {nav}
      <div className="space-y-3 px-6">
        <div className="rounded-lg border border-line bg-panel-2 p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-ink-3">Stream</span>
            <span className="inline-flex items-center gap-1.5 text-ink-2">
              <span className={cx("size-1.5 rounded-full", conn === "live" ? "live-dot bg-good" : conn === "connecting" ? "bg-warning" : "bg-critical")} />
              {conn === "live" ? "Live" : conn === "connecting" ? "Connecting" : "Offline"}
            </span>
          </div>
          <div className="mt-2 flex items-center justify-between">
            <span className="text-ink-3">Mode</span>
            <button onClick={() => navigate("/settings")} className="text-ink-2 hover:text-ink">{mode ? MODE_LABEL[mode] : "—"}</button>
          </div>
        </div>
        <div className="flex items-center justify-between text-xs text-ink-3">
          <span className="truncate">{user}</span>
          <button onClick={onLogout} className="inline-flex items-center gap-1 hover:text-ink"><LogOut className="size-3.5" />Sign out</button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 border-r border-line bg-panel/60 lg:block">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-30 lg:hidden">
          <button className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} aria-label="Close menu" />
          <aside className="drawer-enter relative h-full w-64 border-r border-line bg-panel">{sidebar}</aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-line px-4 py-3 lg:hidden">
          <button onClick={() => setOpen(true)} aria-label="Open menu" className="text-ink-2"><Menu className="size-5" /></button>
          <p className="text-sm font-semibold">Page Agent</p>
        </header>
        <main className="flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 px-6 pb-5 pt-7 lg:px-8">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-3">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}
