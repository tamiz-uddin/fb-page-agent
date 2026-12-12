import { keepPreviousData, queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, type Channel, type Mode, type Platform } from "./api";

export const keys = {
  me: ["me"] as const,
  stats: ["stats"] as const,
  followups: ["followups"] as const,
  proactive: ["proactive"] as const,
  shadow: ["shadow"] as const,
  settings: ["settings"] as const,
  ai: ["ai"] as const,
  media: ["media"] as const,
  timing: ["timing"] as const,
  pageProfile: ["page", "profile"] as const,
  pagePosts: ["page", "posts"] as const,
  pageScheduled: ["page", "scheduled"] as const,
  pageComments: (id: string) => ["page", "comments", id] as const,
  pageInsights: (days: number) => ["page", "insights", days] as const,
  legal: ["legal"] as const,
  health: ["health"] as const,
  knowledge: ["knowledge"] as const,
  pretraining: ["pretraining"] as const,
  security: ["security"] as const,
  telegram: ["telegram"] as const,
  voice: ["voice"] as const,
  voiceExamples: ["voice", "examples"] as const,
  people: (q: string, tag: string) => ["people", q, tag] as const,
  person: (id: number) => ["person", id] as const,
  assistant: ["assistant"] as const,
  insights: (days: number) => ["insights", days] as const,
  suggestions: ["knowledge", "suggestions"] as const,
  posts: ["posts"] as const,
  training: ["training"] as const,
  plans: ["plans"] as const,
  threads: (q: string, needs: boolean) => ["threads", q, needs] as const,
  thread: (platform: string, senderId: string) => ["thread", platform, senderId] as const,
  events: (f: EventFilter) => ["events", f] as const,
  attention: ["events", "attention"] as const,
  event: (id: number) => ["event", id] as const,
};

export interface EventFilter {
  status?: string;
  channel?: Channel | "";
  platform?: Platform | "";
  q?: string;
}

export const ATTENTION = ["escalated", "draft", "error", "follow_up"] as const;

export const statsQuery = queryOptions({ queryKey: keys.stats, queryFn: api.stats, refetchInterval: 60_000 });
// GET /proactive can generate suggestions with an LLM call, so never auto-retry it:
// the default retry policy would fire up to three generations for one failure.
export const proactiveQuery = queryOptions({
  queryKey: keys.proactive, queryFn: api.proactive, refetchInterval: 300_000, retry: false,
});
export const settingsQuery = queryOptions({ queryKey: keys.settings, queryFn: api.settings });
export const healthQuery = queryOptions({ queryKey: keys.health, queryFn: () => api.health(), staleTime: 60_000 });
export const knowledgeQuery = queryOptions({ queryKey: keys.knowledge, queryFn: api.knowledge, staleTime: Infinity });
export const attentionQuery = queryOptions({
  queryKey: keys.attention,
  queryFn: () => api.events({ status: ATTENTION.join(","), limit: 200 }),
});

/** Newest page of events for a filter; older pages are fetched on demand by the caller. */
export function useEventsPage(f: EventFilter) {
  return useQuery({
    queryKey: keys.events(f),
    queryFn: () => api.events({ ...f, limit: 50 }),
    placeholderData: keepPreviousData,
  });
}

export function useEventDetail(id: number | null) {
  return useQuery({
    queryKey: keys.event(id ?? 0),
    queryFn: () => api.event(id!),
    enabled: id != null,
  });
}

export function useSetMode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (m: Mode) => api.setMode(m),
    onSuccess: (s) => {
      qc.setQueryData(keys.settings, s);
      toast.success(`Mode set to ${MODE_LABEL[s.mode]}`);
    },
    onError: (e) => toast.error(e.message),
  });
}

export const MODE_LABEL: Record<Mode, string> = { auto: "Auto-reply", review: "Review first", dry_run: "Dry run" };
