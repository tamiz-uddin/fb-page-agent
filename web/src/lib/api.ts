export type Channel = "dm" | "comment";
export type Platform = "facebook" | "instagram";
export type Status =
  | "thinking" | "sent" | "hidden" | "ignored" | "escalated"
  | "draft" | "dry_run" | "error" | "resolved" | "follow_up" | "waiting" | "sending" | "merged";
export type Action = "reply" | "hide" | "escalate" | "ignore";
export type Mode = "auto" | "review" | "dry_run";

export interface AgentEvent {
  id: number;
  created_at: number;
  updated_at: number;
  platform: Platform;
  channel: Channel;
  external_id: string;
  sender_id: string | null;
  sender_name: string | null;
  post_id: string | null;
  text: string | null;
  action: Action | null;
  reply: string | null;
  reason: string | null;
  status: Status;
  latency_ms: number | null;
  error: string | null;
  handled_by: string | null;
  draft: string | null;
  topic: string | null;
  confidence: "high" | "medium" | "low" | null;
  emotion: string | null;
  send_at?: number | null;
  media_kind?: string | null;
  media_text?: string | null;
  media_status?: "none" | "ok" | "failed" | "skipped" | null;
  // Self-check critic (Phase 3): null = did not run. Flags are codes only.
  critic_verdict?: "ok" | "revised" | "escalate" | null;
  critic_flags?: string | null; // JSON list of flag codes
}

export interface Training {
  scope: "personal" | "conversation" | "business";
  persona: string;
  rules: string[];
}

export type PlanStatus = "active" | "done" | "cancelled";
export type StepKind = "reply" | "hide" | "resolve" | "post";
export type StepStatus = "pending" | "running" | "done" | "skipped" | "failed";

export interface PlanStep {
  id: number;
  plan_id: number;
  idx: number;
  kind: StepKind;
  event_id: number | null;
  text: string | null;
  reason: string | null;
  status: StepStatus;
  error: string | null;
  result: string | null;
  created_at: number;
  updated_at: number;
}

export interface Plan {
  id: number;
  created_at: number;
  updated_at: number;
  goal: string;
  status: PlanStatus;
  created_by: string | null;
  steps: PlanStep[];
}

export interface ProactiveSuggestion {
  contact_id: number;
  occasion: string;
  draft: string;
  name: string | null;
  relationship: string;
  fact_id?: number | null; // set for Memory 2.0 due-loop suggestions; dismiss closes the loop
}

export interface Proactive {
  suggestions: ProactiveSuggestion[];
  generated_at: number | null;
}

export interface Shadow {
  proposed: AgentEvent[];
  corrected: AgentEvent[];
}

export interface ShadowExport {
  scenarios: Record<string, unknown>[];
  note: string;
}

export interface Turn {
  role: "customer" | "page";
  text: string;
}

export type Relationship = "partner" | "family" | "friend" | "colleague" | "other" | "";

export interface Contact {
  id: number;
  platform: Platform;
  sender_id: string;
  name: string | null;
  first_seen: number;
  last_seen: number;
  message_count: number;
  tags: string;
  notes: string;
  summary: string;
  relationship: Relationship;
  paused_until: number | null;
  updated_at: number;
}

export interface Thread {
  platform: Platform;
  sender_id: string;
  name: string | null;
  contact_id: number | null;
  count: number;
  pending: number;
  last: AgentEvent;
}

export type FactKind = "fact" | "event" | "promise" | "preference" | "joke" | "nickname" | "loop";
export type FactStatus = "active" | "done" | "superseded" | "expired";
export type FactConfidence = "high" | "medium" | "low";

export interface Fact {
  id: number;
  contact_id: number;
  text: string;
  source_event_id: number | null;
  created_at: number;
  // Memory 2.0 structured fields (migration 0014)
  kind: FactKind;
  event_date: string | null; // YYYY-MM-DD the fact is about
  due_at: number | null; // epoch: follow-up draft becomes due
  confidence: FactConfidence;
  status: FactStatus;
  superseded_by: number | null;
}

