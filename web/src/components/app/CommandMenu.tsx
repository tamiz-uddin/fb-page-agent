import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Command } from "cmdk";
import { CornerDownLeft, LogOut, Monitor, Moon, RefreshCw, Search, Sun, Zap } from "lucide-react";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Kbd } from "@/components/ui/misc";
import { api, type Mode } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { timeAgo } from "@/lib/format";
import { useLive } from "@/lib/live";
import { keys, MODE_LABEL, useSetMode } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import { useOpenEvent } from "@/router";
import { NAV_ITEMS } from "./nav";
import { ChannelIcon, StatusBadge } from "./status";

export function CommandMenu({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const openEvent = useOpenEvent();
  const qc = useQueryClient();
  const { events } = useLive();
  const { logout } = useAuth();
  const { setPref } = useTheme();
  const setMode = useSetMode();

  const run = (fn: () => void) => () => {
    onOpenChange(false);
    fn();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="bottom-auto top-[6dvh] max-w-xl rounded-2xl p-0 sm:top-[10vh]" aria-describedby={undefined}>
        <DialogTitle className="sr-only">Command menu</DialogTitle>
        <Command loop className="flex max-h-[min(76dvh,32rem)] flex-col"
          filter={(value, search, keywords) => {
            const hay = `${value} ${(keywords ?? []).join(" ")}`.toLowerCase();
            return search.toLowerCase().split(/\s+/).every((w) => hay.includes(w)) ? 1 : 0;
          }}>
          <div className="flex items-center gap-2.5 border-b border-line px-4">
            <Search className="size-4 shrink-0 text-ink-3" />
            <Command.Input autoFocus placeholder="Search pages, actions, conversations…"
              className="h-12 min-w-0 flex-1 bg-transparent text-base text-ink outline-none placeholder:text-ink-3 sm:text-sm" />
            <Kbd>Esc</Kbd>
          </div>
          <Command.List className="flex-1 overflow-y-auto p-2 [&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-ink-3">
            <Command.Empty className="py-10 text-center text-sm text-ink-3">Nothing matches.</Command.Empty>

            <Command.Group heading="Go to">
              {NAV_ITEMS.map((n) => (
                <Item key={n.to} value={`go ${n.label}`} keywords={[n.description]} onSelect={run(() => navigate({ to: n.to }))}
                  icon={<n.icon />} hint={<><Kbd>G</Kbd><Kbd>{n.key.toUpperCase()}</Kbd></>}>
                  {n.label}
                  <span className="ml-2 text-ink-3">{n.description}</span>
                </Item>
              ))}
            </Command.Group>

            <Command.Group heading="Agent mode">
              {(Object.keys(MODE_LABEL) as Mode[]).map((m) => (
                <Item key={m} value={`mode ${MODE_LABEL[m]}`} keywords={["switch", "agent"]} icon={<Zap />}
                  onSelect={run(() => setMode.mutate(m))}>
                  Switch to {MODE_LABEL[m]}
                </Item>
              ))}
            </Command.Group>

            {events.length > 0 && (
              <Command.Group heading="Recent conversations">
                {events.slice(0, 8).map((e) => (
                  <Item key={e.id} value={`event ${e.id} ${e.sender_name ?? ""} ${e.text ?? ""}`}
                    icon={<ChannelIcon channel={e.channel} className="ring-0" />}
                    onSelect={run(() => openEvent(e.id))}
                    hint={<StatusBadge status={e.status} />}>
                    <span className="truncate">
                      <span className="font-medium">{e.sender_name || "Someone"}</span>
                      <span className="ml-2 text-ink-3">{e.text}</span>
                    </span>
                    <span className="ml-auto shrink-0 pl-3 text-xs text-ink-3">{timeAgo(e.created_at)}</span>
                  </Item>
                ))}
              </Command.Group>
            )}

            <Command.Group heading="General">
              <Item value="recheck connection health" keywords={["facebook", "token", "webhook"]} icon={<RefreshCw />}
                onSelect={run(async () => {
                  const t = toast.loading("Checking Facebook connection…");
                  try {
                    const h = await api.health(true);
                    qc.setQueryData(keys.health, h);
                    toast[h.token.ok && h.webhook.ok ? "success" : "warning"](
                      h.token.ok && h.webhook.ok ? "Connection healthy" : "Connection needs attention", { id: t });
                  } catch (e) {
                    toast.error((e as Error).message, { id: t });
                  }
                })}>
                Re-check connection health
              </Item>
              <Item value="theme dark" icon={<Moon />} onSelect={run(() => setPref("dark"))}>Dark theme</Item>
              <Item value="theme light" icon={<Sun />} onSelect={run(() => setPref("light"))}>Light theme</Item>
              <Item value="theme system" icon={<Monitor />} onSelect={run(() => setPref("system"))}>Match system theme</Item>
              <Item value="sign out logout" icon={<LogOut />} onSelect={run(() => logout())}>Sign out</Item>
            </Command.Group>
          </Command.List>
          <div className="flex items-center gap-4 border-t border-line px-4 py-2 text-[11px] text-ink-3">
            <span className="inline-flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span>
            <span className="inline-flex items-center gap-1"><Kbd><CornerDownLeft className="size-3" /></Kbd> open</span>
          </div>
        </Command>
      </DialogContent>
    </Dialog>
  );
}

function Item({ children, icon, hint, ...props }: React.ComponentProps<typeof Command.Item> & { icon?: ReactNode; hint?: ReactNode }) {
  return (
    <Command.Item
      {...props}
      className="flex cursor-default select-none items-center gap-3 rounded-lg px-2.5 py-2 text-sm text-ink-2 data-[selected=true]:bg-hover data-[selected=true]:text-ink [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-ink-3"
    >
      {icon && <span className="grid size-5 shrink-0 place-items-center text-ink-3 [&_svg]:size-4">{icon}</span>}
      <span className="flex min-w-0 flex-1 items-center">{children}</span>
      {hint && <span className="flex shrink-0 items-center gap-1">{hint}</span>}
    </Command.Item>
  );
}
