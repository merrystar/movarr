"""FastAPI REST API, auto-generated Swagger UI (/api/docs), SSE live logs, and Svelte SPA serving."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import replace as dc_replace
from datetime import datetime
import base64
import json
import logging
import os
import platform
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ..core.i18n import t
from .schemas import (
    AIModelsResponse,
    AIProviderName,
    AboutResponse,
    AuthAccountUpdateRequest,
    AuthLoginRequest,
    AuthSetupRequest,
    AuthStatusResponse,
    AuthUserResponse,
    BulkActionResponse,
    BulkItemActionRequest,
    CountriesResponse,
    DownloadActionRequest,
    DownloadActionResponse,
    DownloaderBackendName,
    DownloadsListResponse,
    ERROR_RESPONSES,
    GenresResponse,
    InstallableTitleParserId,
    IntegrationServiceName,
    IntegrationTestRequest,
    InteractiveBotId,
    InteractiveBotTestRequest,
    InteractiveBotTestResponse,
    InteractiveBotTestStatusResponse,
    TelegramDetectChatIdRequest,
    TelegramDetectChatIdResponse,
    ItemActionRequest,
    ItemStatusFilter,
    ItemsListResponse,
    JobActionResponse,
    JobIdName,
    JobRunRequest,
    JobScheduleRequest,
    JobSnapshotModel,
    JobsListResponse,
    LanguagesResponse,
    LogsResponse,
    NotificationTestRequest,
    OkResponse,
    PlexLibrariesResponse,
    PlexPinCreateResponse,
    PlexPinStatusResponse,
    SecretsResponse,
    SecretsUpdateRequest,
    SettingsPayload,
    SystemStatusResponse,
    TitleParserCompareRequest,
    TitleParserCompareResponse,
    TitleParserInstallResponse,
    TitleParserValidateRequest,
    TitleParserValidateResponse,
)

from ..bots import InteractiveBotHub
from ..classifiers import AIDecisionRouter, TMDBClient
from ..core.auth import ACTION_TOKEN_HEADER, SESSION_COOKIE_NAME, SESSION_TTL_SEC, AuthStore
from ..core.i18n import normalize_ui_language
from ..core.media_meta import (
    cleanup_meta_for_record,
    compute_expected_dst,
    get_source_original_name,
    invalidate_meta_cache,
    is_meta_incomplete,
    is_meta_unmatched,
    pop_loose_file_meta,
    probe_media_path,
    read_item_meta,
    read_meta,
    remove_folder_source,
    resolve_moved_item_category,
    resolve_title_folder_path,
    set_plexmatch_episodes,
)
from ..core.mixed_pack import load_split
from ..core.mover import is_effectively_empty_dir
from ..core.plexmatch import (
    MANAGED_EPISODES_START,
    build_episode_mapping_entries,
    build_plexignore_content,
    build_plexmatch_content,
    extract_custom_plexignore_lines,
    extract_custom_plexmatch_lines,
    normalize_episode_hint,
    sync_plexignore_file,
)
from ..core.config import Config, SecretStore, SettingsStore, has_dot_path_segments
from ..core.parser import list_all_countries, list_all_languages
from ..core.title_parsers import (
    install_title_parser_package,
    is_docker_env,
    list_title_parser_options,
    record_installed_title_parser,
    resolve_title_parser,
    sync_installed_title_parsers,
)
from ..core.state import StateStore
from ..integrations import (
    ArrClient,
    DownloadClientRouter,
    NotificationManager,
    QBittorrentClient,
    TransmissionClient,
    list_plex_libraries,
    ping_plex,
)
from ..jobs import (
    ImportExistingMediaJob,
    JobManager,
    ProcessExistingInboxJob,
    ReorganizeMediaJob,
    ScanInboxJob,
    SyncPlexJob,
    SyncPlexmatchJob,
    SyncRepairJob,
)

log = logging.getLogger("movarr")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class LogBroadcaster(logging.Handler):
    """In-memory ring buffer and asyncio SSE fan-out handler for live log streaming."""

    def __init__(self, maxlen: int = 2000) -> None:
        super().__init__()
        self.buffer: deque[dict[str, str]] = deque(maxlen=maxlen)
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, str]]]] = set()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = {
                "ts": datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S"),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            }
        except Exception:
            return
        self.buffer.append(entry)
        for loop, q in list(self._subscribers):
            if loop.is_closed():
                self._subscribers.discard((loop, q))
                continue
            try:
                loop.call_soon_threadsafe(self._push_nowait, q, entry)
            except RuntimeError:
                self._subscribers.discard((loop, q))

    @staticmethod
    def _push_nowait(q: asyncio.Queue[dict[str, str]], entry: dict[str, str]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(entry)
        except asyncio.QueueFull:
            pass

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, str]]:
        q: asyncio.Queue[dict[str, str]] = asyncio.Queue(maxsize=200)
        self._subscribers.add((loop, q))
        return q

    def unsubscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue[dict[str, str]]) -> None:
        self._subscribers.discard((loop, q))

    def snapshot(self, limit: int = 200) -> list[dict[str, str]]:
        if limit <= 0:
            return list(self.buffer)
        return list(self.buffer)[-limit:]


LOG_BROADCASTER = LogBroadcaster()


def install_log_broadcaster() -> LogBroadcaster:
    """Attach the shared LogBroadcaster to the movarr logger once."""
    target_logger = logging.getLogger("movarr")
    if LOG_BROADCASTER not in target_logger.handlers:
        target_logger.addHandler(LOG_BROADCASTER)
    return LOG_BROADCASTER


_PUBLIC_API_PATHS = {
    "/api/auth/status",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/countries",
    "/api/languages",
    "/api/bots/ntfy/test-ack",
    "/api/docs",
    "/api/redoc",
    "/api/openapi.json",
}


GENRES_CACHE_TTL_SEC = 21600.0


async def remove_item_record(
    cfg: Config,
    settings: SettingsStore,
    state: StateStore,
    bot_hub: InteractiveBotHub | None,
    item_id: str,
) -> bool:
    """Delete a tracked item row, cleaning .movarr.json only for moved rows and closing pending Discord prompts."""
    rec = state.get_by_id(item_id)
    if not rec:
        return False
    if rec.get("status") == "moved":
        cleanup_meta_for_record(cfg.media_dir, rec)
    elif rec.get("status") == "pending" and rec.get("message_id") and bot_hub:
        await bot_hub.discord.edit_prompt(
            rec.get("message_id"),
            t("bot_record_removed", settings.ui_language, name=str(rec.get("name") or "")),
        )
    deleted = state.delete_by_id(item_id)
    if deleted:
        dst_raw = str(rec.get("dst_path") or "").strip()
        if dst_raw:
            invalidate_meta_cache(Path(dst_raw))
    return deleted


async def remove_item_from_disk(
    cfg: Config,
    settings: SettingsStore,
    state: StateStore,
    bot_hub: InteractiveBotHub | None,
    item_id: str,
) -> tuple[bool, str, str]:
    """Permanently delete a tracked item's files/folder from disk along with DB record, metadata, sidecars, and empty wrapper dirs.

    Returns (ok, detail, plex_refresh_rel_dir).
    """
    rec = state.get_by_id(item_id)
    if not rec:
        return False, "Record not found", ""

    st = str(rec.get("status") or "")
    name = str(rec.get("name") or "").strip()
    plex_refresh_rel = ""

    def _delete_fs() -> tuple[bool, str, str]:
        if st == "moved":
            dst_raw = str(rec.get("dst_path") or "").strip()
            if not dst_raw:
                return False, "Missing destination path", ""
            target = Path(dst_raw)
            media_root = cfg.media_dir.resolve()
            try:
                parent_resolved = target.parent.resolve()
                target_resolved = target.resolve() if not target.is_symlink() else (parent_resolved / target.name)
            except OSError as exc:
                return False, f"Failed to resolve path: {exc}", ""
            if target_resolved == media_root or media_root not in target_resolved.parents:
                return False, "Refusing to delete path outside MEDIA_DIR", ""
            if not target.exists() and not target.is_symlink():
                return False, "Target path does not exist on disk", ""

            is_file = target.is_file() or (target.is_symlink() and not target.is_dir())
            parent_dir = target.parent
            parent_meta = read_meta(parent_dir) if parent_dir != cfg.media_dir else None
            parent_sources = (
                parent_meta.get("sources")
                if isinstance(parent_meta, dict) and isinstance(parent_meta.get("sources"), list)
                else []
            )
            matched_parent_src = next(
                (
                    s
                    for s in parent_sources
                    if isinstance(s, dict)
                    and (get_source_original_name(s) == name or s.get("leaf_name") == target.name)
                ),
                None,
            )
            loose_entry = (
                parent_meta["files"].get(target.name)
                if isinstance(parent_meta, dict) and isinstance(parent_meta.get("files"), dict) and is_file
                else None
            )
            sidecars = list((matched_parent_src or loose_entry or {}).get("sidecars") or [])

            try:
                if target.is_symlink() or target.is_file():
                    target.unlink()
                elif target.is_dir():
                    shutil.rmtree(target)
                if is_file:
                    for sub_name in sidecars:
                        sub_p = parent_dir / str(sub_name)
                        if sub_p.exists() or sub_p.is_symlink():
                            try:
                                sub_p.unlink()
                            except OSError:
                                pass
            except OSError as exc:
                return False, f"Failed to delete from disk: {exc}", ""

            refresh_dir = parent_dir
            if matched_parent_src is not None:
                _, remaining = remove_folder_source(parent_dir, get_source_original_name(matched_parent_src) or name)
                cat_roots = {
                    (cfg.media_dir / (c.base_folder or c.folder).strip("/")).resolve()
                    for c in settings.categories
                    if (c.base_folder or c.folder).strip("/")
                }
                if (
                    remaining == 0
                    and parent_dir.resolve() != media_root
                    and parent_dir.resolve() not in cat_roots
                    and parent_dir.is_dir()
                    and is_effectively_empty_dir(parent_dir)
                ):
                    try:
                        shutil.rmtree(parent_dir)
                        refresh_dir = parent_dir.parent
                    except OSError:
                        pass
            elif loose_entry is not None:
                pop_loose_file_meta(parent_dir, target.name)

            rel_refresh = ""
            try:
                rel_refresh = refresh_dir.relative_to(cfg.media_dir).as_posix()
            except ValueError:
                rel_refresh = ""
            return True, f"Deleted '{target.name}' from disk", rel_refresh

        # Non-moved item inside INBOX_DIR
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            return False, "Invalid item name", ""
        target = cfg.torrent_dir / name
        inbox_root = cfg.torrent_dir.resolve()
        try:
            target_resolved = target.parent.resolve() / target.name
        except OSError as exc:
            return False, f"Failed to resolve path: {exc}", ""
        if target_resolved == inbox_root or inbox_root not in target_resolved.parents:
            return False, "Refusing to delete path outside INBOX_DIR", ""
        if not target.exists() and not target.is_symlink():
            return False, "Item does not exist in Inbox", ""
        try:
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)
        except OSError as exc:
            return False, f"Failed to delete from Inbox: {exc}", ""
        return True, f"Deleted '{name}' from Inbox", ""

    ok, detail, plex_refresh_rel = await asyncio.to_thread(_delete_fs)
    if not ok:
        return False, detail, ""

    if st == "pending" and rec.get("message_id") and bot_hub:
        await bot_hub.discord.edit_prompt(
            rec.get("message_id"),
            t("bot_source_removed", settings.ui_language, name=name),
        )
    state.delete_by_id(item_id)
    invalidate_meta_cache()
    log.info("Removed item from disk (%s): %s", st, name or item_id)
    return True, detail, plex_refresh_rel


class ApiError(Exception):
    """Structured API error returning both human-readable detail and i18n code/params."""

    def __init__(self, status_code: int, code: str, detail: str, **params: Any) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.params = params


def create_fastapi_app(
    cfg: Config,
    settings: SettingsStore,
    state: StateStore,
    session: aiohttp.ClientSession,
    tr: TransmissionClient,
    arr: ArrClient,
    ai: AIDecisionRouter | None = None,
    secrets: SecretStore | None = None,
    notifier: NotificationManager | None = None,
    bot_hub: InteractiveBotHub | None = None,
    job_manager: JobManager | None = None,
    item_action_handler: Callable[[str, str, str], Awaitable[tuple[bool, str]]] | None = None,
    downloader: DownloadClientRouter | None = None,
    on_download_added: Callable[[], None] | None = None,
) -> FastAPI:
    install_log_broadcaster()
    secret_store = secrets or SecretStore(cfg.settings_file.with_name("secrets.json"), cfg)
    auth_store = AuthStore(state)
    notif_mgr = notifier or NotificationManager(cfg, settings, session)
    dl_router = downloader or DownloadClientRouter(cfg, settings, session)
    if job_manager is None:
        job_manager = JobManager(state=state)
        job_manager.register(ScanInboxJob(cfg, settings, state))
        job_manager.register(ProcessExistingInboxJob(cfg, settings, state))
        job_manager.register(ImportExistingMediaJob(cfg, settings, state))
        job_manager.register(ReorganizeMediaJob(cfg, settings, state=state))
        job_manager.register(SyncPlexJob(cfg, settings))
        job_manager.register(SyncPlexmatchJob(cfg, settings, state))
        job_manager.register(SyncRepairJob(cfg, settings, state))
    tmdb_ref = TMDBClient(cfg, settings, session)
    genres_cache: dict[str, Any] = {"ts": 0.0, "data": []}

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        restore_task = asyncio.create_task(sync_installed_title_parsers(state))
        try:
            yield
        finally:
            if not restore_task.done():
                restore_task.cancel()

    app = FastAPI(
        title="Movarr API",
        version="1.0.2",
        description="Automated media torrent classifier, mover, and integration manager.",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=_lifespan,
    )

    @app.exception_handler(ApiError)
    async def _handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code, "params": exc.params},
        )

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next: Any) -> Response:
        path = request.url.path
        if path.startswith("/api/") and path not in _PUBLIC_API_PATHS:
            token = request.cookies.get(SESSION_COOKIE_NAME)
            if not auth_store.verify_session_token(token):
                # Allow signed HMAC action tokens (e.g. ntfy interactive action buttons) on POST /api/items/{id}/action
                action_tok = request.headers.get(ACTION_TOKEN_HEADER)
                parts = path.strip("/").split("/")
                if (
                    action_tok
                    and request.method == "POST"
                    and len(parts) == 4
                    and parts[0] == "api"
                    and parts[1] == "items"
                    and parts[3] == "action"
                ):
                    try:
                        body_bytes = await request.body()
                        payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
                        act = str(payload.get("action") or "")
                        cat_id = str(payload.get("category_id") or "")
                        if auth_store.verify_action_token(action_tok, parts[2], act, cat_id):
                            return await call_next(request)
                    except Exception:
                        pass
                return JSONResponse(status_code=401, content={"detail": "Authentication required"})
        return await call_next(request)

    def _set_session_cookie(response: Response) -> None:
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=auth_store.create_session_token(),
            max_age=SESSION_TTL_SEC,
            httponly=True,
            samesite="lax",
            path="/",
        )

    @app.get("/api/auth/status", tags=["Auth"], summary="Get Auth Status", response_model=AuthStatusResponse)
    async def get_auth_status(request: Request) -> dict[str, Any]:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        user = auth_store.verify_session_token(token)
        return {
            "setup_required": auth_store.setup_required,
            "authenticated": bool(user),
            "username": user or "",
        }

    @app.post("/api/auth/setup", tags=["Auth"], summary="Complete Initial Setup", response_model=AuthUserResponse, responses={400: ERROR_RESPONSES[400]})
    async def post_auth_setup(body: AuthSetupRequest, response: Response) -> dict[str, Any]:
        if not auth_store.setup_required:
            raise ApiError(400, "auth_setup_already_done", "Initial setup has already been completed")
        try:
            auth_store.complete_setup(body.username, body.password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        settings.reload_if_changed()
        gen = settings.data.setdefault("general", {})
        if body.home_country.strip():
            gen["home_country"] = body.home_country.strip()
        if body.tmdb_language.strip():
            gen["tmdb_language"] = body.tmdb_language.strip()
            cfg.tmdb_language = body.tmdb_language.strip()
        if body.ui_language.strip():
            gen["ui_language"] = normalize_ui_language(body.ui_language)
        settings.data["configured"] = True
        settings.save()
        _set_session_cookie(response)
        log.info("Completed initial setup for user '%s' (home_country=%s)", auth_store.username, body.home_country)
        return {"ok": True, "username": auth_store.username}

    @app.post("/api/auth/login", tags=["Auth"], summary="Sign In", response_model=AuthUserResponse, responses={401: ERROR_RESPONSES[401]})
    async def post_auth_login(body: AuthLoginRequest, response: Response) -> dict[str, Any]:
        if auth_store.setup_required:
            raise ApiError(400, "auth_setup_required", "Initial setup required")
        if not auth_store.verify_credentials(body.username, body.password):
            raise ApiError(401, "auth_invalid_credentials", "Invalid username or password")
        _set_session_cookie(response)
        return {"ok": True, "username": auth_store.username}

    @app.post("/api/auth/logout", tags=["Auth"], summary="Sign Out", response_model=OkResponse)
    async def post_auth_logout(response: Response) -> dict[str, Any]:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
        return {"ok": True}

    @app.put("/api/auth/account", tags=["Auth"], summary="Update Account Credentials", response_model=AuthUserResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def put_auth_account(body: AuthAccountUpdateRequest, response: Response) -> dict[str, Any]:
        try:
            auth_store.update_credentials(body.current_password, body.username, body.new_password)
        except ValueError as exc:
            msg = str(exc)
            if "current password" in msg.lower():
                raise ApiError(400, "auth_current_password_wrong", msg) from exc
            raise HTTPException(status_code=400, detail=msg) from exc
        _set_session_cookie(response)
        log.info("Updated WebUI account credentials for user '%s'", auth_store.username)
        return {"ok": True, "username": auth_store.username}

    @app.get("/", include_in_schema=False)
    async def serve_index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=500, detail="Movarr static UI files missing")
        return FileResponse(index_path)

    @app.get("/api/settings", tags=["Settings"], summary="Get Settings", response_model=SettingsPayload, responses={401: ERROR_RESPONSES[401]})
    async def get_settings() -> dict[str, Any]:
        settings.reload_if_changed()
        settings.apply_runtime_overrides(cfg)
        return settings.effective_settings_payload(cfg)

    def _has_top_level_media(cat_dir: Path) -> bool:
        """Fast 1-level non-recursive check (breaks on first non-hidden entry)."""
        if not cat_dir.is_dir():
            return False
        try:
            with os.scandir(cat_dir) as it:
                for entry in it:
                    if not entry.name.startswith("."):
                        return True
        except OSError:
            return False
        return False

    def _evaluate_settings_recommendations(
        *,
        old_cats: dict[str, Any],
        old_global_tmdb_lang: str,
        settings: SettingsStore,
        state: StateStore,
        cfg: Config,
    ) -> list[dict[str, Any]]:
        """Centralized post-save banner evaluator for follow-up maintenance jobs."""
        recs: list[dict[str, Any]] = []
        moved_rows: list[dict[str, Any]] | None = None

        def _get_moved_rows() -> list[dict[str, Any]]:
            nonlocal moved_rows
            if moved_rows is None:
                moved_rows = state.list_items(status="moved")
            return moved_rows

        # Case 1: Destination Path or Media Folder Name Template changed -> recommend Reorganize Media
        reorg_changed: list[tuple[Any, Any]] = []
        for new_c in settings.categories:
            old_c = old_cats.get(new_c.id)
            if not old_c:
                continue
            if (
                old_c.folder != new_c.folder
                or old_c.wrap_single_files != new_c.wrap_single_files
                or old_c.folder_mode != new_c.folder_mode
                or old_c.title_folder_template != new_c.title_folder_template
            ):
                reorg_changed.append((old_c, new_c))

        if reorg_changed:
            changed_ids = {nc.id for _, nc in reorg_changed}
            old_bases = {oc.id: (oc.base_folder or oc.folder).strip("/") for oc, _ in reorg_changed}
            new_by_id = {nc.id: nc for _, nc in reorg_changed}
            count = 0
            for rec in _get_moved_rows():
                owner = resolve_moved_item_category(rec, cfg.media_dir, settings.categories)
                if owner is None:
                    cat_rel = str(rec.get("category") or "").strip("/")
                    for cid, obase in old_bases.items():
                        if obase and (cat_rel == obase or cat_rel.startswith(obase + "/")):
                            owner = new_by_id[cid]
                            break
                if owner and owner.id in changed_ids:
                    needs, _ = compute_expected_dst(
                        rec,
                        owner,
                        cfg.media_dir,
                        tmdb_language=owner.effective_tmdb_language(cfg.tmdb_language),
                        home_country=settings.home_country,
                    )
                    if needs:
                        count += 1

            has_existing = False
            if count == 0:
                for old_c, new_c in reorg_changed:
                    for b in {
                        (new_c.base_folder or new_c.folder).strip("/"),
                        (old_c.base_folder or old_c.folder).strip("/"),
                    }:
                        if b and _has_top_level_media(cfg.media_dir / b):
                            has_existing = True
                            break
                    if has_existing:
                        break

            if count > 0 or has_existing:
                recs.append({
                    "id": "reorganize_media",
                    "job_id": "reorganize_media",
                    "count": count,
                    "has_existing": has_existing,
                    "categories": [nc.name for _, nc in reorg_changed],
                    "category_ids": [nc.id for _, nc in reorg_changed],
                    "dry_run_options": {},
                })

        # Case 2: Effective TMDB language changed for one or more metadata-enabled categories -> recommend Refresh Metadata
        new_global_tmdb_lang = cfg.tmdb_language
        lang_changed_cats: list[Any] = []
        for new_c in settings.categories:
            if new_c.is_adult_category or not new_c.tmdb_rule.enabled:
                continue
            old_c = old_cats.get(new_c.id)
            if not old_c:
                continue
            old_eff = old_c.effective_tmdb_language(old_global_tmdb_lang).strip().lower()
            new_eff = new_c.effective_tmdb_language(new_global_tmdb_lang).strip().lower()
            if old_eff != new_eff:
                lang_changed_cats.append(new_c)

        if lang_changed_cats:
            lang_ids = {c.id for c in lang_changed_cats}
            lang_count = 0
            for rec in _get_moved_rows():
                owner = resolve_moved_item_category(rec, cfg.media_dir, settings.categories)
                if owner and owner.id in lang_ids:
                    lang_count += 1
            if lang_count > 0:
                cat_id_list = [c.id for c in lang_changed_cats]
                recs.append({
                    "id": "refresh_metadata",
                    "job_id": "refresh_metadata",
                    "count": lang_count,
                    "has_existing": False,
                    "categories": [c.name for c in lang_changed_cats],
                    "category_ids": cat_id_list,
                    "dry_run_options": {
                        "incomplete_only": False,
                        "unmatched_only": False,
                        "category_ids": cat_id_list,
                    },
                })

        return recs

    @app.put("/api/settings", tags=["Settings"], summary="Update Settings", response_model=SettingsPayload, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def put_settings(body: SettingsPayload) -> dict[str, Any]:
        payload = body.model_dump()
        if not isinstance(payload, dict) or not payload.get("categories"):
            raise ApiError(400, "settings_category_required", "At least one category is required")
        for raw_cat in payload.get("categories") or []:
            if isinstance(raw_cat, dict) and has_dot_path_segments(str(raw_cat.get("folder") or "")):
                cname = str(raw_cat.get("name") or raw_cat.get("id") or "Category")
                raise HTTPException(
                    status_code=400,
                    detail=f"Category '{cname}': '.' and '..' path segments are not allowed in Destination Path Template",
                )
        prev_data = json.loads(json.dumps(settings.data))
        old_cats = {c.id: c for c in settings.categories}
        old_global_tmdb_lang = cfg.tmdb_language
        payload.pop("_runtime", None)
        payload.pop("reorganize_recommended", None)
        payload.pop("recommendations", None)
        updated = settings.update(payload)
        settings.apply_runtime_overrides(cfg)
        if bot_hub:
            await bot_hub.reload_from_settings()

        recommendations = _evaluate_settings_recommendations(
            old_cats=old_cats,
            old_global_tmdb_lang=old_global_tmdb_lang,
            settings=settings,
            state=state,
            cfg=cfg,
        )

        changed_sections = [
            k for k in updated if k not in ("version", "configured") and updated.get(k) != prev_data.get(k)
        ]
        if changed_sections:
            log.info("Updated settings via WebUI (changed: %s)", ", ".join(changed_sections))
        else:
            log.info("Updated settings via WebUI (no changes)")
        res_payload = settings.effective_settings_payload(cfg)
        if recommendations:
            res_payload["recommendations"] = recommendations
        return res_payload

    @app.get("/api/countries", tags=["Reference"], summary="List Countries", response_model=CountriesResponse)
    async def get_countries() -> dict[str, Any]:
        return {"countries": list_all_countries()}

    @app.get("/api/languages", tags=["Reference"], summary="List Languages", response_model=LanguagesResponse)
    async def get_languages() -> dict[str, Any]:
        return {"languages": list_all_languages()}

    @app.post("/api/integrations/plex/pin", tags=["Integrations"], summary="Create Plex OAuth PIN", response_model=PlexPinCreateResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def create_plex_pin() -> dict[str, Any]:
        import urllib.parse
        import uuid

        client_id = f"movarr-{uuid.uuid4()}"
        headers = {
            "Accept": "application/json",
            "X-Plex-Product": "Movarr",
            "X-Plex-Version": "1.0.2",
            "X-Plex-Client-Identifier": client_id,
        }
        try:
            async with session.post(
                "https://plex.tv/api/v2/pins",
                params={"strong": "true"},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status not in (200, 201) or not isinstance(data, dict) or not data.get("id") or not data.get("code"):
                    raise HTTPException(status_code=400, detail=f"Plex PIN request failed (HTTP {resp.status})")
                pin_id = int(data["id"])
                code = str(data["code"])
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not contact plex.tv: {exc}")

        qs = urllib.parse.urlencode({
            "clientID": client_id,
            "code": code,
            "context[device][product]": "Movarr",
        })
        auth_url = f"https://app.plex.tv/auth#?{qs}"
        return {
            "ok": True,
            "pin_id": pin_id,
            "code": code,
            "client_id": client_id,
            "auth_url": auth_url,
        }

    @app.get("/api/integrations/plex/pin/{pin_id}", tags=["Integrations"], summary="Poll Plex OAuth PIN Status", response_model=PlexPinStatusResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def poll_plex_pin(
        pin_id: int,
        code: str = Query(..., min_length=2, description="Plex OAuth PIN code."),
        client_id: str = Query(..., min_length=4, description="Client identifier returned by POST /api/integrations/plex/pin."),
    ) -> dict[str, Any]:
        headers = {
            "Accept": "application/json",
            "X-Plex-Client-Identifier": client_id,
        }
        try:
            async with session.get(
                f"https://plex.tv/api/v2/pins/{pin_id}",
                params={"code": code},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status == 404:
                    return {"status": "expired", "token": None}
                data = await resp.json(content_type=None)
                if resp.status == 200 and isinstance(data, dict):
                    tok = str(data.get("authToken") or "").strip()
                    if tok:
                        return {"status": "authorized", "token": tok}
                    return {"status": "waiting", "token": None}
                raise HTTPException(status_code=400, detail=f"Plex PIN check failed (HTTP {resp.status})")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not poll plex.tv: {exc}")

    @app.get("/api/plex/libraries", tags=["System"], summary="List Plex Libraries", response_model=PlexLibrariesResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_plex_libraries() -> dict[str, Any]:
        libs = await list_plex_libraries(cfg, session)
        return {"libraries": libs}

    @app.post("/api/title-parsers/{parser_id}/install", tags=["Classifiers"], summary="Install Title Parser", response_model=TitleParserInstallResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def post_install_title_parser(parser_id: InstallableTitleParserId) -> dict[str, Any]:
        ok, detail, status_code = await install_title_parser_package(parser_id)
        if not ok:
            raise HTTPException(status_code=status_code, detail=detail)
        record_installed_title_parser(state, parser_id)
        return {"ok": True, "detail": detail, "title_parsers": list_title_parser_options()}

    @app.post("/api/title-parsers/validate-custom", tags=["Classifiers"], summary="Validate Custom Title Parser", response_model=TitleParserValidateResponse, responses={401: ERROR_RESPONSES[401]})
    async def post_validate_custom_title_parser(body: TitleParserValidateRequest | None = None) -> dict[str, Any]:
        from ..core.title_parsers.custom import validate_custom_title_parser

        raw_path = str((body.path if body and body.path is not None else settings.custom_title_parser) or "").strip()
        return validate_custom_title_parser(raw_path)

    @app.post("/api/title-parsers/compare", tags=["Classifiers"], summary="Compare Title Parsers", response_model=TitleParserCompareResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def post_compare_title_parsers(body: TitleParserCompareRequest) -> dict[str, Any]:
        raw_name = body.filename.strip()
        if not raw_name:
            raise HTTPException(status_code=400, detail="Filename is required")
        custom_path = str(body.custom_path or settings.custom_title_parser or "").strip()
        options = list_title_parser_options()
        results: list[dict[str, Any]] = []
        for opt in options:
            pid = str(opt["id"])
            avail = bool(opt["available"])
            if pid == "custom" and not custom_path:
                continue
            if not avail:
                results.append({
                    "id": pid,
                    "label": opt["label"],
                    "available": False,
                    "queries": [],
                    "year": None,
                    "is_tv": False,
                    "error": "",
                })
                continue
            try:
                parser = resolve_title_parser(
                    pid,
                    custom_path=custom_path,
                    adult_keywords=settings.adult_keywords,
                )
                parsed = parser.parse(raw_name)
                queries = parsed.titles
                year = parsed.year
                is_tv = bool(parsed.is_tv)
                results.append({
                    "id": pid,
                    "label": opt["label"],
                    "available": True,
                    "queries": queries,
                    "year": year,
                    "is_tv": is_tv,
                    "error": "",
                })
            except Exception as exc:
                results.append({
                    "id": pid,
                    "label": opt["label"],
                    "available": True,
                    "queries": [],
                    "year": None,
                    "is_tv": False,
                    "error": str(exc),
                })
        return {"filename": raw_name, "results": results}

    @app.post("/api/integrations/{service}/test", tags=["System"], summary="Test Integration Connection", response_model=OkResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def post_test_integration(service: IntegrationServiceName, body: IntegrationTestRequest | None = None) -> dict[str, Any]:
        svc = service.strip().lower()
        overrides = body.model_dump(exclude_none=True) if body else {}
        test_cfg = cfg

        def _val(key: str, fallback: str) -> str:
            v = str(overrides.get(key) or "").strip()
            return v if v else fallback

        if svc == "plex":
            url = _val("url", cfg.plex_url)
            token = _val("token", cfg.plex_token)
            if not url or not token:
                raise ApiError(400, "integration_missing_config", "Plex URL and Plex Token are required", service="Plex")
            test_cfg = dc_replace(cfg, plex_url=url, plex_token=token)
            ok = await ping_plex(test_cfg, session)
            label = "Plex"
        elif svc == "radarr":
            url = _val("url", cfg.radarr_url)
            api_key = _val("api_key", cfg.radarr_api_key)
            if not url or not api_key:
                raise ApiError(400, "integration_missing_config", "Radarr URL and API Key are required", service="Radarr")
            test_cfg = dc_replace(cfg, radarr_url=url, radarr_api_key=api_key)
            ok = await ArrClient(test_cfg, session).ping("radarr")
            label = "Radarr"
        elif svc == "sonarr":
            url = _val("url", cfg.sonarr_url)
            api_key = _val("api_key", cfg.sonarr_api_key)
            if not url or not api_key:
                raise ApiError(400, "integration_missing_config", "Sonarr URL and API Key are required", service="Sonarr")
            test_cfg = dc_replace(cfg, sonarr_url=url, sonarr_api_key=api_key)
            ok = await ArrClient(test_cfg, session).ping("sonarr")
            label = "Sonarr"
        elif svc == "transmission":
            url = _val("url", cfg.transmission_url)
            user = _val("user", cfg.transmission_user)
            password = _val("password", cfg.transmission_pass)
            if not url:
                raise ApiError(400, "integration_missing_config", "Transmission RPC URL is required", service="Transmission")
            test_cfg = dc_replace(cfg, transmission_url=url, transmission_user=user, transmission_pass=password)
            ok = await TransmissionClient(test_cfg, session).ping()
            label = "Transmission"
        elif svc == "qbittorrent":
            url = _val("url", cfg.qbittorrent_url)
            api_key = _val("api_key", cfg.qbittorrent_api_key)
            user = _val("user", cfg.qbittorrent_user)
            password = _val("password", cfg.qbittorrent_pass)
            if not url:
                raise ApiError(400, "integration_missing_config", "qBittorrent WebUI URL is required", service="qBittorrent")
            test_cfg = dc_replace(
                cfg,
                qbittorrent_url=url,
                qbittorrent_api_key=api_key,
                qbittorrent_user=user,
                qbittorrent_pass=password,
            )
            ok = await QBittorrentClient(test_cfg, session).ping()
            label = "qBittorrent"
        elif svc == "tmdb":
            read_token = _val("read_token", cfg.tmdb_read_token)
            api_key = _val("api_key", cfg.tmdb_api_key)
            if not read_token and not api_key:
                raise ApiError(400, "integration_missing_config", "TMDB Read Access Token or API Key is required", service="TMDB")
            headers = {"Authorization": f"Bearer {read_token}"} if read_token else {}
            params = {} if read_token else {"api_key": api_key}
            try:
                async with session.get(
                    "https://api.themoviedb.org/3/configuration",
                    headers=headers,
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as resp:
                    if resp.status == 200:
                        return {"ok": True, "service": svc, "detail": "Connected to TMDB!"}
                    data = await resp.json(content_type=None)
                    msg = data.get("status_message") if isinstance(data, dict) else None
                    raise HTTPException(
                        status_code=400,
                        detail=f"TMDB API error (HTTP {resp.status}): {msg or 'Invalid credentials'}",
                    )
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"TMDB connection failed: {exc}")
        elif svc == "imdb":
            api_key = _val("api_key", cfg.omdb_api_key)
            if not api_key:
                raise ApiError(400, "integration_missing_config", "OMDb API Key is required", service="OMDb")
            if api_key.lower().startswith(("http://", "https://")):
                raise HTTPException(
                    status_code=400,
                    detail="Enter the OMDb API key itself (e.g. a1b2c3d4), not a URL.",
                )
            try:
                async with session.get(
                    "https://www.omdbapi.com/",
                    params={"apikey": api_key, "i": "tt0133093"},
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as resp:
                    data = await resp.json(content_type=None)
                    if resp.status == 200 and isinstance(data, dict) and data.get("Response") == "True":
                        return {"ok": True, "service": svc, "detail": "Connected to IMDb (OMDb)!"}
                    err = data.get("Error") if isinstance(data, dict) else None
                    raise HTTPException(
                        status_code=400,
                        detail=f"OMDb API error (HTTP {resp.status}): {err or 'Invalid API key'}",
                    )
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"OMDb connection failed: {exc}")
        else:
            raise HTTPException(status_code=404, detail=f"Unknown integration: {service}")

        if not ok:
            raise ApiError(400, "integration_connect_failed", f"Could not connect to {label}. Check URL and credentials.", service=label)
        return {"ok": True, "service": svc, "detail": f"Connected to {label}!"}

    @app.get("/api/genres", tags=["Reference"], summary="List Genres", response_model=GenresResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_genres() -> dict[str, Any]:
        import time as _time
        from ..classifiers.base import IMDB_GENRE_NAMES, TMDB_GENRE_NAMES, normalize_genre_name

        now = _time.monotonic()
        tmdb_names: list[str] = []
        tmdb_source = "fallback"
        if genres_cache["data"] and (now - genres_cache["ts"]) < GENRES_CACHE_TTL_SEC:
            tmdb_names = [normalize_genre_name(g["name"]) for g in genres_cache["data"] if g.get("name")]
            tmdb_source = "tmdb"
        else:
            fetched = await tmdb_ref.fetch_genres(language="en-US")
            if fetched:
                genres_cache["data"] = fetched
                genres_cache["ts"] = now
                tmdb_names = [normalize_genre_name(g["name"]) for g in fetched if g.get("name")]
                tmdb_source = "tmdb"
            else:
                tmdb_names = list(dict.fromkeys(TMDB_GENRE_NAMES.values()))

        # Merge TMDB genres (from API or fallback) and IMDb standard genres with provider attribution
        merged: dict[str, dict[str, Any]] = {}
        for name in tmdb_names:
            if not name:
                continue
            key = name.lower()
            entry = merged.setdefault(key, {"name": name, "providers": []})
            if "tmdb" not in entry["providers"]:
                entry["providers"].append("tmdb")
        for name in IMDB_GENRE_NAMES:
            norm = normalize_genre_name(name)
            if not norm:
                continue
            key = norm.lower()
            entry = merged.setdefault(key, {"name": norm, "providers": []})
            if "imdb" not in entry["providers"]:
                entry["providers"].append("imdb")

        genres_out = sorted(merged.values(), key=lambda x: x["name"].lower())
        return {"genres": genres_out, "source": tmdb_source}

    GITHUB_REPO = "merrystar/movarr"
    _release_cache: dict[str, Any] = {"checked_at": 0.0, "ttl": 0.0, "data": None}

    def _parse_semver(raw: str) -> tuple[int, ...]:
        cleaned = str(raw or "").strip().lstrip("vV")
        parts: list[int] = []
        for seg in cleaned.split("-")[0].split("."):
            if seg.isdigit():
                parts.append(int(seg))
            else:
                break
        return tuple(parts)

    async def _check_latest_release(current_version: str) -> dict[str, Any]:
        now_ts = time.monotonic()
        cached = _release_cache.get("data")
        if cached is not None and (now_ts - float(_release_cache.get("checked_at", 0.0))) < float(_release_cache.get("ttl", 0.0)):
            return dict(cached)

        result: dict[str, Any] = {
            "latest_version": "",
            "update_available": False,
            "release_url": f"https://github.com/{GITHUB_REPO}/releases",
        }
        ttl = 900.0  # 15m retry on transient error or pre-release 404
        try:
            url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
            headers = {
                "Accept": "application/vnd.github+json",
                "User-Agent": f"Movarr/{current_version}",
            }
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=3.0)) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    tag = str(payload.get("tag_name") or "").strip()
                    html_url = str(payload.get("html_url") or result["release_url"]).strip()
                    if tag:
                        cur_t = _parse_semver(current_version)
                        lat_t = _parse_semver(tag)
                        result["latest_version"] = tag.lstrip("vV")
                        result["update_available"] = bool(cur_t and lat_t and lat_t > cur_t)
                        result["release_url"] = html_url
                    ttl = 21600.0  # 6 hours cache on success
        except Exception:
            pass

        _release_cache["checked_at"] = now_ts
        _release_cache["ttl"] = ttl
        _release_cache["data"] = dict(result)
        return result

    @app.get("/api/about", tags=["System"], summary="Get About & Version Info", response_model=AboutResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_about() -> dict[str, Any]:
        in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
        docker = is_docker_env()
        env_label = "Docker" if docker else ("Python venv" if in_venv else "Host Python")
        rel = await _check_latest_release(app.version)
        return {
            "version": app.version,
            "latest_version": rel["latest_version"],
            "update_available": rel["update_available"],
            "release_url": rel["release_url"],
            "github_repo": GITHUB_REPO,
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
            "sqlite_version": sqlite3.sqlite_version,
            "os": f"{platform.system()} {platform.release()}",
            "platform": platform.platform(),
            "architecture": platform.machine(),
            "environment": env_label,
            "is_docker": docker,
            "move_backend": cfg.move_backend,
            "inbox_dir": str(cfg.torrent_dir),
            "media_dir": str(cfg.media_dir),
            "db_file": str(cfg.db_file),
            "settings_file": str(cfg.settings_file),
        }

    @app.get("/api/status", tags=["System"], summary="Get System Health Status", response_model=SystemStatusResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_status() -> dict[str, Any]:
        async def _false() -> bool:
            return False

        tr_ok, qbit_ok, plex_ok, radarr_ok, sonarr_ok = await asyncio.gather(
            dl_router.transmission.ping() if settings.integration_enabled("transmission") else _false(),
            dl_router.qbittorrent.ping() if settings.integration_enabled("qbittorrent") else _false(),
            ping_plex(cfg, session) if settings.integration_enabled("plex") else _false(),
            arr.ping("radarr") if settings.integration_enabled("radarr") else _false(),
            arr.ping("sonarr") if settings.integration_enabled("sonarr") else _false(),
        )
        ai_ok = bool(ai.enabled) if ai else False
        dc_ib = settings.interactive_bots.get("discord", {})
        dc_ch = str(dc_ib.get("channel_id", "")).strip() or (
            str(cfg.discord_channel_id) if cfg.discord_channel_id else ""
        )
        services: dict[str, bool] = {
            "TMDB": bool(settings.tmdb_enabled and (cfg.tmdb_read_token or cfg.tmdb_api_key)),
            "IMDb": bool(settings.imdb_enabled and cfg.omdb_api_key),
            "AI": ai_ok,
            "Discord": bool(dc_ib.get("enabled", True) and cfg.discord_bot_token and dc_ch),
            "Telegram": bool(bot_hub and settings.interactive_bots.get("telegram", {}).get("enabled") and bot_hub.telegram.enabled),
            "Slack": bool(bot_hub and settings.interactive_bots.get("slack", {}).get("enabled") and bot_hub.slack.enabled),
            "ntfy": bool(bot_hub and settings.interactive_bots.get("ntfy", {}).get("enabled") and bot_hub.ntfy.enabled),
        }
        services.update({
            "Notifications": notif_mgr.enabled,
            "Transmission": tr_ok,
            "qBittorrent": qbit_ok,
            "Plex": plex_ok,
            "Radarr": radarr_ok,
            "Sonarr": sonarr_ok,
        })
        rel = await _check_latest_release(app.version)
        return {
            "configured": settings.configured,
            "tracked_items": state.total_count(),
            "ai_provider": settings.ai_provider,
            "services": services,
            "update_available": rel["update_available"],
            "latest_version": rel["latest_version"],
            "release_url": rel["release_url"],
        }

    @app.get("/api/secrets", tags=["Credentials"], summary="Get Masked Credentials Summary", response_model=SecretsResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_secrets() -> dict[str, Any]:
        return {"secrets": secret_store.masked_summary()}

    @app.put("/api/secrets", tags=["Credentials"], summary="Update Credentials", response_model=SecretsResponse, responses={401: ERROR_RESPONSES[401]})
    async def put_secrets(body: SecretsUpdateRequest) -> dict[str, Any]:
        summary = secret_store.update(body.values, body.clear)
        if bot_hub:
            await bot_hub.reload_from_settings()
        log.info("Updated API credentials via WebUI (stored in 0600 secrets.json)")
        return {"secrets": summary}

    @app.get("/api/ai/models", tags=["AI"], summary="List AI Models", response_model=AIModelsResponse, responses={401: ERROR_RESPONSES[401]})
    async def list_ai_models(
        provider: AIProviderName | None = Query(default=None, description="AI provider ID (defaults to active provider)."),
        base_url: str = Query(default="", description="Optional OpenAI-compatible base URL override."),
    ) -> dict[str, Any]:
        prov = (provider or settings.ai_provider).strip().lower()
        if not ai:
            raise HTTPException(status_code=503, detail="AI router unavailable")
        try:
            models = await ai.list_models(provider_key=prov, base_url_override=base_url.strip())
            return {"provider": prov, "models": models}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/items", tags=["Items"], summary="List Tracked Items", response_model=ItemsListResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_items(status: ItemStatusFilter = Query(default="all", description="Filter tracked items by status.")) -> dict[str, Any]:
        settings.reload_if_changed()
        sf = status.strip().lower()
        rows = state.list_items(status=None if (not sf or sf == "all") else sf)
        counts = state.counts()
        total_count = state.total_count()
        existing_banner_dismissed = state.get_meta("existing_banner_dismissed") == "1"
        categories_snapshot = list(settings.categories)
        home_country_snapshot = settings.home_country
        has_action_handler = bool(item_action_handler)

        def _build_items() -> list[dict[str, Any]]:
            # Single scandir pass for Inbox instead of per-row stat() calls over NFS
            torrent_is_dir: dict[str, bool] = {}
            try:
                with os.scandir(cfg.torrent_dir) as it_dir:
                    for entry in it_dir:
                        try:
                            torrent_is_dir[entry.name] = entry.is_dir()
                        except OSError:
                            torrent_is_dir[entry.name] = False
            except OSError:
                torrent_is_dir = {}
            torrent_names = set(torrent_is_dir.keys())

            split_members: dict[str, list[tuple[str, str]]] = {}
            for r in state.list_split_items():
                gid = str(load_split(r.get("split")).get("id") or "")
                split_members.setdefault(gid, []).append((str(r["id"]), str(r["name"])))

            out: list[dict[str, Any]] = []
            for rec in rows:
                real_name = str(rec.get("name") or rec["id"])
                st = str(rec.get("status", "unknown"))
                suggested_raw = rec.get("suggested")
                suggested_cat = settings.get_category(suggested_raw) if suggested_raw else None
                exists_in_torrent = bool(real_name and real_name in torrent_names)
                dst_raw = str(rec.get("dst_path") or "").strip()
                exists_in_media, is_dir = probe_media_path(dst_raw) if dst_raw else (False, False)
                needs_reorganize = False
                reorg_cat_id = ""
                incomplete_meta = False
                unmatched_meta = False
                can_edit_plexmatch = False
                has_custom_plexmatch = False
                can_restore_original_name = False
                original_name = ""
                if st == "moved" and exists_in_media:
                    dst_path = Path(dst_raw)
                    meta, _, _ = read_item_meta(dst_path, real_name, is_dir=is_dir)
                    owner_cat = resolve_moved_item_category(
                        rec,
                        cfg.media_dir,
                        categories_snapshot,
                        preloaded_meta=meta,
                        is_dir_hint=is_dir,
                    )
                    can_edit_plexmatch = bool(
                        is_dir
                        and owner_cat is not None
                        and bool(owner_cat.write_plexmatch)
                    )
                    if can_edit_plexmatch:
                        pm_root = resolve_title_folder_path(dst_path, cfg.media_dir, owner_cat, is_dir=True)
                        pm_meta = read_meta(pm_root) if pm_root != dst_path else meta
                        pm_prefix = (
                            f"{dst_path.relative_to(pm_root).as_posix().strip('/')}/"
                            if pm_root != dst_path
                            else ""
                        )
                        if isinstance(pm_meta, dict):
                            ep_map = pm_meta.get("plexmatch_episodes") if isinstance(pm_meta.get("plexmatch_episodes"), dict) else {}
                            ign_list = pm_meta.get("plexignore_files") if isinstance(pm_meta.get("plexignore_files"), list) else []
                            if pm_prefix:
                                has_ep = any(str(k).startswith(pm_prefix) for k in ep_map)
                                has_ign = any(str(p).startswith(pm_prefix) for p in ign_list)
                            else:
                                has_ep = bool(ep_map)
                                has_ign = bool(ign_list)
                            has_custom_plexmatch = bool(
                                has_ep or has_ign or pm_meta.get("plexmatch_include_episodes") is False
                            )
                    if is_dir and isinstance(meta, dict):
                        srcs = meta.get("sources") if isinstance(meta.get("sources"), list) else []
                        if (
                            len(srcs) == 1
                            and isinstance(srcs[0], dict)
                            and not srcs[0].get("is_file")
                            and not srcs[0].get("wrapped_folder")
                        ):
                            orig_n = get_source_original_name(srcs[0])
                            if orig_n and orig_n != dst_path.name and "/" not in orig_n and "\\" not in orig_n:
                                can_restore_original_name = True
                                original_name = orig_n
                    incomplete_meta = is_meta_incomplete(
                        rec,
                        cfg.media_dir,
                        cat=owner_cat,
                        preloaded_meta=meta,
                        is_dir_hint=is_dir,
                    )
                    unmatched_meta = is_meta_unmatched(
                        rec,
                        cfg.media_dir,
                        cat=owner_cat,
                        preloaded_meta=meta,
                        is_dir_hint=is_dir,
                    )
                    if has_action_handler and owner_cat:
                        needs_reorganize, _ = compute_expected_dst(
                            rec,
                            owner_cat,
                            cfg.media_dir,
                            tmdb_language=owner_cat.effective_tmdb_language(cfg.tmdb_language),
                            home_country=home_country_snapshot,
                            preloaded_meta=meta,
                            is_dir_hint=is_dir,
                        )
                        if needs_reorganize:
                            reorg_cat_id = owner_cat.id
                split_id = str(load_split(rec.get("split")).get("id") or "")
                out.append({
                    "id": rec["id"],
                    "name": real_name,
                    "split_with": [n for i, n in (split_members.get(split_id, []) if split_id else []) if i != rec["id"]],
                    "status": st,
                    "category": rec.get("category") or "",
                    "suggested_id": suggested_cat.id if suggested_cat else "",
                    "suggested": suggested_cat.name if suggested_cat else (suggested_raw or ""),
                    "locale": rec.get("locale") or "",
                    "matched_title": rec.get("matched_title") or "",
                    "tmdb_id": rec.get("tmdb_id"),
                    "imdb_id": rec.get("imdb_id") or "",
                    "reason": rec.get("reason") or "",
                    "reason_code": rec.get("reason_code") or "",
                    "reason_params": (
                        json.loads(rec["reason_params"])
                        if isinstance(rec.get("reason_params"), str) and rec["reason_params"].strip().startswith("{")
                        else (rec.get("reason_params") if isinstance(rec.get("reason_params"), dict) else {})
                    ),
                    "src_path": rec.get("src_path") or "",
                    "dst_path": dst_raw,
                    "updated_at": float(rec.get("updated_at") or 0),
                    "can_classify": bool(
                        has_action_handler
                        and ((st != "moved" and exists_in_torrent) or (st == "moved" and exists_in_media))
                    ),
                    "needs_reorganize": needs_reorganize,
                    "reorganize_category_id": reorg_cat_id,
                    "incomplete_meta": incomplete_meta,
                    "unmatched_meta": unmatched_meta,
                    "can_edit_plexmatch": can_edit_plexmatch,
                    "can_view_contents": bool((st == "moved" and exists_in_media) or (st != "moved" and exists_in_torrent)),
                    "is_dir": bool(is_dir if st == "moved" else torrent_is_dir.get(real_name, False)),
                    "has_custom_plexmatch": has_custom_plexmatch,
                    "can_restore_original_name": can_restore_original_name,
                    "original_name": original_name,
                    "can_delete_from_disk": bool((st == "moved" and exists_in_media) or (st != "moved" and exists_in_torrent)),
                })
            return out

        items = await asyncio.to_thread(_build_items)
        return {
            "counts": counts,
            "total": total_count,
            "items": items,
            "existing_banner_dismissed": existing_banner_dismissed,
        }

    @app.post("/api/ui/dismiss-existing-banner", tags=["Items"], summary="Dismiss Existing Inbox Banner", response_model=OkResponse, responses={401: ERROR_RESPONSES[401]})
    async def dismiss_existing_banner() -> dict[str, Any]:
        state.set_meta("existing_banner_dismissed", "1")
        return {"ok": True}

    @app.post("/api/items/{item_id}/action", tags=["Items"], summary="Execute Item Action", response_model=OkResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def post_item_action(item_id: str, body: ItemActionRequest) -> dict[str, Any]:
        if not item_action_handler:
            raise ApiError(503, "item_actions_unavailable", "Item actions are not available")
        act = body.action.strip().lower()
        ok, detail = await item_action_handler(item_id.strip(), act, body.category_id.strip())
        if not ok:
            raise HTTPException(status_code=400, detail=detail)
        if on_download_added:
            on_download_added()
        return {"ok": True, "detail": detail, "code": f"action_done_{act}"}

    _SUBTITLE_EXTS = {
        ".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup", ".smi", ".sami", ".mks",
    }
    _VIEWER_INTERNAL_FILES = {".movarr.json", ".plexmatch", ".plexignore", ".ds_store"}
    _VIEWER_INTERNAL_DIRS = {"_movarrlinks"}

    def _inspect_plexmatch_for_record(iid: str, rec: dict[str, Any], dst_path: Path) -> dict[str, Any]:
        owner_cat = resolve_moved_item_category(rec, cfg.media_dir, settings.categories, is_dir_hint=True)
        root_dir = resolve_title_folder_path(dst_path, cfg.media_dir, owner_cat, is_dir=True)
        meta, meta_dir, in_parent = read_item_meta(dst_path, str(rec.get("name") or ""), is_dir=True)
        if root_dir == dst_path and in_parent and meta_dir.is_dir():
            root_dir = meta_dir
        try:
            scope_prefix = (
                dst_path.relative_to(root_dir).as_posix().strip("/")
                if root_dir != dst_path
                else ""
            )
        except ValueError:
            scope_prefix = ""
        meta_dict = dict(read_meta(root_dir) or {})
        if root_dir != dst_path and isinstance(meta, dict):
            for k in ("title", "tmdb_id", "imdb_id", "media_type"):
                if not meta_dict.get(k) and meta.get(k):
                    meta_dict[k] = meta[k]

        target_dir = root_dir
        title = str(meta_dict.get("title") or rec.get("matched_title") or target_dir.name).strip()
        tmdb_id = meta_dict.get("tmdb_id") if meta_dict.get("tmdb_id") is not None else rec.get("tmdb_id")
        imdb_id = str(meta_dict.get("imdb_id") or rec.get("imdb_id") or "").strip()
        all_entries = build_episode_mapping_entries(target_dir, video_exts=settings.video_extensions)
        scope_slash = f"{scope_prefix}/" if scope_prefix else ""
        entries = (
            [e for e in all_entries if str(e["rel_path"]).startswith(scope_slash)]
            if scope_slash
            else all_entries
        )
        pm_path = target_dir / ".plexmatch"
        existing_text = ""
        if pm_path.is_file():
            try:
                existing_text = pm_path.read_text(encoding="utf-8")
            except OSError:
                existing_text = ""
        media_type = str(meta_dict.get("media_type") or rec.get("media_type") or "").strip().lower()
        if isinstance(meta_dict.get("plexmatch_include_episodes"), bool):
            include_episodes = bool(meta_dict["plexmatch_include_episodes"])
        else:
            include_episodes = (MANAGED_EPISODES_START in existing_text) or (media_type == "tv")
        custom_lines = extract_custom_plexmatch_lines(existing_text)
        preview = build_plexmatch_content(
            title=title,
            tmdb_id=int(tmdb_id) if tmdb_id else None,
            imdb_id=imdb_id,
            episode_entries=all_entries if include_episodes else [],
            existing_content=existing_text,
        )
        pi_path = target_dir / ".plexignore"
        existing_pi_text = ""
        if pi_path.is_file():
            try:
                existing_pi_text = pi_path.read_text(encoding="utf-8")
            except OSError:
                existing_pi_text = ""
        all_ignored = [str(e["rel_path"]) for e in all_entries if e.get("ignored")]
        ignored_files = (
            [p for p in all_ignored if p.startswith(scope_slash)]
            if scope_slash
            else all_ignored
        )
        plexignore_custom_lines = extract_custom_plexignore_lines(existing_pi_text)
        plexignore_preview = build_plexignore_content(all_ignored, existing_content=existing_pi_text)
        try:
            rel_dir = target_dir.relative_to(cfg.media_dir).as_posix()
        except ValueError:
            rel_dir = str(target_dir)
        return {
            "ok": True,
            "item_id": iid,
            "target_dir": rel_dir,
            "scope_prefix": scope_prefix,
            "plexmatch_path": f"{rel_dir}/.plexmatch",
            "plexmatch_exists": pm_path.is_file(),
            "plexignore_exists": pi_path.is_file(),
            "title": title,
            "tmdb_id": int(tmdb_id) if tmdb_id else None,
            "imdb_id": imdb_id,
            "include_episodes": include_episodes,
            "custom_lines": custom_lines,
            "ignored_files": ignored_files,
            "plexignore_custom_lines": plexignore_custom_lines,
            "plexignore_preview": plexignore_preview,
            "entries": entries,
            "preview": preview,
        }

    @app.get("/api/items/{item_id}/contents", tags=["Items"], summary="Inspect Item File Contents", responses={401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def get_item_contents(item_id: str) -> dict[str, Any]:
        iid = item_id.strip()
        rec = state.get_by_id(iid)
        if not rec:
            raise ApiError(404, "item_not_found", "Item not found")
        st = str(rec.get("status") or "")
        real_name = str(rec.get("name") or "").strip()
        if st == "moved":
            dst_raw = str(rec.get("dst_path") or "").strip()
            target_path = Path(dst_raw) if dst_raw else None
            base_root = cfg.media_dir
        else:
            target_path = (cfg.torrent_dir / real_name) if real_name else None
            base_root = cfg.torrent_dir

        if not target_path or (not target_path.exists() and not target_path.is_symlink()):
            raise ApiError(404, "item_not_accessible", "Item is not accessible on disk")

        def _inspect_contents() -> dict[str, Any]:
            video_exts = {e.lower() for e in settings.video_extensions}
            files: list[dict[str, Any]] = []
            total_bytes = 0
            video_count = 0
            is_dir = target_path.is_dir()

            def _classify_ext(p: Path) -> str:
                suf = p.suffix.lower()
                if suf in video_exts:
                    return "video"
                if suf in _SUBTITLE_EXTS:
                    return "subtitle"
                return "other"

            if not is_dir:
                try:
                    sz = int(target_path.stat().st_size)
                except OSError:
                    sz = 0
                kind = _classify_ext(target_path)
                if kind == "video":
                    video_count = 1
                total_bytes = sz
                files.append({
                    "rel_path": target_path.name,
                    "size_bytes": sz,
                    "kind": kind,
                    "dir_group": "",
                })
            else:
                for cur_root, dirs, filenames in os.walk(target_path):
                    dirs[:] = sorted(
                        (d for d in dirs if d.lower() not in _VIEWER_INTERNAL_DIRS and not d.startswith(".")),
                        key=str.lower,
                    )
                    cur_path = Path(cur_root)
                    for fn in sorted(filenames, key=str.lower):
                        fn_low = fn.lower()
                        if fn_low in _VIEWER_INTERNAL_FILES or fn.startswith("._"):
                            continue
                        fp = cur_path / fn
                        try:
                            rel = fp.relative_to(target_path).as_posix()
                        except ValueError:
                            continue
                        try:
                            sz = int(fp.stat().st_size)
                        except OSError:
                            sz = 0
                        kind = _classify_ext(fp)
                        if kind == "video":
                            video_count += 1
                        total_bytes += sz
                        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
                        files.append({
                            "rel_path": rel,
                            "size_bytes": sz,
                            "kind": kind,
                            "dir_group": parent_rel,
                        })

            path_for_display = target_path if is_dir else target_path.parent
            try:
                rel_display = path_for_display.relative_to(base_root).as_posix()
                display_path = "/" if rel_display in ("", ".") else rel_display
            except ValueError:
                display_path = str(path_for_display)

            can_edit_plexmatch = False
            plexmatch_payload: dict[str, Any] | None = None
            if st == "moved" and is_dir:
                owner_cat = resolve_moved_item_category(rec, cfg.media_dir, settings.categories, is_dir_hint=True)
                if owner_cat is not None and bool(owner_cat.write_plexmatch):
                    can_edit_plexmatch = True
                    plexmatch_payload = _inspect_plexmatch_for_record(iid, rec, target_path)

            return {
                "ok": True,
                "item_id": iid,
                "name": real_name,
                "status": st,
                "is_dir": is_dir,
                "display_path": display_path,
                "title": str(rec.get("matched_title") or real_name or target_path.name).strip(),
                "tmdb_id": rec.get("tmdb_id"),
                "imdb_id": str(rec.get("imdb_id") or "").strip(),
                "total_files": len(files),
                "video_count": video_count,
                "total_bytes": total_bytes,
                "files": files,
                "can_edit_plexmatch": can_edit_plexmatch,
                "plexmatch": plexmatch_payload,
            }

        return await asyncio.to_thread(_inspect_contents)

    @app.get("/api/items/{item_id}/plexmatch", tags=["Items"], summary="Inspect .plexmatch Episode Mappings", responses={401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def get_item_plexmatch(item_id: str) -> dict[str, Any]:
        iid = item_id.strip()
        rec = state.get_by_id(iid)
        if not rec or rec.get("status") != "moved":
            raise HTTPException(status_code=404, detail="Moved item not found")
        dst_raw = str(rec.get("dst_path") or "").strip()
        dst_path = Path(dst_raw) if dst_raw else None
        if not dst_path or not dst_path.is_dir():
            raise HTTPException(status_code=400, detail="Item destination is not an accessible directory")

        return await asyncio.to_thread(_inspect_plexmatch_for_record, iid, rec, dst_path)

    @app.post("/api/items/{item_id}/plexmatch", tags=["Items"], summary="Save .plexmatch Episode Mappings", responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def save_item_plexmatch(item_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        iid = item_id.strip()
        rec = state.get_by_id(iid)
        if not rec or rec.get("status") != "moved":
            raise HTTPException(status_code=404, detail="Moved item not found")
        dst_raw = str(rec.get("dst_path") or "").strip()
        dst_path = Path(dst_raw) if dst_raw else None
        if not dst_path or not dst_path.is_dir():
            raise HTTPException(status_code=400, detail="Item destination is not an accessible directory")

        raw_episodes = body.get("episodes") if isinstance(body, dict) else None
        if not isinstance(raw_episodes, dict):
            raise HTTPException(status_code=400, detail="episodes object is required")
        write_file = bool(body.get("write_file", True))
        include_episodes = bool(body.get("include_episodes", True))
        raw_ignored = body.get("ignored_files") if isinstance(body, dict) else None
        cleaned_ignored: list[str] = []
        if isinstance(raw_ignored, list):
            cleaned_ignored = sorted(
                {str(p).replace("\\", "/").strip("/") for p in raw_ignored if str(p).replace("\\", "/").strip("/")}
            )
        ignored_set = set(cleaned_ignored)

        # Validate every non-empty episode code before touching disk
        validated: dict[str, str] = {}
        for k, v in raw_episodes.items():
            rel = str(k).replace("\\", "/").strip("/")
            if not rel or rel in ignored_set:
                continue
            raw_code = str(v or "").strip()
            if not raw_code:
                validated[rel] = ""
                continue
            norm_code = normalize_episode_hint(raw_code)
            if not norm_code:
                raise HTTPException(status_code=400, detail=f"Invalid episode code '{raw_code}' for {rel} (use e.g. S01E02 or SP01)")
            validated[rel] = norm_code

        def _save() -> dict[str, Any]:
            from ..integrations import write_plexmatch_if_needed

            owner_cat = resolve_moved_item_category(rec, cfg.media_dir, settings.categories, is_dir_hint=True)
            target_dir = resolve_title_folder_path(dst_path, cfg.media_dir, owner_cat, is_dir=True)
            meta, meta_dir, in_parent = read_item_meta(dst_path, str(rec.get("name") or ""), is_dir=True)
            if target_dir == dst_path and in_parent and meta_dir.is_dir():
                target_dir = meta_dir
            try:
                scope_prefix = (
                    dst_path.relative_to(target_dir).as_posix().strip("/")
                    if target_dir != dst_path
                    else ""
                )
            except ValueError:
                scope_prefix = ""
            scope_slash = f"{scope_prefix}/" if scope_prefix else ""

            meta_dict = dict(read_meta(target_dir) or {})
            if target_dir != dst_path and isinstance(meta, dict):
                for k in ("title", "tmdb_id", "imdb_id", "media_type"):
                    if not meta_dict.get(k) and meta.get(k):
                        meta_dict[k] = meta[k]
            title = str(meta_dict.get("title") or rec.get("matched_title") or target_dir.name).strip()
            tmdb_id = meta_dict.get("tmdb_id") if meta_dict.get("tmdb_id") is not None else rec.get("tmdb_id")
            imdb_id = str(meta_dict.get("imdb_id") or rec.get("imdb_id") or "").strip()

            # For wrapped folders, merge only this release folder's overrides into the series root .movarr.json
            if scope_slash:
                existing_eps = (
                    dict(meta_dict.get("plexmatch_episodes") or {})
                    if isinstance(meta_dict.get("plexmatch_episodes"), dict)
                    else {}
                )
                merged_episodes = {k: v for k, v in existing_eps.items() if not str(k).startswith(scope_slash)}
                for k, v in validated.items():
                    if v:
                        merged_episodes[k] = v
                existing_ign = (
                    [str(p) for p in (meta_dict.get("plexignore_files") or []) if str(p).strip()]
                    if isinstance(meta_dict.get("plexignore_files"), list)
                    else []
                )
                merged_ignored = sorted(
                    {p for p in existing_ign if not p.startswith(scope_slash)} | set(cleaned_ignored)
                )
            else:
                merged_episodes = validated
                merged_ignored = cleaned_ignored

            set_plexmatch_episodes(
                target_dir,
                merged_episodes,
                include_episodes=include_episodes,
                ignored_files=merged_ignored,
            )
            wrote = False
            plexignore_status = "unchanged"
            if write_file:
                plexignore_status = sync_plexignore_file(target_dir, merged_ignored)
                if title and (tmdb_id or imdb_id):
                    wrote = write_plexmatch_if_needed(
                        target_dir,
                        title,
                        int(tmdb_id) if tmdb_id else None,
                        imdb_id=imdb_id,
                        overwrite=True,
                        include_episodes=include_episodes,
                        video_exts=settings.video_extensions,
                    )
            all_entries = build_episode_mapping_entries(target_dir, video_exts=settings.video_extensions)
            entries = (
                [e for e in all_entries if str(e["rel_path"]).startswith(scope_slash)]
                if scope_slash
                else all_entries
            )
            pm_path = target_dir / ".plexmatch"
            existing_text = pm_path.read_text(encoding="utf-8") if pm_path.is_file() else ""
            custom_lines = extract_custom_plexmatch_lines(existing_text)
            preview = build_plexmatch_content(
                title=title,
                tmdb_id=int(tmdb_id) if tmdb_id else None,
                imdb_id=imdb_id,
                episode_entries=all_entries if include_episodes else [],
                existing_content=existing_text,
            )
            pi_path = target_dir / ".plexignore"
            existing_pi_text = pi_path.read_text(encoding="utf-8") if pi_path.is_file() else ""
            plexignore_custom_lines = extract_custom_plexignore_lines(existing_pi_text)
            plexignore_preview = build_plexignore_content(merged_ignored, existing_content=existing_pi_text)
            scoped_ignored = (
                [p for p in merged_ignored if p.startswith(scope_slash)]
                if scope_slash
                else merged_ignored
            )
            try:
                rel_dir = target_dir.relative_to(cfg.media_dir).as_posix()
            except ValueError:
                rel_dir = ""
            return {
                "ok": True,
                "wrote": wrote,
                "plexignore_status": plexignore_status,
                "plexignore_exists": pi_path.is_file(),
                "rel_dir": rel_dir,
                "include_episodes": include_episodes,
                "custom_lines": custom_lines,
                "ignored_files": scoped_ignored,
                "plexignore_custom_lines": plexignore_custom_lines,
                "plexignore_preview": plexignore_preview,
                "entries": entries,
                "preview": preview,
            }

        res_payload = await asyncio.to_thread(_save)
        plex_refreshed = False
        if write_file and res_payload.get("rel_dir") and settings.integration_enabled("plex"):
            try:
                from ..integrations.clients import refresh_plex_path

                async with aiohttp.ClientSession() as session:
                    plex_refreshed = await refresh_plex_path(cfg, session, str(res_payload["rel_dir"]))
            except Exception as exc:
                log.warning("Plex refresh after .plexmatch save failed: %s", exc)
        res_payload.pop("rel_dir", None)
        res_payload["plex_refreshed"] = plex_refreshed
        return res_payload

    @app.delete("/api/items/{item_id}", tags=["Items"], summary="Delete Tracked Item Record (Optionally Delete Files)", response_model=OkResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def delete_item_record(
        item_id: str,
        delete_files: bool = Query(default=False, description="Also permanently delete the underlying files/folder from disk."),
    ) -> dict[str, Any]:
        iid = item_id.strip()
        if delete_files:
            ok, detail, plex_rel = await remove_item_from_disk(cfg, settings, state, bot_hub, iid)
            if not ok:
                status_code = 404 if detail == "Record not found" else 400
                raise HTTPException(status_code=status_code, detail=detail)
            if plex_rel and settings.integration_enabled("plex"):
                try:
                    from ..integrations.clients import refresh_plex_path

                    async with aiohttp.ClientSession() as session:
                        await refresh_plex_path(cfg, session, plex_rel)
                except Exception as exc:
                    log.warning("Plex refresh after delete_files failed: %s", exc)
            return {"ok": True, "detail": detail}
        if not await remove_item_record(cfg, settings, state, bot_hub, iid):
            raise HTTPException(status_code=404, detail="Record not found")
        return {"ok": True, "detail": "Record removed"}

    @app.post("/api/items/bulk-action", tags=["Items"], summary="Execute Bulk Item Action", response_model=BulkActionResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def post_bulk_item_action(body: BulkItemActionRequest) -> dict[str, Any]:
        act = body.action.strip().lower()
        cat_id = body.category_id.strip()
        if act not in ("move", "move_suggested", "reclassify", "undo", "ignore", "restore_original_name", "delete_records"):
            raise HTTPException(status_code=400, detail=f"Unknown bulk action: {act}")
        if act == "move" and not cat_id:
            raise HTTPException(status_code=400, detail="category_id is required for bulk move")
        if act != "delete_records" and not item_action_handler:
            raise HTTPException(status_code=503, detail="Item actions are not available")

        settings.reload_if_changed()
        seen: set[str] = set()
        merged_ids: set[str] = set()
        results: list[dict[str, Any]] = []
        succeeded = 0
        failed = 0

        for raw_id in body.item_ids:
            iid = str(raw_id or "").strip()
            if not iid or iid in seen:
                continue
            seen.add(iid)
            if iid in merged_ids:
                succeeded += 1
                results.append({"id": iid, "ok": True, "detail": "Returned with its split pack"})
                continue

            # Case 1: Delete history/queue records from SQLite (clean .movarr.json only for moved items; close pending Discord prompts)
            if act == "delete_records":
                deleted = await remove_item_record(cfg, settings, state, bot_hub, iid)
                if deleted:
                    succeeded += 1
                    results.append({"id": iid, "ok": True, "detail": "Record removed"})
                else:
                    failed += 1
                    results.append({"id": iid, "ok": False, "detail": "Record not found"})
                continue

            # Case 2: Move each item to its own suggested category
            if act == "move_suggested":
                rec = state.get_by_id(iid)
                suggested_raw = rec.get("suggested") if rec else ""
                suggested_cat = settings.get_category(suggested_raw) if suggested_raw else None
                if not suggested_cat:
                    failed += 1
                    results.append({"id": iid, "ok": False, "detail": "No suggested category"})
                    continue
                ok, detail = await item_action_handler(iid, "move", suggested_cat.id)
            # Case 3: Move all selected items to a single target category
            elif act == "move":
                ok, detail = await item_action_handler(iid, "move", cat_id)
            # Case 4: Reclassify selected items via metadata/AI pipeline
            elif act == "reclassify":
                ok, detail = await item_action_handler(iid, "reclassify", "")
            # Case 5: Undo moved items back to Inbox as pending
            elif act == "undo":
                split_id = load_split((state.get_by_id(iid) or {}).get("split")).get("id")
                members = [
                    str(r["id"]) for r in state.list_split_items() if split_id and load_split(r["split"]).get("id") == split_id
                ]
                ok, detail = await item_action_handler(iid, "undo", "")
                if ok:
                    # Pieces of a split pack return together, so later selections are already done
                    merged_ids.update(members)
            # Case 6: Rename moved folders back to their recorded original release names
            elif act == "restore_original_name":
                ok, detail = await item_action_handler(iid, "restore_original_name", "")
            # Case 7: Ignore all selected items
            else:
                ok, detail = await item_action_handler(iid, "ignore", "")

            if ok:
                succeeded += 1
            else:
                failed += 1
            results.append({"id": iid, "ok": ok, "detail": detail})

        return {
            "ok": True,
            "succeeded": succeeded,
            "failed": failed,
            "results": results,
        }

    @app.get("/api/downloads", tags=["Downloads"], summary="List Active Downloads", response_model=DownloadsListResponse, responses={401: ERROR_RESPONSES[401]})
    async def list_downloads() -> dict[str, Any]:
        settings.reload_if_changed()
        settings.apply_runtime_overrides(cfg)
        items = await dl_router.list_all()
        return {
            "enabled": dl_router.enabled,
            "backends": dl_router.backends_info(),
            "items": [it.to_dict() for it in items],
        }

    @app.post("/api/downloads/add", tags=["Downloads"], summary="Add Download (Magnet or .torrent)", response_model=OkResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def add_download(request: Request) -> dict[str, Any]:
        settings.reload_if_changed()
        settings.apply_runtime_overrides(cfg)
        ctype = (request.headers.get("content-type") or "").lower()
        magnet = ""
        torrent_bytes: bytes | None = None
        filename = ""
        backend = ""

        # Case 1: multipart/form-data (.torrent upload or form fields)
        if "multipart/form-data" in ctype:
            try:
                form = await request.form()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Multipart upload unavailable: {exc}") from exc
            backend = str(form.get("backend") or "").strip()
            magnet = str(form.get("magnet") or "").strip()
            upload = form.get("file")
            if upload is not None and hasattr(upload, "read"):
                torrent_bytes = await upload.read()
                filename = str(getattr(upload, "filename", "") or "upload.torrent")
        # Case 2: JSON payload ({ magnet, torrent_base64, filename, backend })
        else:
            try:
                body = await request.json()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid request body: {exc}") from exc
            if not isinstance(body, dict):
                raise HTTPException(status_code=400, detail="Expected JSON object")
            magnet = str(body.get("magnet") or "").strip()
            backend = str(body.get("backend") or "").strip()
            filename = str(body.get("filename") or "").strip()
            b64 = str(body.get("torrent_base64") or "").strip()
            if b64:
                try:
                    torrent_bytes = base64.b64decode(b64)
                except Exception as exc:
                    raise HTTPException(status_code=400, detail=f"Invalid base64 torrent data: {exc}") from exc

        ok, detail = await dl_router.add_torrent(
            magnet=magnet,
            torrent_bytes=torrent_bytes,
            filename=filename,
            backend=backend,
        )
        if not ok:
            raise HTTPException(status_code=400, detail=detail)
        if on_download_added:
            on_download_added()
        return {"ok": True, "detail": detail}

    @app.post("/api/downloads/{backend}/{item_id}/action", tags=["Downloads"], summary="Control Download Item", response_model=DownloadActionResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def download_action(backend: DownloaderBackendName, item_id: str, body: DownloadActionRequest) -> dict[str, Any]:
        settings.reload_if_changed()
        settings.apply_runtime_overrides(cfg)
        act = body.action.strip().lower()
        if act == "pause":
            ok = await dl_router.pause(backend, item_id)
        elif act == "resume":
            ok = await dl_router.resume(backend, item_id)
        elif act == "remove":
            ok = await dl_router.remove(backend, item_id, delete_files=body.delete_files)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported download action: {body.action}")
        if not ok:
            raise HTTPException(status_code=400, detail=f"Download action '{act}' failed on {backend}")
        return {"ok": True, "action": act, "backend": backend, "id": item_id}

    @app.post("/api/notifications/test", tags=["Notifications"], summary="Send Test Notification", response_model=OkResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def test_notification(body: NotificationTestRequest) -> dict[str, Any]:
        ok, detail = await notif_mgr.send_test(body.provider)
        if not ok:
            raise HTTPException(status_code=400, detail=detail)
        if on_download_added:
            on_download_added()
        return {"ok": True, "detail": detail}

    @app.post("/api/bots/{bot_id}/test", tags=["Notifications"], summary="Send Interactive Bot Test", response_model=InteractiveBotTestResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def test_interactive_bot(
        bot_id: InteractiveBotId,
        payload: InteractiveBotTestRequest | None = Body(default=None),
    ) -> dict[str, Any]:
        if not bot_hub:
            raise ApiError(503, "bots_not_initialized", "Interactive bots are not initialized")
        overrides = payload.model_dump(exclude_none=True) if payload else None
        ok, detail, test_token, expires_at = await bot_hub.test_bot(bot_id, overrides=overrides)
        if not ok:
            status_code = 404 if detail.startswith("Unknown interactive bot") else 400
            raise HTTPException(status_code=status_code, detail=detail)
        return {
            "ok": True,
            "detail": detail,
            "test_token": test_token or None,
            "expires_at": expires_at or None,
        }

    @app.get("/api/bots/{bot_id}/test-status", tags=["Notifications"], summary="Check Interactive Bot Test Status", response_model=InteractiveBotTestStatusResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_interactive_bot_test_status(
        bot_id: InteractiveBotId,
        token: str = Query(..., min_length=4, description="Single-use test token returned by POST /api/bots/{bot_id}/test."),
    ) -> dict[str, Any]:
        if not bot_hub:
            raise ApiError(503, "bots_not_initialized", "Interactive bots are not initialized")
        return bot_hub.get_test_status(bot_id, token)

    @app.post("/api/bots/telegram/detect-chat-id", tags=["Notifications"], summary="Auto-Detect Telegram Chat ID", response_model=TelegramDetectChatIdResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401]})
    async def detect_telegram_chat_id(
        payload: TelegramDetectChatIdRequest | None = Body(default=None),
    ) -> dict[str, Any]:
        if not bot_hub:
            raise ApiError(503, "bots_not_initialized", "Interactive bots are not initialized")
        token_ov = str(payload.bot_token or "").strip() if payload else ""
        ok, chat_id, detail = await bot_hub.telegram.detect_chat_id(bot_token_override=token_ov)
        if not ok:
            raise HTTPException(status_code=400, detail=detail)
        return {"ok": True, "chat_id": chat_id, "detail": detail}

    @app.post("/api/bots/ntfy/test-ack", tags=["Notifications"], summary="Confirm ntfy Interactive Test Button", response_model=OkResponse, responses={400: ERROR_RESPONSES[400], 404: ERROR_RESPONSES[404]})
    async def confirm_ntfy_interactive_test(
        token: str = Query(..., min_length=4, description="Single-use 60s test token embedded in the ntfy test action button."),
    ) -> dict[str, Any]:
        if not bot_hub:
            raise ApiError(503, "bots_not_initialized", "Interactive bots are not initialized")
        ok, detail = bot_hub.confirm_test_token(token, edited=False)
        if not ok:
            raise HTTPException(status_code=400, detail=detail)
        return {"ok": True, "detail": detail}

    @app.get("/api/jobs", tags=["Jobs"], summary="List Maintenance Jobs", response_model=JobsListResponse, responses={401: ERROR_RESPONSES[401]})
    async def list_jobs(log_limit: int = Query(default=200, ge=1, le=1000, description="Max recent log lines per job.")) -> dict[str, Any]:
        return {"jobs": job_manager.list_snapshots(log_limit=log_limit)}

    @app.get("/api/jobs/{job_id}", tags=["Jobs"], summary="Get Job Status & Logs", response_model=JobSnapshotModel, responses={401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def get_job(job_id: JobIdName, log_limit: int = Query(default=500, ge=1, le=1000, description="Max recent log lines.")) -> dict[str, Any]:
        snap = job_manager.snapshot_job(job_id, log_limit=log_limit)
        if not snap:
            raise HTTPException(status_code=404, detail=f"Unknown job: {job_id}")
        return snap

    @app.post(
        "/api/jobs/{job_id}/run",
        tags=["Jobs"],
        summary="Run Maintenance Job",
        description="Start a maintenance job immediately. Pass `dry_run: true` to preview changes without modifying files or DB records.",
        response_model=JobActionResponse,
        responses={401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404], 409: ERROR_RESPONSES[409]},
    )
    async def run_job(job_id: JobIdName, body: JobRunRequest | None = None) -> dict[str, Any]:
        dry_run = bool(body.dry_run) if body else False
        options = dict(body.options) if body and body.options else None
        ok, detail = job_manager.start_job(job_id, dry_run=dry_run, options=options)
        if not ok:
            status_code = 404 if detail.startswith("Unknown job") else 409
            raise HTTPException(status_code=status_code, detail=detail)
        return {"ok": True, "detail": detail, "job": job_manager.snapshot_job(job_id, log_limit=50)}

    @app.post("/api/jobs/{job_id}/stop", tags=["Jobs"], summary="Cancel Running Job", response_model=JobActionResponse, responses={401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404], 409: ERROR_RESPONSES[409]})
    async def stop_job(job_id: JobIdName) -> dict[str, Any]:
        ok, detail = job_manager.stop_job(job_id)
        if not ok:
            status_code = 404 if detail.startswith("Unknown job") else 409
            raise HTTPException(status_code=status_code, detail=detail)
        return {"ok": True, "detail": detail, "job": job_manager.snapshot_job(job_id, log_limit=50)}

    @app.put("/api/jobs/{job_id}/schedule", tags=["Jobs"], summary="Update Job Cron Schedule", response_model=JobActionResponse, responses={400: ERROR_RESPONSES[400], 401: ERROR_RESPONSES[401], 404: ERROR_RESPONSES[404]})
    async def update_job_schedule(job_id: JobIdName, body: JobScheduleRequest) -> dict[str, Any]:
        from ..jobs.base import validate_cron_expr

        if not job_manager.get(job_id):
            raise HTTPException(status_code=404, detail=f"Unknown job: {job_id}")
        cron_str = (body.cron or "0 3 * * *").strip()
        ok_cron, cron_err = validate_cron_expr(cron_str)
        if not ok_cron:
            raise ApiError(400, "cron_invalid", f"Invalid cron expression: {cron_err}", detail=str(cron_err))
        settings.set_job_schedule(job_id, {
            "enabled": bool(body.enabled),
            "cron": cron_str,
            "notify_policy": (body.notify_policy or "on_changes_or_error").strip(),
            "options": dict(body.options) if body.options else {},
        })
        return {"ok": True, "job": job_manager.snapshot_job(job_id, log_limit=50)}

    @app.get("/api/logs", tags=["Logs"], summary="Get Recent Application Logs", response_model=LogsResponse, responses={401: ERROR_RESPONSES[401]})
    async def get_logs(limit: int = Query(default=500, ge=1, le=2000, description="Max recent log lines.")) -> dict[str, Any]:
        return {"logs": LOG_BROADCASTER.snapshot(limit=limit)}

    @app.get("/api/logs/stream", tags=["Logs"], summary="Stream Live Logs (SSE)", responses={401: ERROR_RESPONSES[401]})
    async def stream_logs() -> StreamingResponse:
        async def event_gen():
            loop = asyncio.get_running_loop()
            q = LOG_BROADCASTER.subscribe(loop)
            try:
                for entry in LOG_BROADCASTER.snapshot(limit=500):
                    yield f"data: {json.dumps(entry, ensure_ascii=False)}\n\n"
                while True:
                    try:
                        entry = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield f"data: {json.dumps(entry, ensure_ascii=False)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            except asyncio.CancelledError:
                pass
            finally:
                LOG_BROADCASTER.unsubscribe(loop, q)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


async def start_web_server(
    cfg: Config,
    settings: SettingsStore,
    state: StateStore,
    session: aiohttp.ClientSession,
    tr: TransmissionClient,
    arr: ArrClient,
    ai: AIDecisionRouter | None = None,
    secrets: SecretStore | None = None,
    notifier: NotificationManager | None = None,
    bot_hub: InteractiveBotHub | None = None,
    job_manager: JobManager | None = None,
    item_action_handler: Callable[[str, str, str], Awaitable[tuple[bool, str]]] | None = None,
    downloader: DownloadClientRouter | None = None,
    on_download_added: Callable[[], None] | None = None,
) -> tuple[Any, asyncio.Task[None]]:
    import uvicorn

    app = create_fastapi_app(
        cfg,
        settings,
        state,
        session,
        tr,
        arr,
        ai=ai,
        secrets=secrets,
        notifier=notifier,
        bot_hub=bot_hub,
        job_manager=job_manager,
        item_action_handler=item_action_handler,
        downloader=downloader,
        on_download_added=on_download_added,
    )
    uv_config = uvicorn.Config(
        app,
        host=cfg.web_ui_host,
        port=cfg.web_ui_port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(uv_config)
    task = asyncio.create_task(server.serve())
    log.info("Movarr FastAPI WebUI & Swagger (/api/docs) listening on http://%s:%d", cfg.web_ui_host, cfg.web_ui_port)
    return server, task
