"""Pydantic Request, Response, and Literal schemas for Movarr's FastAPI OpenAPI documentation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

try:
    from pydantic import ConfigDict
except ImportError:  # pragma: no cover - lightweight unit-test stub fallback
    def ConfigDict(**kwargs: Any) -> dict[str, Any]:  # type: ignore[misc]
        return kwargs

# --- Shared Literal Enums (rendered as dropdowns in Swagger UI) ---

ItemStatusFilter = Literal["all", "pending", "moved", "ignored", "skipped", "existing_skipped"]
ItemActionType = Literal["move", "reclassify", "reorganize", "undo", "ignore", "restore_original_name"]
BulkItemActionType = Literal["move", "move_suggested", "reclassify", "undo", "ignore", "restore_original_name", "delete_records"]
DownloadActionType = Literal["pause", "resume", "remove"]
JobNotifyPolicy = Literal["on_changes_or_error", "always", "on_error", "never"]
IntegrationServiceName = Literal[
    "plex",
    "radarr",
    "sonarr",
    "transmission",
    "qbittorrent",
    "tmdb",
    "imdb",
]
InstallableTitleParserId = Literal["guessit", "aniparse", "anitopy", "ptt", "ptn"]
AIProviderName = Literal[
    "jev",
    "openai_decisions",
    "gemini_decisions",
    "openai_compatible",
    "anthropic",
]
DownloaderBackendName = Literal["transmission", "qbittorrent"]
InteractiveBotId = Literal["discord", "telegram", "slack", "ntfy"]
JobIdName = Literal[
    "scan_inbox",
    "process_existing_inbox",
    "import_existing_media",
    "refresh_metadata",
    "reorganize_media",
    "sync_plex",
    "sync_arr",
    "sync_plexmatch",
    "sync_repair",
]


# --- Common Error & Generic Responses ---


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="Human-readable error message.")


class OkResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool = Field(True, description="Whether the operation succeeded.")
    detail: str | None = Field(None, description="Optional summary or status detail.")


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Invalid request or operation failed"},
    401: {"model": ErrorResponse, "description": "Authentication required or invalid credentials"},
    404: {"model": ErrorResponse, "description": "Requested resource not found"},
    409: {"model": ErrorResponse, "description": "Conflict (e.g. job already running)"},
}


# --- Auth Schemas ---


class AuthSetupRequest(BaseModel):
    username: str = Field(..., min_length=2, description="Admin username.")
    password: str = Field(..., min_length=4, description="Admin password.")
    home_country: str = Field("United States", description="Default home country for folder organization.")
    tmdb_language: str = Field("", description="Preferred TMDB metadata language (e.g. en-US, ko-KR).")
    ui_language: str = Field("", description="Preferred WebUI language (e.g. en, ko).")


class AuthLoginRequest(BaseModel):
    username: str = Field(..., description="Account username.")
    password: str = Field(..., description="Account password.")


class AuthAccountUpdateRequest(BaseModel):
    current_password: str = Field(..., description="Current password for verification.")
    username: str = Field("", description="Optional new username.")
    new_password: str = Field("", description="Optional new password.")


class AuthStatusResponse(BaseModel):
    setup_required: bool = Field(..., description="True when initial admin account setup has not been completed.")
    authenticated: bool = Field(..., description="True when the current session cookie is valid.")
    username: str = Field("", description="Logged-in username (empty if unauthenticated).")


class AuthUserResponse(BaseModel):
    ok: bool = Field(True)
    username: str = Field(..., description="Active account username.")


# --- Settings & Credentials Schemas ---


class SettingsPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    general: dict[str, Any] = Field(default_factory=dict, description="General application settings.")
    categories: list[dict[str, Any]] = Field(default_factory=list, description="Dynamic media category rules.")
    integrations: dict[str, Any] = Field(default_factory=dict, description="External service integrations.")
    notifications: dict[str, Any] = Field(default_factory=dict, description="One-way notification channels.")
    ai: dict[str, Any] = Field(default_factory=dict, description="AI decision provider chain configuration.")
    adult_guard: dict[str, Any] = Field(default_factory=dict, description="Adult keyword guard rules.")


class SecretsUpdateRequest(BaseModel):
    values: dict[str, str] = Field(default_factory=dict, description="Secret key/value pairs to set or update.")
    clear: list[str] = Field(default_factory=list, description="Secret key names to clear.")


class SecretsResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool | None = Field(None)
    secrets: list[dict[str, Any]] = Field(..., description="Masked credential presence summary list.")


# --- Reference & Classifier Schemas ---


class CountriesResponse(BaseModel):
    countries: list[Any] = Field(..., description="Supported countries and ISO codes.")


class LanguagesResponse(BaseModel):
    languages: list[Any] = Field(..., description="Supported TMDB / UI languages.")


class GenresResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    genres: list[Any] = Field(..., description="Combined TMDB / IMDb genre catalog.")


class PlexLibrariesResponse(BaseModel):
    libraries: list[dict[str, Any]] = Field(..., description="Plex library sections discovered from server.")


class PlexPinCreateResponse(BaseModel):
    ok: bool = Field(True)
    pin_id: int = Field(..., description="Plex OAuth PIN ID.")
    code: str = Field(..., description="Plex OAuth PIN code.")
    client_id: str = Field(..., description="Client identifier used for this PIN session.")
    auth_url: str = Field(..., description="Plex login URL for the user to approve.")


class PlexPinStatusResponse(BaseModel):
    status: str = Field(..., description="waiting, authorized, or expired.")
    token: str | None = Field(None, description="Issued X-Plex-Token once authorized.")


class TitleParserValidateRequest(BaseModel):
    path: str | None = Field(None, description="Optional filesystem path to a custom Python title parser module.")


class TitleParserValidateResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool = Field(..., description="True if the custom title parser module is valid.")
    error: str | None = Field(None, description="Validation error message, if any.")
    hooks: list[str] = Field(default_factory=list, description="Discovered hook functions.")
    sample_queries: list[str] = Field(default_factory=list, description="Sample parsed title queries.")


class TitleParserCompareRequest(BaseModel):
    filename: str = Field(..., description="Sample media filename or folder name to test across all installed title parsers.")
    custom_path: str = Field(default="", description="Optional custom title parser module path to include in comparison.")


class TitleParserCompareResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    filename: str = Field(..., description="Input sample filename.")
    results: list[dict[str, Any]] = Field(..., description="Per-parser title/year/TV extraction results.")


class TitleParserInstallResponse(BaseModel):
    ok: bool = Field(True)
    detail: str = Field(..., description="Installation result summary.")
    title_parsers: list[dict[str, Any]] = Field(..., description="Updated title parser availability list.")


class IntegrationTestRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str | None = Field(None, description="Optional unsaved URL override to test.")
    api_key: str | None = Field(None, description="Optional unsaved API key/token override to test.")
    read_token: str | None = Field(None, description="Optional unsaved TMDB Read Access Token override to test.")


class AIModelsResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    provider: str = Field(..., description="Queried AI provider ID.")
    models: list[Any] = Field(default_factory=list, description="Available model identifiers.")


# --- System & Status Schemas ---


class AboutResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    app: str | None = Field(None, description="Application name.")
    version: str = Field(..., description="Installed Movarr version.")
    latest_version: str | None = Field(None, description="Latest GitHub release version, if checked.")
    update_available: bool = Field(False, description="True when a newer release is available.")
    in_docker: bool = Field(False, description="True when running inside a Docker container.")


class SystemStatusResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool | None = Field(None)
    integrations: dict[str, Any] = Field(default_factory=dict, description="Live health status per integration.")


# --- Tracked Items Schemas ---


class ItemActionRequest(BaseModel):
    action: ItemActionType = Field(..., description="Action to execute on the tracked item.")
    category_id: str = Field("", description="Target category ID (required when action='move').")


class BulkItemActionRequest(BaseModel):
    item_ids: list[str] = Field(..., min_length=1, description="List of tracked item IDs.")
    action: BulkItemActionType = Field(..., description="Bulk action to apply to all selected items.")
    category_id: str = Field("", description="Target category ID (required when action='move').")


class TrackedItemModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(..., description="Stable short hash identifier.")
    name: str = Field(..., description="Original Inbox filename or folder name.")
    status: str = Field(..., description="Item state: pending, moved, ignored, skipped, or existing_skipped.")
    category: str | None = Field(None, description="Assigned or destination category path.")
    dst_path: str | None = Field(None, description="Full destination path on disk (when moved).")
    matched_title: str | None = Field(None, description="Matched metadata title.")
    tmdb_id: int | None = Field(None, description="Matched TMDB ID.")
    imdb_id: str | None = Field(None, description="Matched IMDb ID.")


class ItemsListResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    items: list[TrackedItemModel] = Field(default_factory=list, description="Tracked media items matching filter.")
    counts: dict[str, int] = Field(default_factory=dict, description="Item counts grouped by status.")


class BulkActionItemResult(BaseModel):
    id: str = Field(..., description="Tracked item ID.")
    ok: bool = Field(..., description="Whether this item succeeded.")
    detail: str = Field("", description="Result or error message.")


class BulkActionResponse(BaseModel):
    ok: bool = Field(..., description="True when all items succeeded.")
    succeeded: int = Field(..., description="Number of items processed successfully.")
    failed: int = Field(..., description="Number of items that failed.")
    results: list[BulkActionItemResult] = Field(default_factory=list, description="Per-item execution results.")


# --- Downloads Schemas ---


class DownloadActionRequest(BaseModel):
    action: DownloadActionType = Field(..., description="Action: 'pause', 'resume', or 'remove'.")
    delete_files: bool = Field(False, description="Also delete local downloaded files when action='remove'.")


class DownloadItemModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(..., description="Downloader-specific torrent ID or hash.")
    backend: str = Field(..., description="Downloader backend ('transmission' or 'qbittorrent').")
    name: str = Field(..., description="Torrent display name.")
    state: str | None = Field(None, description="Normalized state: downloading, seeding, paused, checking, error.")
    status: str | None = Field(None, description="Optional legacy status alias.")
    progress: float = Field(0.0, description="Download completion ratio (0.0 to 1.0).")


class DownloadsListResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool | None = Field(None, description="Whether any download client is enabled.")
    items: list[DownloadItemModel] = Field(default_factory=list, description="Active downloads across enabled clients.")
    backends: Any = Field(default_factory=list, description="Connected downloader backend status.")


class DownloadActionResponse(BaseModel):
    ok: bool = Field(True)
    action: DownloadActionType = Field(..., description="Executed download action.")
    backend: str = Field(..., description="Downloader backend.")
    id: str = Field(..., description="Target download item ID.")


# --- Notifications Schemas ---


class NotificationTestRequest(BaseModel):
    provider: dict[str, Any] = Field(..., description="Notification provider configuration object.")


class InteractiveBotTestRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    bot_token: str | None = Field(None, description="Optional unsaved Bot Token override (Discord / Telegram / Slack).")
    app_token: str | None = Field(None, description="Optional unsaved Slack App-Level Token override (xapp-...).")
    token: str | None = Field(None, description="Optional unsaved ntfy access token override.")
    channel_id: str | None = Field(None, description="Optional unsaved Channel ID override (Discord / Slack).")
    chat_id: str | None = Field(None, description="Optional unsaved Telegram Chat ID override.")
    server_url: str | None = Field(None, description="Optional unsaved ntfy Server URL override.")
    topic: str | None = Field(None, description="Optional unsaved ntfy topic override.")


class InteractiveBotTestResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool = Field(True)
    detail: str | None = Field(None)
    test_token: str | None = Field(None, description="Single-use 60s token to poll round-trip button confirmation.")
    expires_at: float | None = Field(None, description="Unix timestamp when test_token expires.")


class InteractiveBotTestStatusResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str = Field(..., description="waiting, confirmed, expired, or unknown.")
    remaining_sec: int = Field(0, description="Seconds remaining before test expiration.")
    edited: bool = Field(False, description="True if the original bot message was edited upon confirmation.")
    expires_at: float | None = Field(None)


class TelegramDetectChatIdRequest(BaseModel):
    bot_token: str | None = Field(None, description="Optional unsaved Telegram Bot Token override.")


class TelegramDetectChatIdResponse(BaseModel):
    ok: bool = Field(True)
    chat_id: str = Field(..., description="Auto-detected Telegram Chat ID.")
    detail: str = Field("", description="Human-readable detection summary.")


# --- Maintenance Jobs Schemas ---


class JobRunRequest(BaseModel):
    dry_run: bool = Field(
        False,
        description="Preview planned changes without modifying files, .movarr.json, or DB records (when supported by the job).",
    )
    options: dict[str, bool | list[str]] = Field(
        default_factory=dict,
        description="Optional per-job options (booleans or string lists such as category_ids).",
    )


class JobScheduleRequest(BaseModel):
    enabled: bool = Field(False, description="Enable or disable scheduled cron execution for this job.")
    cron: str = Field("0 3 * * *", description="Standard 5-field cron expression in server local time.")
    notify_policy: JobNotifyPolicy = Field(
        "on_changes_or_error",
        description="Notification policy for scheduled runs.",
    )
    options: dict[str, bool | list[str]] = Field(
        default_factory=dict,
        description="Job options used for scheduled runs.",
    )


class JobSnapshotModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(..., description="Unique job identifier.")
    name: str = Field(..., description="Human-readable job name.")
    description: str = Field("", description="What the job does.")
    status: str = Field(..., description="Current state: idle, running, completed, cancelled, or failed.")
    dry_run: bool = Field(False, description="Whether the last/current run is a dry run.")
    supports_dry_run: bool = Field(True, description="Whether this job supports dry_run preview.")
    metrics: dict[str, int] = Field(default_factory=dict, description="Live or final numeric counters.")
    summary: dict[str, Any] = Field(default_factory=dict, description="Structured final result lists.")
    logs: list[dict[str, str]] = Field(default_factory=list, description="Recent structured log entries.")


class JobsListResponse(BaseModel):
    jobs: list[JobSnapshotModel] = Field(default_factory=list, description="Registered maintenance jobs and their snapshots.")


class JobActionResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool = Field(True)
    detail: str | None = Field(None)
    job: JobSnapshotModel | None = Field(None, description="Updated job snapshot.")


# --- Logs Schemas ---


class LogEntryModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    ts: str = Field(..., description="ISO-8601 timestamp.")
    level: str = Field(..., description="Log level (INFO, WARNING, ERROR, etc.).")
    message: str = Field(..., description="Log message text.")


class LogsResponse(BaseModel):
    logs: list[LogEntryModel] = Field(default_factory=list, description="Recent application log entries.")
