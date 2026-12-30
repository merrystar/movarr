export interface TmdbRuleConfig {
  enabled: boolean;
  media_type: string; // "any" | "movie" | "tv"
  include_genres: string[];
  exclude_genres: string[];
  countries: string[];
  adult: string; // "exclude" | "any" | "only"
}

export interface CategoryRule {
  id: string;
  name: string;
  emoji: string;
  folder: string;
  tmdb_rule: TmdbRuleConfig;
  country_folder_format: string;
  use_country_folder?: boolean;
  write_plexmatch: boolean;
  wrap_single_files?: boolean;
  folder_mode?: 'keep' | 'rename' | 'wrap';
  rename_title_folder?: boolean;
  title_folder_template?: string;
  plex_sync_subfolders: boolean;
  arr_type: string;
  arr_countries: string[];
  auto_move: boolean;
  ai_criteria: string;
  tmdb_language?: string;
}

export interface NotificationProvider {
  id: string;
  type: string;
  name: string;
  enabled: boolean;
  notify_on_auto_move: boolean;
  notify_on_pending: boolean;
  notify_on_error: boolean;
  config: Record<string, string | number | boolean>;
}

export interface TitleParserOptionInfo {
  id: string;
  label: string;
  available: boolean;
  install_hint: string;
  can_install?: boolean;
  repo_url?: string;
}

export interface RuntimeDefaults {
  torrent_dir: string;
  media_dir: string;
  transmission_url: string;
  env_values?: Record<string, string>;
  default_adult_keywords?: string[];
  ui_languages?: Array<{ code: string; label: string }>;
  title_parsers?: TitleParserOptionInfo[];
}

export interface AIProviderConfig {
  id: string;
  provider: string;
  enabled: boolean;
  model: string;
  base_url: string;
  prompt_template: string;
}

export interface PlexTvSyncMapping {
  category_id: string;
  section_key: string;
  section_title: string;
}

export interface ArrCategoryRule {
  category_id: string;
  countries: string[];
}

export interface PlexLibraryInfo {
  key: string;
  title: string;
  type: string;
  locations: string[];
}

export interface ServiceIntegrationConfig {
  enabled: boolean;
  url: string;
  tv_sync_enabled?: boolean;
  tv_sync_mappings?: PlexTvSyncMapping[];
  auto_register_enabled?: boolean;
  rules?: ArrCategoryRule[];
  restrict_to_inbox?: boolean;
  inbox_root?: string;
}

export interface SettingsData {
  version: number;
  configured: boolean;
  general: {
    torrent_dir: string;
    media_dir: string;
    web_ui_public_url: string;
    move_backend: string;
    ignore_names: string[];
    ui_language: string;
    home_country: string;
    tmdb_enabled: boolean;
    imdb_enabled: boolean;
    metadata_provider_order: 'tmdb_first' | 'imdb_first';
    primary_downloader: 'transmission' | 'qbittorrent';
    tmdb_language: string;
    country_format: string;
    tmdb_auto_confidence: number;
    imdb_auto_confidence: number;
    scan_interval_sec: number;
    stable_scans_required: number;
    allow_unknown_token_fallback: boolean;
    split_mixed_packs: boolean;
    title_parser: string;
    title_parsers: string[];
    custom_title_parser: string;
  };
  integrations: {
    plex: ServiceIntegrationConfig;
    radarr: ServiceIntegrationConfig;
    sonarr: ServiceIntegrationConfig;
    transmission: ServiceIntegrationConfig;
    qbittorrent: ServiceIntegrationConfig;
  };
  ai: {
    enabled: boolean;
    auto_confidence: number;
    request_delay_sec: number;
    retry_delay_sec: number;
    max_retries: number;
    providers: AIProviderConfig[];
  };
  adult_guard: {
    enabled: boolean;
    skip_external_apis: boolean;
    auto_move: boolean;
    target_category: string;
    keywords: string[];
  };
  interactive_bots: {
    discord: { enabled: boolean; channel_id: string };
    telegram: { enabled: boolean; chat_id: string };
    slack: { enabled: boolean; channel_id: string };
    ntfy: { enabled: boolean; server_url: string; topic: string };
  };
  notifications: {
    providers: NotificationProvider[];
  };
  categories: CategoryRule[];
}

export interface SecretSummary {
  key: string;
  label: string;
  configured: boolean;
  source: 'webui' | 'env' | 'none';
  masked: string;
  value?: string;
}

export interface TrackedItem {
  id: string;
  name: string;
  status: string;
  category: string;
  suggested_id: string;
  suggested: string;
  locale: string;
  matched_title: string;
  tmdb_id: number | null;
  imdb_id?: string;
  dst_path?: string;
  reason: string;
  reason_code?: string;
  reason_params?: Record<string, unknown>;
  updated_at: number;
  can_classify: boolean;
  needs_reorganize?: boolean;
  reorganize_category_id?: string;
  incomplete_meta?: boolean;
  unmatched_meta?: boolean;
  can_edit_plexmatch?: boolean;
  can_view_contents?: boolean;
  is_dir?: boolean;
  has_custom_plexmatch?: boolean;
  can_restore_original_name?: boolean;
  split_with?: string[];
  original_name?: string;
  can_delete_from_disk?: boolean;
}

