// Typed client for the dashboard API (same origin, session cookie).

export type Channel = "dm" | "comment";
export type Platform = "facebook" | "instagram";
export type Status =
  | "thinking" | "sent" | "hidden" | "ignored" | "escalated"
  | "draft" | "dry_run" | "error" | "resolved";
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
}

export interface AppSettings {
  mode: Mode;
  llm_provider: string;
  llm_model: string;
  retention_days: number;
  page_id: string;
}

export interface Health {
  checked_at: number;
  token: {
    ok: boolean; type?: string; expires_at?: number | null; data_access_expires_at?: number | null;
    missing_scopes?: string[]; error?: string;
  };
  webhook: { ok: boolean; callback_url?: string; app_fields?: string[]; page_fields?: string[]; error?: string };
  llm: { provider: string; model: string };
}

export interface Decision {
  action: Action;
  reply: string;
  reason: string;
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
  event: (id: number) => request<{ event: AgentEvent; history: AgentEvent[] }>("GET", `/events/${id}`),
  approve: (id: number) => request<AgentEvent>("POST", `/events/${id}/approve`),
  reply: (id: number, text: string) => request<AgentEvent>("POST", `/events/${id}/reply`, { text }),
  hide: (id: number) => request<AgentEvent>("POST", `/events/${id}/hide`),
  resolve: (id: number) => request<AgentEvent>("POST", `/events/${id}/resolve`),

  stats: () => request<Stats>("GET", "/stats"),
  settings: () => request<AppSettings>("GET", "/settings"),
  setMode: (mode: Mode) => request<AppSettings>("PUT", "/settings", { mode }),
  knowledge: () => request<{ content: string; updated_at: number | null }>("GET", "/knowledge"),
  saveKnowledge: (content: string) =>
    request<{ content: string; updated_at: number }>("PUT", "/knowledge", { content }),
  playground: (channel: Channel, text: string, platform: Platform = "facebook") =>
    request<Decision>("POST", "/playground", { channel, text, platform }),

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
