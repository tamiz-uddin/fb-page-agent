import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useNavigate, useRouterState } from "@tanstack/react-router";
import { ChevronsUpDown, Ellipsis, LogOut, Menu, Monitor, Moon, Search, Sun } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Dialog, SheetContent } from "@/components/ui/dialog";
import {
  Dropdown, DropdownContent, DropdownItem, DropdownLabel, DropdownRadioGroup, DropdownRadioItem,
  DropdownSeparator, DropdownTrigger,
} from "@/components/ui/dropdown";
import { Avatar, Kbd } from "@/components/ui/misc";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Mode } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLive, type Conn } from "@/lib/live";
import { attentionQuery, MODE_LABEL, settingsQuery, useSetMode } from "@/lib/queries";
import { useTheme, type ThemePref } from "@/lib/theme";
import { cn, modKey } from "@/lib/utils";
import { CommandMenu } from "./CommandMenu";
import { EventSheet } from "./EventSheet";
import { NAV_GROUPS, NAV_ITEMS } from "./nav";

export function AppShell() {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const openPalette = useCallback(() => setPaletteOpen(true), []);
  useGoShortcuts(openPalette);

  useEffect(() => setMobileOpen(false), [pathname]);

  return (
    <TooltipProvider delayDuration={300}>
        <div className="app-glow flex h-full">
          <a href="#main"
            className="sr-only z-[60] rounded-lg bg-panel px-3 py-2 text-sm font-medium shadow-pop focus:not-sr-only focus:absolute focus:left-3 focus:top-3">
            Skip to content
          </a>
          <aside className="hidden w-60 shrink-0 border-r border-line bg-panel/70 backdrop-blur-xl lg:block xl:w-64">
            <Sidebar />
          </aside>
          <Dialog open={mobileOpen} onOpenChange={setMobileOpen}>
            <SheetContent title="Menu" className="left-0 right-auto w-72 max-w-[85vw] border-l-0 border-r sm:max-w-72 data-[state=open]:slide-in-from-left-8 data-[state=closed]:slide-out-to-left-8">
              <Sidebar />
            </SheetContent>
          </Dialog>

          <div className="flex min-w-0 flex-1 flex-col">
            <Topbar onMenu={() => setMobileOpen(true)} onSearch={() => setPaletteOpen(true)} />
            <main id="main" tabIndex={-1} className="relative flex-1 overflow-y-auto outline-none">
              <div key={pathname} className="animate-in fade-in-0 slide-in-from-bottom-1 duration-200">
                <Outlet />
              </div>
            </main>
          </div>
          <BottomNav onMore={() => setMobileOpen(true)} />
        </div>
        <EventSheet />
        <CommandMenu open={paletteOpen} onOpenChange={setPaletteOpen} />
    </TooltipProvider>
  );
}

