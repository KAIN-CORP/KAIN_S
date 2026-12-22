export type Role = "owner" | "reviewer";

export interface User {
  id: string;
  email: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface PipelineStats {
  total: number;
  by_status: Record<string, number>;
  pipeline: Record<string, number>;
}

// Money crosses the wire as a Decimal (number or string depending on encoder).
export type Money = string | number;

export interface SecretMetadata {
  provider: string;
  owner_agent: string;
  key_version: number;
  created_at: string;
  rotated_at: string | null;
}

export interface SecretValidation {
  valid: boolean;
  provider: string;
  capability: string;
  error: string | null;
}

export interface ProviderConfig {
  id: string;
  agent: string;
  capability: string;
  primary_provider: string;
  fallback_provider: string | null;
  model: string;
  options: Record<string, unknown>;
  updated_at: string;
}

export interface ProviderConfigInput {
  primary_provider: string;
  fallback_provider?: string | null;
  model?: string;
  options?: Record<string, unknown>;
}

export type ProviderCatalog = Record<string, string[]>;

export interface CostEntry {
  id: string;
  job_id: string | null;
  agent: string;
  provider: string;
  amount: Money;
  currency: string;
  description: string;
  created_at: string;
}

export interface CostSummary {
  items: CostEntry[];
  total_amount: Money;
  by_agent: Record<string, Money>;
}

export interface KillSwitchState {
  engaged: boolean;
  reason: string;
  updated_at: string | null;
}

export interface BudgetLimit {
  id: string;
  scope_type: "global" | "agent" | "channel";
  scope_id: string;
  daily_limit: Money;
  warn_ratio: number;
  hard_stop: boolean;
  is_active: boolean;
  updated_at: string;
}

export interface BudgetLimitInput {
  scope_type: string;
  scope_id: string;
  daily_limit: string;
  warn_ratio: number;
  hard_stop: boolean;
}

export interface BudgetStatus {
  scope_type: string | null;
  scope_id: string | null;
  spent: Money;
  limit: Money | null;
  ratio: number;
  level: "unlimited" | "ok" | "warning" | "exceeded";
  allowed: boolean;
}

export interface AlertEvent {
  id: string;
  code: string;
  severity: "info" | "warning" | "critical";
  message: string;
  details: Record<string, unknown>;
  created_at: string;
  delivered_at: string | null;
  acknowledged_at: string | null;
}

export interface Channel {
  id: string;
  name: string;
  niche: string;
  language: string;
  daily_quota: number;
  is_active: boolean;
  platform_targets: string[];
  created_at: string;
  updated_at: string;
}

export interface JobSummary {
  id: string;
  channel_id: string;
  brief_id: string | null;
  status: string;
  retry_count: number;
  idempotency_key: string;
  last_error: string | null;
  scheduled_for: string | null;
  created_at: string;
  updated_at: string;
}

export interface AuditEntry {
  id: string;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ChannelInput {
  name: string;
  niche: string;
  audience?: string;
  tone?: string;
  language?: string;
  daily_quota?: number;
}

export interface LibraryVideo {
  id: string;
  job_id: string;
  channel_id: string;
  format: "short" | "long";
  file_url: string;
  thumbnail_url: string;
  ai_disclosure: boolean;
  status: string;
  created_at: string;
}

// --- Tester service contracts ---------------------------------------------

export interface ReviewItem {
  id: string;
  job_id: string;
  reason: string;
  status: string;
  created_at: string;
  job_status: string;
  retry_count: number;
  video_id: string | null;
  video_title: string | null;
}

export interface ReviewDecision {
  job_id: string;
  job_status: string;
  review_status: string;
  manifest_key: string | null;
  notes: string;
}

// --- Analytics service contracts ------------------------------------------

export interface GroupMetrics {
  value: string;
  sample_size: number;
  avg_views: number;
  avg_watch_time_seconds: number;
  avg_ctr: number;
  avg_engagement_rate: number;
  score: number;
}

export interface ChannelInsights {
  kind: "channel_insights";
  schema_version: number;
  channel_id: string;
  generated_at: string;
  sample_size: number;
  ranked_topics: GroupMetrics[];
  ranked_hooks: GroupMetrics[];
  ranked_lengths: GroupMetrics[];
  ranked_publish_hours: GroupMetrics[];
  best_topic: string | null;
  best_hook: string | null;
  best_length: string | null;
  best_publish_hour: string | null;
  recommendations: string[];
}

export interface ConnectedAccount {
  id: string;
  channel_id: string | null;
  platform: "youtube" | "instagram";
  profile_ref: string;
  login_status: "logged_in" | "logged_out" | "expired" | "captcha" | "unknown";
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Idea {
  id: string;
  channel_id: string;
  topic: string;
  score: number;
  sources: Array<Record<string, unknown>>;
  status: "new" | "accepted" | "rejected" | "used";
  created_at: string;
  updated_at: string;
}

export interface DailyInstruction {
  id: string;
  channel_id: string | null;
  content: string;
  instruction_date: string;
  created_by: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface WeeklyReport {
  kind: "weekly_report";
  schema_version: number;
  generated_at: string;
  week_start: string;
  week_end: string;
  totals: {
    videos: number;
    views: number;
    watch_time_seconds: number;
    likes: number;
    comments: number;
    avg_ctr: number;
    avg_engagement_rate: number;
  };
  channels: Array<{
    channel_id: string;
    name: string;
    sample_size: number;
    views: number;
    avg_ctr: number;
    avg_engagement_rate: number;
  }>;
  top_videos: Array<{
    video_id: string;
    channel_id: string;
    platform: string;
    title: string;
    views: number;
    ctr: number;
    score: number;
  }>;
  best_hook: GroupMetrics | null;
  best_topic: GroupMetrics | null;
  best_length: GroupMetrics | null;
  best_publish_hour: GroupMetrics | null;
  recommendations: string[];
}
