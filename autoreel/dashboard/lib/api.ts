import type {
  AlertEvent,
  AuditEntry,
  BudgetLimit,
  BudgetLimitInput,
  Channel,
  ChannelInput,
  ChannelInsights,
  ConnectedAccount,
  CostSummary,
  DailyInstruction,
  Idea,
  JobSummary,
  KillSwitchState,
  LibraryVideo,
  LoginResponse,
  PipelineStats,
  ProviderCatalog,
  ProviderConfig,
  ProviderConfigInput,
  ReviewDecision,
  ReviewItem,
  SecretMetadata,
  SecretValidation,
  User,
  WeeklyReport,
} from "@/lib/types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "autoreel.token";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  const token = auth ? getToken() : null;
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });

  if (!response.ok) {
    if (response.status === 401 && auth) clearToken();
    const body = await response.json().catch(() => null);
    const detail =
      typeof body?.detail === "string"
        ? body.detail
        : (body?.detail?.message ?? response.statusText);
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function login(email: string, password: string): Promise<LoginResponse> {
  return request<LoginResponse>(
    "/api/v1/auth/login",
    { method: "POST", body: JSON.stringify({ email, password }) },
    false,
  );
}

export function fetchMe(): Promise<User> {
  return request<User>("/api/v1/auth/me");
}

export function fetchPipelineStats(): Promise<PipelineStats> {
  return request<PipelineStats>("/api/v1/jobs/stats");
}

// ---------------------------------------------------------------------------
// P2: provider routing, secrets vault, costs
// ---------------------------------------------------------------------------

export function fetchProviderCatalog(): Promise<ProviderCatalog> {
  return request<ProviderCatalog>("/api/v1/providers");
}

export function fetchProviderConfigs(): Promise<ProviderConfig[]> {
  return request<ProviderConfig[]>("/api/v1/providers/configs");
}

export function saveProviderConfig(
  agent: string,
  capability: string,
  input: ProviderConfigInput,
): Promise<ProviderConfig> {
  return request<ProviderConfig>(
    `/api/v1/providers/configs/${encodeURIComponent(agent)}/${encodeURIComponent(capability)}`,
    { method: "PUT", body: JSON.stringify(input) },
  );
}

export function fetchSecrets(): Promise<SecretMetadata[]> {
  return request<SecretMetadata[]>("/api/v1/secrets");
}

export function saveSecret(
  provider: string,
  ownerAgent: string,
  apiKey: string,
): Promise<SecretMetadata> {
  return request<SecretMetadata>(
    `/api/v1/secrets/${encodeURIComponent(provider)}/${encodeURIComponent(ownerAgent)}`,
    { method: "PUT", body: JSON.stringify({ api_key: apiKey }) },
  );
}

export function deleteSecret(provider: string, ownerAgent: string): Promise<void> {
  return request<void>(
    `/api/v1/secrets/${encodeURIComponent(provider)}/${encodeURIComponent(ownerAgent)}`,
    { method: "DELETE" },
  );
}

export function validateSecret(
  provider: string,
  ownerAgent: string,
  capability: string,
): Promise<SecretValidation> {
  return request<SecretValidation>(
    `/api/v1/secrets/${encodeURIComponent(provider)}/${encodeURIComponent(ownerAgent)}/validate?capability=${encodeURIComponent(capability)}`,
    { method: "POST" },
  );
}

export function fetchCosts(params: { agent?: string; limit?: number } = {}): Promise<CostSummary> {
  const search = new URLSearchParams();
  if (params.agent) search.set("agent", params.agent);
  if (params.limit) search.set("limit", String(params.limit));
  const query = search.toString();
  return request<CostSummary>(`/api/v1/costs${query ? `?${query}` : ""}`);
}

// ---------------------------------------------------------------------------
// P6: control plane, budgets, alerts, channels, jobs/audit
// ---------------------------------------------------------------------------

export function fetchKillSwitch(): Promise<KillSwitchState> {
  return request<KillSwitchState>("/api/v1/settings/kill-switch");
}

export function setKillSwitch(engaged: boolean, reason: string): Promise<KillSwitchState> {
  return request<KillSwitchState>("/api/v1/settings/kill-switch", {
    method: "PUT",
    body: JSON.stringify({ engaged, reason }),
  });
}

export function fetchBudgetLimits(): Promise<BudgetLimit[]> {
  return request<BudgetLimit[]>("/api/v1/budgets");
}

export function saveBudgetLimit(input: BudgetLimitInput): Promise<BudgetLimit> {
  return request<BudgetLimit>("/api/v1/budgets", {
    method: "PUT",
    body: JSON.stringify(input),
  });
}

export function deleteBudgetLimit(scopeType: string, scopeId: string): Promise<void> {
  return request<void>(
    `/api/v1/budgets/${encodeURIComponent(scopeType)}/${encodeURIComponent(scopeId)}`,
    { method: "DELETE" },
  );
}

export function fetchAlerts(unacknowledgedOnly = false): Promise<AlertEvent[]> {
  return request<AlertEvent[]>(
    `/api/v1/alerts${unacknowledgedOnly ? "?unacknowledged_only=true" : ""}`,
  );
}

export function acknowledgeAlert(id: string): Promise<AlertEvent> {
  return request<AlertEvent>(`/api/v1/alerts/${encodeURIComponent(id)}/acknowledge`, {
    method: "POST",
  });
}

export function fetchChannels(): Promise<Channel[]> {
  return request<Channel[]>("/api/v1/channels");
}

export function updateChannel(
  id: string,
  updates: Partial<Pick<Channel, "is_active" | "daily_quota" | "name" | "niche">>,
): Promise<Channel> {
  return request<Channel>(`/api/v1/channels/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(updates),
  });
}

export function fetchJobs(status?: string): Promise<JobSummary[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return request<JobSummary[]>(`/api/v1/jobs${query}`);
}

export function fetchJobAudit(jobId: string): Promise<AuditEntry[]> {
  return request<AuditEntry[]>(`/api/v1/jobs/${encodeURIComponent(jobId)}/audit`);
}

export function createChannel(input: ChannelInput): Promise<Channel> {
  return request<Channel>("/api/v1/channels", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function fetchLibrary(params: { channel_id?: string; limit?: number } = {}): Promise<LibraryVideo[]> {
  const search = new URLSearchParams();
  if (params.channel_id) search.set("channel_id", params.channel_id);
  if (params.limit) search.set("limit", String(params.limit));
  const query = search.toString();
  return request<LibraryVideo[]>(`/api/v1/library${query ? `?${query}` : ""}`);
}

export function fetchLogs(
  params: { action?: string; entity_type?: string; limit?: number } = {},
): Promise<AuditEntry[]> {
  const search = new URLSearchParams();
  if (params.action) search.set("action", params.action);
  if (params.entity_type) search.set("entity_type", params.entity_type);
  if (params.limit) search.set("limit", String(params.limit));
  const query = search.toString();
  return request<AuditEntry[]>(`/api/v1/logs${query ? `?${query}` : ""}`);
}

// ---------------------------------------------------------------------------
// Agent services (called directly in dev; put them behind an authenticated
// gateway before exposing them publicly).
// ---------------------------------------------------------------------------

export const TESTER_API_URL =
  process.env.NEXT_PUBLIC_TESTER_API_URL ?? "http://localhost:8001";
export const ANALYTICS_API_URL =
  process.env.NEXT_PUBLIC_ANALYTICS_API_URL ?? "http://localhost:8004";

async function serviceRequest<T>(
  baseUrl: string,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  // Agent APIs require the same bearer token as the orchestrator when
  // REQUIRE_SERVICE_AUTH is enabled (Compose does).
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${baseUrl}${path}`, { ...init, headers, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail =
      typeof body?.detail === "string" ? body.detail : response.statusText;
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function fetchReviewQueue(): Promise<ReviewItem[]> {
  return serviceRequest<ReviewItem[]>(TESTER_API_URL, "/api/v1/review");
}

export function decideReview(
  jobId: string,
  decision: "approve" | "reject",
  notes: string,
): Promise<ReviewDecision> {
  return serviceRequest<ReviewDecision>(
    TESTER_API_URL,
    `/api/v1/review/${encodeURIComponent(jobId)}/decision`,
    { method: "POST", body: JSON.stringify({ decision, notes }) },
  );
}

export function fetchWeeklyReport(): Promise<WeeklyReport> {
  return serviceRequest<WeeklyReport>(ANALYTICS_API_URL, "/api/v1/analytics/weekly-report");
}

export function fetchChannelInsights(channelId: string): Promise<ChannelInsights> {
  return serviceRequest<ChannelInsights>(
    ANALYTICS_API_URL,
    `/api/v1/analytics/channels/${encodeURIComponent(channelId)}/insights`,
  );
}

export function runAnalyticsCollection(): Promise<Record<string, unknown>> {
  return serviceRequest<Record<string, unknown>>(
    ANALYTICS_API_URL,
    "/api/v1/analytics/collect?sync=true",
    { method: "POST" },
  );
}

// ---------------------------------------------------------------------------
// Accounts, ideas and daily instructions
// ---------------------------------------------------------------------------

export function fetchAccounts(): Promise<ConnectedAccount[]> {
  return request<ConnectedAccount[]>("/api/v1/accounts");
}

export function createAccount(input: {
  platform: string;
  profile_ref: string;
  channel_id?: string | null;
}): Promise<ConnectedAccount> {
  return request<ConnectedAccount>("/api/v1/accounts", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function updateAccount(
  id: string,
  updates: { login_status?: string; channel_id?: string | null; profile_ref?: string },
): Promise<ConnectedAccount> {
  return request<ConnectedAccount>(`/api/v1/accounts/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(updates),
  });
}

export function deleteAccount(id: string): Promise<void> {
  return request<void>(`/api/v1/accounts/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function fetchIdeas(params: { channel_id?: string; status?: string } = {}): Promise<Idea[]> {
  const search = new URLSearchParams();
  if (params.channel_id) search.set("channel_id", params.channel_id);
  if (params.status) search.set("status", params.status);
  const query = search.toString();
  return request<Idea[]>(`/api/v1/ideas${query ? `?${query}` : ""}`);
}

export function updateIdea(id: string, status: string): Promise<Idea> {
  return request<Idea>(`/api/v1/ideas/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

export function forceMakeIdea(id: string): Promise<JobSummary> {
  return request<JobSummary>(`/api/v1/ideas/${encodeURIComponent(id)}/job`, {
    method: "POST",
  });
}

export function fetchInstructions(onDate?: string): Promise<DailyInstruction[]> {
  const query = onDate ? `?date=${encodeURIComponent(onDate)}` : "";
  return request<DailyInstruction[]>(`/api/v1/instructions${query}`);
}

export function createInstruction(input: {
  content: string;
  channel_id?: string | null;
  instruction_date?: string;
}): Promise<DailyInstruction> {
  return request<DailyInstruction>("/api/v1/instructions", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function deleteInstruction(id: string): Promise<void> {
  return request<void>(`/api/v1/instructions/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}