export interface DownloadBackendInfo {
  id: string;
  label: string;
  enabled: boolean;
}

export interface DownloadItem {
  id: string;
  backend: string;
  name: string;
  status: 'downloading' | 'retrieving_metadata' | 'paused' | 'queued' | 'checking' | 'moving' | 'seeding' | 'completed' | 'error' | string;
  progress: number;
  size_bytes: number;
  downloaded_bytes: number;
  download_speed: number;
  upload_speed: number;
  eta_sec: number;
  save_path: string;
  error_detail?: string;
  is_in_progress: boolean;
}

export type JobOptionValue = boolean | string[];

export interface SettingsRecommendation {
  id: 'reorganize_media' | 'refresh_metadata' | string;
  job_id: string;
  count: number;
  has_existing: boolean;
  categories: string[];
  category_ids: string[];
  dry_run_options: Record<string, JobOptionValue>;
}

export interface LogEntry {
  ts: string;
  level: string;
  logger: string;
  message: string;
}

export interface JobLogEntry {
  ts: string;
  level: string;
  message: string;
}

export interface JobProgress {
  current: number;
  total: number;
  percent: number;
  stage: string;
  detail: string;
}

export interface JobOptionFlag {
  key: string;
  label: string;
  type?: 'boolean' | 'categories';
  default?: JobOptionValue;
}

export interface JobScheduleConfig {
  enabled: boolean;
  cron: string;
  notify_policy: 'on_changes_or_error' | 'always' | 'on_error' | 'never';
  options: Record<string, JobOptionValue>;
}

export interface JobSnapshot {
  id: string;
  name: string;
  description: string;
  supports_dry_run: boolean;
  options?: JobOptionFlag[];
  schedule?: JobScheduleConfig;
  next_run_at?: string | null;
  trigger?: 'manual' | 'schedule';
  status: 'idle' | 'running' | 'completed' | 'cancelled' | 'failed';
  dry_run: boolean;
  started_at: string | null;
  finished_at: string | null;
  duration_sec: number | null;
  progress: JobProgress;
  metrics: Record<string, number>;
  summary: Record<string, unknown>;
  error: string | null;
  logs: JobLogEntry[];
  dry_run_cache?: { count: number; expires_in_sec: number } | null;
}

export interface SelectOption {
  value: string;
  label: string;
  badge?: string;
}

export interface GenreInfo {
  name: string;
  providers: Array<'tmdb' | 'imdb'>;
}

export const DEFAULT_GENRE_LIST: GenreInfo[] = [
  { name: 'Action', providers: ['tmdb', 'imdb'] },
  { name: 'Action & Adventure', providers: ['tmdb'] },
  { name: 'Adventure', providers: ['tmdb', 'imdb'] },
  { name: 'Animation', providers: ['tmdb', 'imdb'] },
  { name: 'Biography', providers: ['imdb'] },
  { name: 'Comedy', providers: ['tmdb', 'imdb'] },
  { name: 'Crime', providers: ['tmdb', 'imdb'] },
  { name: 'Documentary', providers: ['tmdb', 'imdb'] },
  { name: 'Drama', providers: ['tmdb', 'imdb'] },
  { name: 'Family', providers: ['tmdb', 'imdb'] },
  { name: 'Fantasy', providers: ['tmdb', 'imdb'] },
  { name: 'Film-Noir', providers: ['imdb'] },
  { name: 'Game-Show', providers: ['imdb'] },
  { name: 'History', providers: ['tmdb', 'imdb'] },
  { name: 'Horror', providers: ['tmdb', 'imdb'] },
  { name: 'Kids', providers: ['tmdb'] },
  { name: 'Music', providers: ['tmdb', 'imdb'] },
  { name: 'Musical', providers: ['imdb'] },
  { name: 'Mystery', providers: ['tmdb', 'imdb'] },
  { name: 'News', providers: ['tmdb', 'imdb'] },
  { name: 'Reality', providers: ['tmdb', 'imdb'] },
  { name: 'Romance', providers: ['tmdb', 'imdb'] },
  { name: 'Sci-Fi & Fantasy', providers: ['tmdb'] },
  { name: 'Science Fiction', providers: ['tmdb', 'imdb'] },
  { name: 'Short', providers: ['imdb'] },
  { name: 'Soap', providers: ['tmdb'] },
  { name: 'Sport', providers: ['imdb'] },
  { name: 'Talk', providers: ['tmdb', 'imdb'] },
  { name: 'Thriller', providers: ['tmdb', 'imdb'] },
  { name: 'War', providers: ['tmdb', 'imdb'] },
  { name: 'War & Politics', providers: ['tmdb'] },
  { name: 'Western', providers: ['tmdb', 'imdb'] },
];