export interface FactPatch {
  text?: string;
  kind?: FactKind;
  event_date?: string | null;
  due_at?: number | null;
  confidence?: FactConfidence;
  status?: FactStatus;
}

export interface VoiceStatus {
  enabled: boolean;
  profile: string;
  learned_at: number | null;
  learned_from: number;
  examples: number;
  edits: number;
}

export interface VoiceExample {
  id: number;
  created_at: number;
  channel: Channel;
  platform: Platform;
  text: string | null;
  reply: string | null;
  draft: string | null;
  handled_by: string | null;
  source: "live" | "import";
}

export type TrustRule = "default" | "auto" | "review";

export type CriticScope = "personal_dm" | "dm" | "all";

export interface AssistantSettings {
  trust: Record<string, TrustRule>;
  rate_limit_per_hour: number;
  memory_enabled: boolean;
  memory2_enabled: boolean;
  voice_enabled: boolean;
  digest_enabled: boolean;
  digest_hour: number;
  critic_enabled: boolean;
  critic_scope: CriticScope;
  critic_daily_cap: number;
  critic_llm_calls_today: number;
  always_reply_enabled: boolean;
}

export interface Insights {
  days: number;
  total: number;
  by_status: Partial<Record<Status, number>>;
  by_topic: Record<string, number>;
  by_emotion: Record<string, number>;
  escalated_topics: Record<string, number>;
  agent_handled: number;
  human_handled: number;
  auto_rate: number | null;
  median_agent_ms: number | null;
  median_human_wait_s: number | null;
  by_hour: number[];
  by_weekday: Record<string, number>;
  edited_drafts: number;
  people: number;
}

export interface KnowledgeGap {
  question: string;
  count: number;
  example: string;
}

export type PostStatus = "draft" | "pending" | "scheduled" | "publishing" | "published" | "failed";

export interface Post {
  id: number;
  created_at: number;
  updated_at: number;
  brief: string;
  text: string;
  link: string | null;
  status: PostStatus;
  scheduled_at: number | null;
  published_at: number | null;
  fb_post_id: string | null;
  error: string | null;
  created_by: string | null;
}

export interface PostInput {
  text?: string;
  link?: string;
  brief?: string;
  scheduled_at?: number | null;
}

export interface Stats {
  total_24h: number;
  total_7d: number;
  by_status_24h: Partial<Record<Status, number>>;
  by_channel_24h: Partial<Record<Channel, number>>;
  by_platform_24h: Partial<Record<Platform, number>>;
  needs_attention: number;
  auto_handled_rate_24h: number | null;
  avg_latency_ms_24h: number | null;
  max_latency_ms_24h: number | null;
  hourly_24h: { hour_start: number; dm: number; comment: number }[];
  critic_24h: { checked: number; revised: number; escalated: number; catch_rate: number | null };
}

export interface AppSettings {
  mode: Mode;
  llm_provider: string;
  llm_model: string;
  retention_days: number;
  page_id: string;
}

export interface PageProfile {
  id: string; name: string; username?: string; link?: string; category?: string;
  about: string; description: string; phone: string; website: string; emails: string[];
  hours: Record<string, string>; address: string; followers?: number; likes?: number;
  picture?: string | null; cover?: string | null;
}

export interface PagePost {
  id: string; message: string; created_time: string; permalink_url?: string; picture?: string | null;
  type?: string; published: boolean; shares: number; comments: number; reactions: number;
  scheduled_for?: number | null;
}

export interface PageComment {
  id: string; message: string; created_time: string; from: { id?: string; name?: string };
  is_page: boolean; hidden: boolean; can_hide: boolean; can_remove: boolean; can_reply: boolean;
  likes: number; replies: number; parent_id?: string | null; permalink_url?: string;
}