function Sidebar() {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const attention = useQuery(attentionQuery);
  const count = attention.data?.length ?? 0;

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 px-4 pb-3 pt-4">
        <Logo />
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold tracking-tight">Page Agent</p>
          <p className="truncate text-[11px] text-ink-3">Social automation</p>
        </div>
      </div>

      <nav className="flex-1 space-y-4 overflow-y-auto px-2.5 py-1.5" aria-label="Main">
        {NAV_GROUPS.map((g) => (
          <div key={g.label}>
            <p className="px-2.5 pb-1 text-[11px] font-medium uppercase tracking-wider text-ink-3">{g.label}</p>
            <ul className="space-y-0.5">
              {g.items.map(({ to, label, icon: Icon }) => {
                const active = pathname === to;
                return (
                  <li key={to} className="relative">
                    {active && <span className="absolute inset-0 rounded-lg border border-line bg-panel-2 shadow-card" />}
                    <Link to={to} search={{}} aria-current={active ? "page" : undefined}
                      className={cn("relative flex min-h-11 items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors lg:min-h-9 lg:py-1.5",
                        active ? "font-medium text-ink" : "text-ink-2 hover:bg-hover hover:text-ink")}>
                      <Icon className={cn("size-4", active ? "text-accent" : "text-ink-3")} aria-hidden />
                      <span className="flex-1">{label}</span>
                      {to === "/inbox" && count > 0 && (
                        <span className="tabular rounded-full bg-warning/15 px-1.5 py-px text-[11px] font-semibold text-warning">{count}</span>
                      )}
                      {to === "/inbox" && attention.isError && (
                        <span className="rounded-full bg-critical/15 px-1.5 py-px text-[11px] font-semibold text-critical"
                          title="Couldn't load how many conversations need you">!</span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className="space-y-1.5 border-t border-line p-2.5">
        <ModeSwitcher />
        <UserMenu />
      </div>
    </div>
  );
}

function Logo() {
  return (
    <div className="relative grid size-8 shrink-0 place-items-center rounded-[10px] bg-gradient-to-br from-accent to-violet shadow-pop">
      <svg viewBox="0 0 32 32" className="size-[18px]" aria-hidden>
        <path d="M8 11h16M8 16h11M8 21h7" stroke="white" strokeWidth="2.6" strokeLinecap="round" />
      </svg>
      <span className="absolute inset-0 rounded-[10px] ring-1 ring-inset ring-white/20" />
    </div>
  );
}

const MODE_DOT: Record<Mode, string> = { auto: "bg-good", review: "bg-violet", dry_run: "bg-ink-3" };

function ModeSwitcher() {
  const settings = useQuery(settingsQuery);
  const setMode = useSetMode();
  const mode = settings.data?.mode;
  return (
    <Dropdown>
      <DropdownTrigger className="flex min-h-11 w-full items-center gap-2.5 rounded-lg border border-line bg-panel-2/60 px-2.5 py-1.5 text-left lg:min-h-0 transition-colors hover:border-line-strong">
        <span className={cn("size-2 rounded-full", mode ? MODE_DOT[mode] : "bg-line-strong")} />
        <span className="min-w-0 flex-1">
          <span className="block text-[11px] text-ink-3">Agent mode</span>
          <span className="block truncate text-sm font-medium">
            {mode ? MODE_LABEL[mode] : settings.isError ? "Couldn't load" : "…"}
          </span>
        </span>
        <ChevronsUpDown className="size-4 text-ink-3" />
      </DropdownTrigger>
      <DropdownContent align="start" side="top" className="w-60">
        <DropdownLabel>Agent mode</DropdownLabel>
        <DropdownRadioGroup value={mode} onValueChange={(v) => v !== mode && setMode.mutate(v as Mode)}>
          {(Object.keys(MODE_LABEL) as Mode[]).map((m) => (
            <DropdownRadioItem key={m} value={m}>
              <span className={cn("size-2 rounded-full", MODE_DOT[m])} />
              {MODE_LABEL[m]}
            </DropdownRadioItem>
          ))}
        </DropdownRadioGroup>
      </DropdownContent>
    </Dropdown>
  );
}

function UserMenu() {
  const { user, logout } = useAuth();
  const { pref, setPref } = useTheme();
  return (
    <Dropdown>
      <DropdownTrigger className="flex min-h-11 w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left lg:min-h-0 transition-colors hover:bg-hover">
        <Avatar name={user ?? "?"} className="size-7" />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{user}</span>
          <span className="block text-[11px] text-ink-3">Administrator</span>
        </span>
        <ChevronsUpDown className="size-4 text-ink-3" />
      </DropdownTrigger>
      <DropdownContent align="start" side="top" className="w-60">
        <DropdownLabel>Theme</DropdownLabel>
        <DropdownRadioGroup value={pref} onValueChange={(v) => setPref(v as ThemePref)}>
          <DropdownRadioItem value="dark"><Moon />Dark</DropdownRadioItem>
          <DropdownRadioItem value="light"><Sun />Light</DropdownRadioItem>
          <DropdownRadioItem value="system"><Monitor />System</DropdownRadioItem>
        </DropdownRadioGroup>
        <DropdownSeparator />
        <DropdownItem onSelect={() => logout()}><LogOut />Sign out</DropdownItem>
      </DropdownContent>
    </Dropdown>
  );
}

const CONN: Record<Conn, { label: string; dot: string }> = {
  live: { label: "Live", dot: "bg-good animate-pulse-dot" },
  connecting: { label: "Connecting", dot: "bg-warning" },
  offline: { label: "Offline", dot: "bg-critical" },
};

function Topbar({ onMenu, onSearch }: { onMenu: () => void; onSearch: () => void }) {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const { conn } = useLive();
  const { resolved, setPref } = useTheme();
  const current = NAV_ITEMS.find((n) => n.to === pathname);

  return (
    <header className="sticky top-0 z-20 flex h-12 shrink-0 items-center gap-2 border-b border-line bg-canvas/75 px-3 backdrop-blur-xl sm:px-4 lg:px-6">
      <button onClick={onMenu} aria-label="Open menu" className="-ml-1 grid size-10 shrink-0 place-items-center rounded-lg text-ink-2 hover:bg-hover lg:hidden">
        <Menu className="size-5" />
      </button>
      <p className="min-w-0 truncate text-sm font-medium text-ink-2">
        <span className="hidden text-ink-3 sm:inline">Page Agent</span>
        <span className="mx-2 hidden text-line-strong sm:inline">/</span>
        <span className="text-ink">{current?.label ?? "Overview"}</span>
      </p>

      <div className="ml-auto flex items-center gap-2">
        <button onClick={onSearch}
          className="hidden h-9 w-56 items-center gap-2 rounded-lg xl:w-64 border border-line bg-panel px-2.5 text-sm text-ink-3 shadow-xs transition-colors hover:border-line-strong hover:text-ink-2 sm:flex">
          <Search className="size-4" />
          <span className="min-w-0 flex-1 truncate text-left">Search or jump to…</span>
          <Kbd>{modKey}</Kbd><Kbd>K</Kbd>
        </button>
        <button onClick={onSearch} aria-label="Search" className="grid size-10 place-items-center rounded-lg text-ink-2 hover:bg-hover sm:hidden">
          <Search className="size-4" />
        </button>
        <span className="hidden items-center gap-1.5 rounded-full border border-line bg-panel px-2.5 py-1 text-xs text-ink-2 md:inline-flex"
          role="status" aria-label={`Live updates: ${CONN[conn].label}`}>
          <span className={cn("size-1.5 rounded-full", CONN[conn].dot)} />
          {CONN[conn].label}
        </span>
        <button
          onClick={() => setPref(resolved === "dark" ? "light" : "dark")}
          aria-label={resolved === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          className="grid size-10 place-items-center rounded-lg text-ink-2 transition-colors hover:bg-hover hover:text-ink sm:size-9"
        >
          {resolved === "dark" ? <Sun className="size-4" /> : <Moon className="size-4" />}
        </button>
      </div>
    </header>
  );
}

/** Primary sections for the mobile bottom bar; everything else lives in the drawer. */
const BOTTOM_NAV = ["/", "/inbox", "/activity", "/studio"] as const;

function BottomNav({ onMore }: { onMore: () => void }) {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const attention = useQuery(attentionQuery);
  const count = attention.data?.length ?? 0;
  const items = BOTTOM_NAV.map((to) => NAV_ITEMS.find((n) => n.to === to)!);
  const moreActive = !items.some((n) => n.to === pathname);
  const itemCls = (active: boolean) =>
    cn("relative flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg text-[10px] font-medium transition-colors",
      active ? "text-accent" : "text-ink-3 active:bg-hover");
  return (
    <nav aria-label="Primary"
      className="fixed inset-x-0 bottom-0 z-30 flex gap-1 border-t border-line bg-panel/90 px-2 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl lg:hidden">
      {items.map(({ to, label, icon: Icon }) => {
        const active = pathname === to;
        return (
          <Link key={to} to={to} search={{}} aria-current={active ? "page" : undefined} className={itemCls(active)}>
            <span className="relative">
              <Icon className="size-5" aria-hidden />
              {to === "/inbox" && count > 0 && (
                <span className="tabular absolute -right-2.5 -top-1.5 min-w-4 rounded-full bg-warning px-1 text-center text-[10px] font-semibold leading-4 text-white"
                  aria-label={`${count} waiting for you`}>{count}</span>
              )}
            </span>
            {label}
          </Link>
        );
      })}
      <button onClick={onMore} aria-label="More sections" aria-haspopup="dialog" className={itemCls(moreActive)}>
        <Ellipsis className="size-5" aria-hidden />
        More
      </button>
    </nav>
  );
}

/** ⌘K / Ctrl K opens the palette; "g" then a letter jumps to a page (as in GitHub or Linear). */
function useGoShortcuts(openPalette: () => void) {
  const navigate = useNavigate();
  useEffect(() => {
    let pendingG = 0;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing = target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openPalette();
        return;
      }
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "g") {
        pendingG = Date.now();
        return;
      }
      if (Date.now() - pendingG < 1000) {
        const item = NAV_ITEMS.find((n) => n.key === e.key);
        pendingG = 0;
        if (item) navigate({ to: item.to });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, openPalette]);
}