export const DEFAULT_AI_PROMPT = `You are a media library classifier. Classify the media item into one of the configured categories.
Respond ONLY with a single JSON object with keys:
{"category": "<exact category name or Unknown>", "confidence": 0.0-1.0, "country": "<exact country choice>", "reason": "<short reason>"}

Categories:
{categories}

Countries:
{countries}`;

export const AI_PROVIDER_OPTIONS: SelectOption[] = [
  { value: 'jev', label: 'Jev (TypeSafe AI)' },
  { value: 'openai_decisions', label: 'OpenAI Decisions API' },
  { value: 'gemini_decisions', label: 'Gemini Decisions API' },
  { value: 'openai_compatible', label: 'OpenAI-Compatible (OpenAI / Ollama / OpenRouter)' },
  { value: 'anthropic', label: 'Anthropic Claude' },
];

export const AI_PROVIDER_HINTS: Record<string, string> = {
  jev: 'Default endpoint: https://api.typesafe.ai/v1/systemone (model: jev-latest).',
  openai_decisions: 'Uses OpenAI Decisions endpoint (/v1/decisions, default model: gpt-6-luna).',
  gemini_decisions: 'Uses Google Gemini Decisions endpoint (default model: gemini-decision-1).',
  openai_compatible: 'Works with OpenAI, OpenRouter, DeepSeek, Groq, or local Ollama endpoints.',
  anthropic: 'Uses Anthropic Claude Messages API (default model: claude-3-5-haiku-latest).',
};

export interface NotifFieldSchema {
  key: string;
  label: string;
  placeholder?: string;
  secret?: boolean;
  type?: 'text' | 'number';
}

export interface NotifSchema {
  label: string;
  defaults: Record<string, string | number>;
  fields: NotifFieldSchema[];
}

export const NOTIF_SCHEMAS: Record<string, NotifSchema> = {
  bark: {
    label: 'Bark (iOS)',
    defaults: { server_url: 'https://api.day.app', device_key: '', group: 'Movarr', sound: '' },
    fields: [
      { key: 'server_url', label: 'Server URL', placeholder: 'e.g. https://api.day.app' },
      { key: 'device_key', label: 'Device Key', secret: true, placeholder: 'Your Bark device key' },
      { key: 'group', label: 'Group (optional)', placeholder: 'e.g. Movarr' },
      { key: 'sound', label: 'Sound (optional)', placeholder: 'e.g. minuet' },
    ],
  },
  discord_webhook: {
    label: 'Discord Webhook',
    defaults: { webhook_url: '' },
    fields: [
      { key: 'webhook_url', label: 'Webhook URL', secret: true, placeholder: 'https://discord.com/api/webhooks/...' },
    ],
  },
  telegram: {
    label: 'Telegram Bot',
    defaults: { bot_token: '', chat_id: '' },
    fields: [
      { key: 'bot_token', label: 'Bot Token', secret: true, placeholder: '123456:ABC-DEF...' },
      { key: 'chat_id', label: 'Chat ID', placeholder: 'e.g. 123456789 or -100...' },
    ],
  },
  ntfy: {
    label: 'ntfy',
    defaults: { server_url: 'https://ntfy.sh', topic: '', token: '' },
    fields: [
      { key: 'server_url', label: 'Server URL', placeholder: 'e.g. https://ntfy.sh' },
      { key: 'topic', label: 'Topic', placeholder: 'my-movarr-alerts' },
      { key: 'token', label: 'Access Token (optional)', secret: true, placeholder: 'tk_...' },
    ],
  },
  gotify: {
    label: 'Gotify',
    defaults: { server_url: '', app_token: '', priority: 5 },
    fields: [
      { key: 'server_url', label: 'Server URL', placeholder: 'https://gotify.example.com' },
      { key: 'app_token', label: 'App Token', secret: true, placeholder: 'Gotify app token' },
      { key: 'priority', label: 'Priority (0-10)', type: 'number', placeholder: 'e.g. 5' },
    ],
  },
  pushover: {
    label: 'Pushover',
    defaults: { user_key: '', app_token: '' },
    fields: [
      { key: 'user_key', label: 'User Key', secret: true, placeholder: 'Pushover user key' },
      { key: 'app_token', label: 'App API Token', secret: true, placeholder: 'Pushover app token' },
    ],
  },
  slack: {
    label: 'Slack Webhook',
    defaults: { webhook_url: '' },
    fields: [
      { key: 'webhook_url', label: 'Webhook URL', secret: true, placeholder: 'https://hooks.slack.com/services/...' },
    ],
  },
};