export interface PageInsights {
  days: number; available: boolean; note: string | null; followers?: number; likes?: number;
  metrics: Record<string, { total: number; series: { date: string; value: number }[] }>;
}

export const pageImage = (url?: string | null) => (url ? `/api/page/image?url=${encodeURIComponent(url)}` : null);

export interface LegalDetails {
  operator_name: string; contact_email: string; country: string; updated_at?: number | null; ready: boolean;
}

export interface ReplyTiming {
  enabled: boolean;
  min_seconds: number;
  max_seconds: number;
  typing_cps: number;
  busy_chance: number;
  combine: boolean;
  sleep_enabled: boolean;
  sleep_start: string;
  sleep_end: string;
}

export type AIProviderId = "mistral" | "anthropic" | "openai";

export interface AIConfig {
  provider: AIProviderId;
  model: string;
  base_url: string;
  json_mode: boolean;
  source: "dashboard" | ".env";
  has_key: boolean;
  saved_keys: Record<AIProviderId, boolean>;
  providers: { id: AIProviderId; label: string; default_url: string; urls: { url: string; label: string }[] }[];
}

export interface MediaConfig {
  voice_enabled: boolean;
  image_enabled: boolean;
  transcribe_base_url: string;
  transcribe_model: string;
  has_transcribe_key: boolean;
  source: "dashboard" | ".env";
  chat_provider: AIProviderId;
  chat_model: string;
  mistral_available: boolean;
  using_mistral_key: boolean;
  vision_known: boolean;
}

export interface MediaDraft {
  voice_enabled: boolean;
  image_enabled: boolean;
  transcribe_base_url: string;
  transcribe_model: string;
  transcribe_api_key?: string | null;
}

export interface AIDraft {
  provider: AIProviderId;
  model: string;
  base_url?: string | null;
  json_mode: boolean;
  api_key?: string | null;
}

export interface Health {
  checked_at: number;
  token: {
    ok: boolean; type?: string; expires_at?: number | null; data_access_expires_at?: number | null;
    missing_scopes?: string[]; can_publish?: boolean; error?: string;
  };
  webhook: {
    ok: boolean; callback_url?: string; app_fields?: string[]; page_fields?: string[];
    missing_fields?: string[]; last_at?: number | null; last_items?: number | null;
    last_kinds?: string[]; error?: string;
  };
  llm: { provider: string; model: string; ok?: boolean };
}

export interface Decision {
  action: Action;
  reply: string;
  reason: string;
  topic: string;
  confidence: "high" | "medium" | "low";
  emotion: string;
  follow_up: boolean;
  latency_ms: number;
}

export interface TelegramStatus {
  configured: boolean;
  connected: boolean;
  bot_username: string | null;
  error: string | null;
}

export interface SecurityStatus {
  two_factor: boolean;
  recovery_codes_left: number;
}

export interface TwoFactorSetup {
  secret: string;
  otpauth_uri: string;
  qr_svg: string; // data: URI
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401 && path !== "/login") onUnauthorized();
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

/** Profile picture, proxied by the server (Meta's URLs expire and the CSP allows same-origin images only). */
export const avatarUrl = (contactId: number) => `/api/people/${contactId}/avatar`;

