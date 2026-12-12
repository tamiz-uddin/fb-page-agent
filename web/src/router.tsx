import { createRootRoute, createRoute, createRouter, lazyRouteComponent, useNavigate } from "@tanstack/react-router";
import { AppShell } from "@/components/app/AppShell";
import type { Channel, Platform } from "@/lib/api";
import { Overview } from "@/pages/Overview";

// ?event=<id> opens a conversation over any page, so links to one can be shared.
export interface RootSearch {
  event?: number;
}

const rootRoute = createRootRoute({
  validateSearch: (s: Record<string, unknown>): RootSearch => {
    const id = Number(s.event);
    return Number.isInteger(id) && id > 0 ? { event: id } : {};
  },
  component: AppShell,
});

/** ?thread=<platform>:<sender id> opens one person's conversation; ?show=all lists everyone. */
export interface InboxSearch {
  thread?: string;
  show?: "all";
}

export interface ActivitySearch {
  q?: string;
  status?: string;
  channel?: Channel;
  platform?: Platform;
}

const routes = [
  createRoute({ getParentRoute: () => rootRoute, path: "/", component: Overview }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/inbox",
    component: lazyRouteComponent(() => import("@/pages/Inbox"), "InboxPage"),
    validateSearch: (s: Record<string, unknown>): InboxSearch => ({
      ...(typeof s.thread === "string" && /^[a-z]+:[\w.-]{1,64}$/.test(s.thread) ? { thread: s.thread } : {}),
      ...(s.show === "all" ? { show: "all" as const } : {}),
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/activity",
    component: lazyRouteComponent(() => import("@/pages/ActivityPage"), "ActivityPage"),
    validateSearch: (s: Record<string, unknown>): ActivitySearch => ({
      ...(typeof s.q === "string" && s.q ? { q: s.q } : {}),
      ...(typeof s.status === "string" && s.status ? { status: s.status } : {}),
      ...(s.channel === "dm" || s.channel === "comment" ? { channel: s.channel } : {}),
      ...(s.platform === "facebook" || s.platform === "instagram" ? { platform: s.platform } : {}),
    }),
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/people", component: lazyRouteComponent(() => import("@/pages/PeoplePage"), "PeoplePage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/page", component: lazyRouteComponent(() => import("@/pages/PagePage"), "PagePage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/studio", component: lazyRouteComponent(() => import("@/pages/StudioPage"), "StudioPage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/insights", component: lazyRouteComponent(() => import("@/pages/InsightsPage"), "InsightsPage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/training", component: lazyRouteComponent(() => import("@/pages/VoicePage"), "VoicePage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/knowledge", component: lazyRouteComponent(() => import("@/pages/Knowledge"), "KnowledgePage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/plans", component: lazyRouteComponent(() => import("@/pages/PlansPage"), "PlansPage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/playground", component: lazyRouteComponent(() => import("@/pages/Playground"), "PlaygroundPage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/settings", component: lazyRouteComponent(() => import("@/pages/SettingsPage"), "SettingsPage") }),
] as const;

export const router = createRouter({
  routeTree: rootRoute.addChildren(routes),
  defaultPreload: "intent",
  scrollRestoration: true,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

export type AppPath =
  | "/" | "/inbox" | "/activity" | "/people" | "/page" | "/studio" | "/insights"
  | "/training" | "/knowledge" | "/plans" | "/playground" | "/settings";

/** Open (or with undefined, close) a conversation without leaving the page. */
export function useOpenEvent() {
  const navigate = useNavigate();
  return (id: number | undefined) =>
    navigate({ to: ".", search: (prev) => ({ ...prev, event: id }) });
}