export const api = {
  me: () => request<{ user: string }>("GET", "/me"),
  login: (username: string, password: string, code?: string) =>
    request<{ user: string }>("POST", "/login", { username, password, ...(code ? { code } : {}) }),
  logout: () => request<{ ok: boolean }>("POST", "/logout"),

  events: (params: { status?: string; channel?: Channel | ""; platform?: Platform | ""; q?: string; before_id?: number; limit?: number } = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") qs.set(k, String(v));
    });
    return request<AgentEvent[]>("GET", `/events?${qs}`);
  },
  event: (id: number) =>
    request<{ event: AgentEvent; history: AgentEvent[]; contact: Contact | null }>("GET", `/events/${id}`),
  threads: (params: { q?: string; needs?: boolean } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.needs) qs.set("needs", "true");
    return request<Thread[]>("GET", `/threads?${qs}`);
  },
  thread: (platform: Platform, senderId: string) =>
    request<{ platform: Platform; sender_id: string; contact: Contact | null; events: AgentEvent[] }>(
      "GET", `/threads/${encodeURIComponent(platform)}/${encodeURIComponent(senderId)}`),
  approve: (id: number) => request<AgentEvent>("POST", `/events/${id}/approve`),
  reply: (id: number, text: string) => request<AgentEvent>("POST", `/events/${id}/reply`, { text }),
  hide: (id: number) => request<AgentEvent>("POST", `/events/${id}/hide`),
  resolve: (id: number) => request<AgentEvent>("POST", `/events/${id}/resolve`),
  hold: (id: number) => request<AgentEvent>("POST", `/events/${id}/hold`),
  timing: () => request<ReplyTiming>("GET", "/timing"),
  pageProfile: () => request<PageProfile>("GET", "/page/profile"),
  savePageProfile: (body: Partial<Pick<PageProfile, "about" | "description" | "phone" | "website" | "emails" | "hours">>) =>
    request<PageProfile>("PATCH", "/page/profile", body),
  pagePosts: (after?: string) => request<{ posts: PagePost[]; next: string | null }>("GET", `/page/posts${after ? `?after=${encodeURIComponent(after)}` : ""}`),
  pageScheduled: () => request<PagePost[]>("GET", "/page/scheduled"),
  editPagePost: (id: string, message: string) => request<{ id: string; message: string }>("PATCH", `/page/posts/${encodeURIComponent(id)}`, { message }),
  deletePagePost: (id: string) => request<{ ok: boolean }>("DELETE", `/page/posts/${encodeURIComponent(id)}`),
  postInsights: (id: string) => request<{ metrics: Record<string, unknown>; note: string | null }>("GET", `/page/posts/${encodeURIComponent(id)}/insights`),
  pageComments: (postId: string, after?: string) =>
    request<{ comments: PageComment[]; next: string | null }>("GET", `/page/posts/${encodeURIComponent(postId)}/comments${after ? `?after=${encodeURIComponent(after)}` : ""}`),
  replyComment: (id: string, message: string) => request<{ id: string }>("POST", `/page/comments/${encodeURIComponent(id)}/reply`, { message }),
  hideComment: (id: string, hidden: boolean) => request<{ ok: boolean }>("POST", `/page/comments/${encodeURIComponent(id)}/hidden`, { hidden }),
  deleteComment: (id: string) => request<{ ok: boolean }>("DELETE", `/page/comments/${encodeURIComponent(id)}`),
  pageInsights: (days = 28) => request<PageInsights>("GET", `/page/insights?days=${days}`),
  legal: () => request<LegalDetails>("GET", "/legal"),
  saveLegal: (body: Partial<LegalDetails>) => request<LegalDetails>("PUT", "/legal", body),
  saveTiming: (body: Partial<ReplyTiming>) => request<ReplyTiming>("PUT", "/timing", body),

  stats: () => request<Stats>("GET", "/stats"),
  followups: () => request<(AgentEvent & { contact: Contact | null })[]>("GET", "/followups"),
  shadow: () => request<Shadow>("GET", "/shadow"),
  shadowExport: () => request<ShadowExport>("GET", "/shadow/export"),
  proactive: () => request<Proactive>("GET", "/proactive"),
  refreshProactive: () => request<Proactive>("GET", "/proactive?refresh=true"),
  acceptProactive: (contactId: number, text: string) =>
    request<{ event: AgentEvent }>("POST", "/proactive/accept", { contact_id: contactId, text }),
  dismissProactive: (contactId: number, factId?: number | null) =>
    request<Proactive>("POST", "/proactive/dismiss", { contact_id: contactId, fact_id: factId ?? null }),
  settings: () => request<AppSettings>("GET", "/settings"),
  setMode: (mode: Mode) => request<AppSettings>("PUT", "/settings", { mode }),
  ai: () => request<AIConfig>("GET", "/ai"),
  saveAI: (body: AIDraft) => request<AIConfig>("PUT", "/ai", body),
  aiModels: (body: AIDraft) => request<{ models: string[] }>("POST", "/ai/models", body),
  testAI: (body: AIDraft) => request<{ ok: boolean; ms?: number; error?: string }>("POST", "/ai/test", body),
  forgetAIKey: (provider: AIProviderId) => request<AIConfig>("DELETE", `/ai/key/${provider}`),
  resetAI: () => request<AIConfig>("POST", "/ai/reset"),
  media: () => request<MediaConfig>("GET", "/media"),
  saveMedia: (body: MediaDraft) => request<MediaConfig>("PUT", "/media", body),
  forgetMediaKey: () => request<MediaConfig>("DELETE", "/media/key"),
  useMistralMedia: () => request<MediaConfig>("POST", "/media/preset/mistral"),
  testMedia: (kind: "vision" | "transcription") =>
    request<{ ok: boolean; ms?: number; error?: string; description?: string }>("POST", `/media/test/${kind}`),
  knowledge: () => request<{ content: string; updated_at: number | null }>("GET", "/knowledge"),
  saveKnowledge: (content: string) =>
    request<{ content: string; updated_at: number }>("PUT", "/knowledge", { content }),
  pretraining: () => request<{ content: string; updated_at: number | null }>("GET", "/pretraining"),
  savePretraining: (content: string) =>
    request<{ content: string; updated_at: number }>("PUT", "/pretraining", { content }),
  playground: (channel: Channel, text: string, opts: { useTraining?: boolean; history?: Turn[] } = {}) =>
    request<Decision>("POST", "/playground", {
      channel, text, platform: "facebook", use_voice: opts.useTraining ?? true, history: opts.history ?? [],
    }),
  training: () => request<Training>("GET", "/training"),
  saveTraining: (body: Partial<Training>) => request<Training>("PUT", "/training", body),

  plans: () => request<Plan[]>("GET", "/plans"),
  createPlan: (goal: string) => request<Plan>("POST", "/plans", { goal }),
  runPlanStep: (planId: number, stepId: number, text?: string) =>
    request<{ plan: Plan; step: PlanStep }>("POST", `/plans/${planId}/steps/${stepId}/run`, text ? { text } : {}),
  skipPlanStep: (planId: number, stepId: number) =>
    request<{ plan: Plan; step: PlanStep }>("POST", `/plans/${planId}/steps/${stepId}/skip`),
  cancelPlan: (planId: number) => request<{ plan: Plan }>("POST", `/plans/${planId}/cancel`),
  deletePlan: (planId: number) => request<{ ok: boolean }>("DELETE", `/plans/${planId}`),

  voice: () => request<VoiceStatus>("GET", "/voice"),
  saveVoice: (body: { enabled?: boolean; profile?: string }) => request<VoiceStatus>("PUT", "/voice", body),
  learnVoice: () => request<VoiceStatus>("POST", "/voice/learn"),
  voiceExamples: (limit = 30) => request<VoiceExample[]>("GET", `/voice/examples?limit=${limit}`),
  addVoiceExample: (body: { incoming: string; reply: string; draft?: string; channel?: Channel }) =>
    request<VoiceExample>("POST", "/voice/examples", body),
  importVoiceExamples: (text: string, channel: Channel = "dm") =>
    request<{ added: number; notes: string[] }>("POST", "/voice/examples/import", { text, channel }),
  deleteVoiceExample: (id: number) => request<{ ok: boolean }>("DELETE", `/voice/examples/${id}`),

  people: (params: { q?: string; tag?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.tag) qs.set("tag", params.tag);
    return request<Contact[]>("GET", `/people?${qs}`);
  },
  person: (id: number) => request<{ contact: Contact; facts: Fact[]; events: AgentEvent[] }>("GET", `/people/${id}`),
  updatePerson: (id: number, body: { name?: string; tags?: string[]; notes?: string; summary?: string; relationship?: string }) =>
    request<Contact>("PATCH", `/people/${id}`, body),
  refreshPerson: (id: number) => request<Contact>("POST", `/people/${id}/refresh`),
  pausePerson: (id: number, hours: number) => request<Contact>("POST", `/people/${id}/pause`, { hours }),
  resumePerson: (id: number) => request<Contact>("POST", `/people/${id}/resume`),
  forgetPerson: (id: number) => request<{ ok: boolean }>("DELETE", `/people/${id}`),
  forgetFact: (id: number, factId: number) => request<{ ok: boolean }>("DELETE", `/people/${id}/facts/${factId}`),
  updateFact: (id: number, factId: number, body: FactPatch) =>
    request<Fact>("PATCH", `/people/${id}/facts/${factId}`, body),
  dismissFact: (id: number, factId: number) =>
    request<Fact>("POST", `/people/${id}/facts/${factId}/dismiss`),
  exportPerson: (id: number) => request<unknown>("GET", `/people/${id}/export`),

  assistant: () => request<AssistantSettings>("GET", "/assistant"),
  saveAssistant: (body: Partial<AssistantSettings>) => request<AssistantSettings>("PUT", "/assistant", body),
  insights: (days = 7) => request<Insights>("GET", `/insights?days=${days}`),
  knowledgeSuggestions: () =>
    request<{ suggestions: KnowledgeGap[]; generated_at: number | null }>("GET", "/knowledge/suggestions"),
  refreshKnowledgeSuggestions: () =>
    request<{ suggestions: KnowledgeGap[]; generated_at: number | null }>("POST", "/knowledge/suggestions"),
  addKnowledge: (question: string, answer: string) =>
    request<{ content: string; updated_at: number }>("POST", "/knowledge/add", { question, answer }),

  posts: () => request<Post[]>("GET", "/posts"),
  generatePosts: (brief: string, count = 3) => request<{ drafts: string[] }>("POST", "/posts/generate", { brief, count }),
  createPost: (body: PostInput) => request<Post>("POST", "/posts", body),
  updatePost: (id: number, body: PostInput) => request<Post>("PATCH", `/posts/${id}`, body),
  submitPost: (id: number) => request<Post>("POST", `/posts/${id}/submit`),
  approvePost: (id: number) => request<Post>("POST", `/posts/${id}/approve`),
  unschedulePost: (id: number) => request<Post>("POST", `/posts/${id}/unschedule`),
  deletePost: (id: number) => request<{ ok: boolean }>("DELETE", `/posts/${id}`),

  security: () => request<SecurityStatus>("GET", "/security"),
  telegram: () => request<TelegramStatus>("GET", "/telegram"),
  telegramPair: () => request<{ link: string; expires_at: number }>("POST", "/telegram/pair"),
  telegramTest: () => request<{ ok: boolean }>("POST", "/telegram/test"),
  telegramDisconnect: () => request<TelegramStatus>("DELETE", "/telegram"),
  twoFactorSetup: () => request<TwoFactorSetup>("POST", "/security/2fa/setup"),
  twoFactorEnable: (code: string) => request<{ recovery_codes: string[] }>("POST", "/security/2fa/enable", { code }),
  twoFactorDisable: (code: string) => request<{ two_factor: boolean }>("POST", "/security/2fa/disable", { code }),
  newRecoveryCodes: (code: string) => request<{ recovery_codes: string[] }>("POST", "/security/recovery-codes", { code }),
  health: (refresh = false) => request<Health>("GET", `/health${refresh ? "?refresh=true" : ""}`),
};
