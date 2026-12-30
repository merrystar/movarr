"""Core MovarrEngine orchestrating scanning, classification, file moves, bots, and WebUI."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import os
import time
from pathlib import Path
from typing import Any

import aiohttp

from .bots import InteractiveBotHub
from .classifiers import AIDecisionRouter, Classification, build_metadata_router, classify_item
from .core.config import Config, SecretStore, SettingsStore
from .core.i18n import t
from .core.media_meta import (
    MOVARR_META_FILENAME,
    get_source_original_name,
    normalize_origin_country,
    pop_loose_file_meta,
    read_meta,
    record_folder_source,
    record_loose_file_meta,
    remove_folder_source,
    resolve_meta_country,
    resolve_moved_item_category,
)
from .core.mixed_pack import dump_split, load_split, split_link_plans
from .core.mover import (
    dir_has_only_plexmatch_and_junk,
    is_effectively_empty_dir,
    move_item_detailed,
    move_media_relative,
    move_media_to_inbox,
    move_within_inbox,
    remove_empty_media_dir,
)
from .core.parser import render_destination_path, render_title_folder_name
from .core.stability import ItemStabilityTracker
from .core.state import StateStore
from .integrations import (
    ArrClient,
    DownloadClientRouter,
    NotificationManager,
    TransmissionClient,
    refresh_plex_path,
    sync_plex_locations,
    write_plexmatch_if_needed,
)
from .jobs import (
    ImportExistingMediaJob,
    JobManager,
    ProcessExistingInboxJob,
    RefreshMetadataJob,
    ReorganizeMediaJob,
    ScanInboxJob,
    SyncArrJob,
    SyncPlexJob,
    SyncPlexmatchJob,
    SyncRepairJob,
)
from .jobs.base import next_cron_run

log = logging.getLogger("movarr")


def _summarize_error_detail(raw: str, max_len: int = 160) -> tuple[str, str]:
    """Split a potentially multi-line error string into (short_summary, full_detail_or_empty)."""
    text = str(raw or "").strip()
    if not text:
        return "", ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first = lines[0] if lines else text
    if len(lines) > 1 or len(first) > max_len:
        summary = first[:max_len].rstrip() + ("…" if len(first) > max_len else "")
        return summary, text
    return first, ""


class MovarrEngine:
    """Central async daemon coordinating Torrent scanning, classification, bots, and FastAPI WebUI."""

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        state: StateStore,
        secrets: SecretStore | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state
        self.secrets = secrets or SecretStore(cfg.settings_file.with_name("secrets.json"), cfg)
        self.http_session: aiohttp.ClientSession | None = None
        self.tmdb: TMDBClient | None = None
        self.ai: AIDecisionRouter | None = None
        self.downloader: DownloadClientRouter | None = None
        self.tr: TransmissionClient | None = None
        self.arr: ArrClient | None = None
        self.notifier: NotificationManager | None = None
        self.bot_hub: InteractiveBotHub | None = None
        self._web_server: Any = None
        self._web_task: asyncio.Task[None] | None = None
        self._dl_watcher_task: asyncio.Task[None] | None = None
        self._job_scheduler_task: asyncio.Task[None] | None = None
        self._last_scheduled_minute: dict[str, str] = {}
        self._scan_wake = asyncio.Event()
        self._watcher_wake = asyncio.Event()
        self._known_active_downloads: set[str] = set()
        self._move_lock = asyncio.Lock()
        self._stability = ItemStabilityTracker()
        self.jobs = JobManager(state=self.state, settings=self.settings, on_complete=self._on_job_complete)
        self.jobs.register(ScanInboxJob(self.cfg, self.settings, self.state, scan_callback=self.scan_once))
        self.jobs.register(
            ProcessExistingInboxJob(
                self.cfg,
                self.settings,
                self.state,
                move_callback=self.execute_move,
                prompt_callback=self._prompt_manual,
                split_callback=self.execute_split,
            )
        )
        self.jobs.register(ImportExistingMediaJob(self.cfg, self.settings, self.state))
        self.jobs.register(RefreshMetadataJob(self.cfg, self.settings, self.state))
        self.jobs.register(ReorganizeMediaJob(self.cfg, self.settings, move_lock=self._move_lock, state=self.state))
        self.jobs.register(SyncPlexJob(self.cfg, self.settings))
        self.jobs.register(SyncArrJob(self.cfg, self.settings, self.state))
        self.jobs.register(SyncPlexmatchJob(self.cfg, self.settings, self.state))
        self.jobs.register(SyncRepairJob(self.cfg, self.settings, self.state))

    async def start(self) -> None:
        self.http_session = aiohttp.ClientSession()
        self.tmdb = build_metadata_router(self.cfg, self.settings, self.http_session)
        self.ai = AIDecisionRouter(self.cfg, self.settings, self.http_session)
        self.downloader = DownloadClientRouter(self.cfg, self.settings, self.http_session)
        self.tr = self.downloader.transmission
        self.arr = ArrClient(self.cfg, self.http_session)
        self.notifier = NotificationManager(self.cfg, self.settings, self.http_session)
        self.bot_hub = InteractiveBotHub(
            self.cfg,
            self.settings,
            self.state,
            self.http_session,
            self.handle_item_action,
            torrent_add_handler=self.handle_torrent_add,
        )
        await self.bot_hub.start()

        if self.cfg.web_ui_enabled and not self.cfg.once:
            from .web.server import start_web_server

            self._web_server, self._web_task = await start_web_server(
                self.cfg,
                self.settings,
                self.state,
                self.http_session,
                self.tr,
                self.arr,
                ai=self.ai,
                secrets=self.secrets,
                notifier=self.notifier,
                bot_hub=self.bot_hub,
                job_manager=self.jobs,
                item_action_handler=self.handle_item_action,
                downloader=self.downloader,
                on_download_added=self.notify_download_added,
            )

        if not self.cfg.once:
            self._dl_watcher_task = asyncio.create_task(self._download_watcher_loop())
            self._job_scheduler_task = asyncio.create_task(self._job_scheduler_loop())

    async def stop(self) -> None:
        if self._job_scheduler_task and not self._job_scheduler_task.done():
            self._job_scheduler_task.cancel()
            try:
                await self._job_scheduler_task
            except asyncio.CancelledError:
                pass
        if self._dl_watcher_task and not self._dl_watcher_task.done():
            self._dl_watcher_task.cancel()
            try:
                await self._dl_watcher_task
            except asyncio.CancelledError:
                pass
        if self._web_server:
            self._web_server.should_exit = True
        if self._web_task:
            try:
                await asyncio.wait_for(self._web_task, timeout=5)
            except Exception:
                self._web_task.cancel()
        if self.bot_hub:
            await self.bot_hub.stop()
        if self.http_session:
            await self.http_session.close()

    @staticmethod
    def _job_has_changes(summary: dict[str, Any], metrics: dict[str, Any]) -> bool:
        """Return True if a job run made any changes or encountered errors."""
        change_keys = (
            "moved", "created", "updated", "repaired", "deleted", "removed",
            "removed_dirs", "written", "synced", "relinked", "imported", "fixed",
            "auto_moved", "pending", "prompted", "cleaned", "migrated",
            "missing_marked", "orphans_imported", "meta_updated", "plexmatch_written",
            "errors", "failed",
        )
        for src in (metrics, summary):
            if not isinstance(src, dict):
                continue
            for k in change_keys:
                v = src.get(k)
                if isinstance(v, (int, float)) and v > 0:
                    return True
        return False

    @staticmethod
    def _format_job_notification(snap: dict[str, Any]) -> tuple[str, str, bool]:
        name = str(snap.get("name") or snap.get("id") or "Job")
        status = str(snap.get("status") or "completed")
        metrics = snap.get("metrics") if isinstance(snap.get("metrics"), dict) else {}
        summary = snap.get("summary") if isinstance(snap.get("summary"), dict) else {}
        err_count = int(metrics.get("errors", 0) or summary.get("errors", 0) or 0)
        failed = status == "failed" or err_count > 0
        dur = snap.get("duration_sec")
        dur_str = f" ({dur}s)" if isinstance(dur, (int, float)) else ""

        if status == "failed":
            title = f"❌ Scheduled Job Failed: {name}"
            body = f"Error: {snap.get('error') or 'Unknown error'}{dur_str}"
            return title, body, True

        parts: list[str] = []
        shown: set[str] = set()
        for src in (metrics, summary):
            if not isinstance(src, dict):
                continue
            for k, v in src.items():
                if k in shown or k in ("total", "dry_run", "already_ok", "skipped", "unchanged"):
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                    shown.add(k)
                    parts.append(f"{k}={int(v)}")
        detail = ", ".join(parts) if parts else "No changes"
        title = f"⚠️ Scheduled Job Finished with Errors: {name}" if err_count > 0 else f"✅ Scheduled Job Completed: {name}"
        body = f"{detail}{dur_str}"
        return title, body, failed

    async def _on_job_complete(self, job_id: str, snap: dict[str, Any], trigger: str) -> None:
        """Dispatch Interactive Bot + One-Way Notification for scheduled job completions."""
        if trigger != "schedule":
            return
        sched = self.settings.get_job_schedule(job_id)
        policy = sched.notify_policy
        if policy == "never":
            return
        title, body, failed = self._format_job_notification(snap)
        changed = self._job_has_changes(
            snap.get("summary") if isinstance(snap.get("summary"), dict) else {},
            snap.get("metrics") if isinstance(snap.get("metrics"), dict) else {},
        )
        if policy == "on_error" and not failed:
            return
        if policy == "on_changes_or_error" and not (failed or changed):
            return

        click_url = self.cfg.web_ui_public_url if self.cfg.web_ui_enabled else ""
        if self.bot_hub:
            try:
                await self.bot_hub.notify_text(f"{title}\n{body}")
            except Exception as exc:
                log.warning("Scheduled job bot notification failed for %s: %s", job_id, exc)
        if self.notifier:
            try:
                await self.notifier.notify(
                    "error" if failed else "auto_move",
                    title,
                    body,
                    click_url=click_url,
                )
            except Exception as exc:
                log.warning("Scheduled job notification channel failed for %s: %s", job_id, exc)

    def _run_due_scheduled_jobs(self, now: datetime | None = None) -> list[str]:
        """Check all enabled job schedules for the current minute and trigger due jobs."""
        ref = now if now is not None else datetime.now().astimezone()
        if ref.tzinfo is None:
            ref = ref.astimezone()
        now_min = ref.replace(second=0, microsecond=0)
        minute_key = now_min.isoformat()
        triggered: list[str] = []
        for snap in self.jobs.list_snapshots(log_limit=1):
            job_id = str(snap["id"])
            sched = self.settings.get_job_schedule(job_id)
            if not sched.enabled:
                continue
            if self._last_scheduled_minute.get(job_id) == minute_key:
                continue
            due_at = next_cron_run(sched.cron, base=now_min - timedelta(minutes=1))
            if due_at is not None and due_at == now_min:
                self._last_scheduled_minute[job_id] = minute_key
                ok, detail = self.jobs.start_job(
                    job_id,
                    dry_run=False,
                    options=sched.options,
                    trigger="schedule",
                )
                if ok:
                    log.info("[scheduler] Triggered scheduled job '%s' (cron=%s)", job_id, sched.cron)
                    triggered.append(job_id)
                else:
                    log.info("[scheduler] Skipped scheduled job '%s': %s", job_id, detail)
        return triggered

    async def _job_scheduler_loop(self) -> None:
        """Background loop that checks enabled job cron schedules each minute."""
        while True:
            try:
                now = datetime.now().astimezone()
                sleep_sec = max(1.0, 60.0 - now.second - (now.microsecond / 1_000_000.0) + 0.25)
                await asyncio.sleep(sleep_sec)
                self.settings.reload_if_changed()
                self._run_due_scheduled_jobs()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("[scheduler] Job scheduler loop error: %s", exc)
                await asyncio.sleep(15)

    async def run(self) -> None:
        await self.start()
        try:
            while True:
                try:
                    await self.scan_once()
                except Exception as exc:
                    log.exception("Scan cycle error: %s", exc)
                if self.cfg.once:
                    break
                try:
                    await asyncio.wait_for(
                        self._scan_wake.wait(),
                        timeout=self.settings.scan_interval_sec,
                    )
                except asyncio.TimeoutError:
                    pass
                finally:
                    self._scan_wake.clear()
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    def notify_download_added(self) -> None:
        """Wake the fast-path completion watcher right after a torrent is added via WebUI or bot."""
        self._known_active_downloads.add("__pending_add__")
        self._watcher_wake.set()

    async def _download_watcher_loop(self) -> None:
        """Poll active downloaders every 10s ONLY while downloads are active; wake scan_once immediately on completion."""
        while True:
            try:
                if not self._known_active_downloads or not self.downloader or not self.downloader.enabled:
                    self._watcher_wake.clear()
                    await self._watcher_wake.wait()
                    continue

                poll_sec = min(10, max(3, self.settings.scan_interval_sec))
                await asyncio.sleep(poll_sec)
                if not self.downloader or not self.downloader.enabled:
                    self._known_active_downloads.clear()
                    continue

                states, any_failed = await self.downloader.fetch_states_safe()
                if any_failed and not states:
                    continue

                current_active = {n for n, st in states.items() if st == "active"}
                completed_now = {
                    n for n in self._known_active_downloads
                    if n != "__pending_add__" and states.get(n) == "completed"
                }
                # If a newly added torrent finished before its first active poll, detect any completed item
                if "__pending_add__" in self._known_active_downloads and not current_active:
                    completed_now |= {n for n, st in states.items() if st == "completed"}

                self._known_active_downloads = current_active
                if completed_now:
                    log.info(
                        "Download completion detected (%d item(s)); triggering immediate inbox scan",
                        len(completed_now),
                    )
                    self._scan_wake.set()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.debug("Download watcher cycle error: %s", exc)
                await asyncio.sleep(10)

    def _is_linked_item(self, rec: dict[str, Any], dst_path: Path) -> bool:
        """Return True when a moved item is still linked in MEDIA_DIR while its original stays in Inbox."""
        backend = str(rec.get("move_backend") or "")
        # Case 1: Recorded when moved -> only check that the destination still exists
        if backend:
            return backend == "symlink" and os.path.lexists(dst_path)
        # Case 2: Older record -> inspect the disk once and remember a positive result
        if not self._is_symlink_kept(dst_path):
            return False
        if not self.cfg.dry_run:
            self.state.remember_move_backend(str(rec["id"]), "symlink")
        return True

    def _is_symlink_kept(self, dst_path: Path) -> bool:
        """Return True when dst_path itself is or contains symlinks (active symlink seeding)."""
        if dst_path.is_symlink():
            return True
        if dst_path.is_dir():
            try:
                # Season packs may keep every link inside subfolders
                return any(
                    os.path.islink(os.path.join(root, fn)) for root, _, files in os.walk(dst_path) for fn in files
                )
            except OSError:
                return False
        return False

    async def scan_once(self) -> None:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)
        self.state.reload_if_changed()
        if not self.cfg.torrent_dir.is_dir():
            log.warning("Torrent dir not accessible: %s", self.cfg.torrent_dir)
            return

        entries = sorted(self.cfg.torrent_dir.iterdir(), key=lambda p: p.name.lower())

        # On first run without --include-existing, snapshot existing items and skip them
        if not self.state.initialized and not self.cfg.include_existing:
            for p in entries:
                if not self.state.get(p.name):
                    self.state.set(p.name, status="existing_skipped")
            self.state.initialized = True
            log.info(
                "Initial snapshot saved (%d existing items skipped). Watching for new items.",
                len(entries),
            )
            return

        if not self.state.initialized:
            self.state.initialized = True

        assert self.tmdb is not None and self.downloader is not None

        # Hybrid completion check: query active downloaders once per scan cycle
        dl_states, dl_failed = await self.downloader.fetch_states_safe()
        active_names = {n for n, st in dl_states.items() if st == "active"}
        if active_names:
            self._known_active_downloads |= active_names
            self._watcher_wake.set()
        elif not dl_failed:
            self._known_active_downloads.clear()

        if not self.cfg.dry_run:
            await self._recover_split_groups()

        for p in entries:
            rec = self.state.get(p.name)
            duplicate_existing_dst = ""
            if rec:
                rec_status = str(rec.get("status") or "")
                # Case A: --include-existing re-processes initial snapshot items
                if rec_status == "existing_skipped" and self.cfg.include_existing:
                    pass
                # Case B: Previously moved item reappeared in INBOX_DIR
                elif rec_status == "moved":
                    dst_raw = str(rec.get("dst_path") or "").strip()
                    dst_path = Path(dst_raw) if dst_raw else None
                    if dst_path is not None and self._is_linked_item(rec, dst_path):
                        continue
                    dst_exists = bool(dst_path is not None and (dst_path.exists() or dst_path.is_symlink()))
                    if dst_exists:
                        duplicate_existing_dst = dst_raw
                    else:
                        log.info(
                            "Re-processing re-downloaded item %s (previous dst_path missing: %s)",
                            p.name,
                            dst_raw or "<none>",
                        )
                # Case C: Pending / ignored / skipped items stay skipped
                else:
                    continue

            dl_state = dl_states.get(p.name, "unknown")
            # Case 0: Downloader unreachable -> do not misclassify as unmanaged; protect potential active download
            if dl_failed and dl_state == "unknown":
                log.warning(
                    "Skipping %s (download client unreachable; protecting potential active download)",
                    p.name,
                )
                continue

            # Case 1: Actively downloading/paused/queued in download client -> skip and protect
            if dl_state == "active":
                self._stability.forget(p.name)
                log.info("Skipping active download in download client: %s", p.name)
                continue

            # Case 2: Confirmed completed/seeding in download client -> bypass stability wait
            # Case 3: Unmanaged file in inbox -> verify stability via Download Stability Checks
            if dl_state == "completed":
                self._stability.forget(p.name)
                log.debug("Download confirmed complete by client, skipping stability wait: %s", p.name)
            elif not self.cfg.include_existing:
                ready, stab_reason = self._stability.check_ready(p, self.settings.stable_scans_required)
                if not ready:
                    log.debug("Waiting for item stability (%s): %s", stab_reason, p.name)
                    continue

            # Route duplicate re-downloads whose previous destination still exists to Pending instead of overwriting
            if duplicate_existing_dst and rec:
                log.info(
                    "Duplicate item detected in Inbox: %s (already exists at %s) -> routing to Pending",
                    p.name,
                    duplicate_existing_dst,
                )
                if not self.cfg.dry_run:
                    self._stability.forget(p.name)
                    prev_cat = (
                        self.settings.get_category(str(rec.get("suggested") or ""))
                        or self.settings.get_category(str(rec.get("category") or ""))
                    )
                    dup_result = Classification(
                        action="ask",
                        category=prev_cat.id if prev_cat else None,
                        case_label=prev_cat.name if prev_cat else "Duplicate",
                        reason=f"Duplicate item detected in Inbox — destination already exists ({duplicate_existing_dst})",
                        reason_code="duplicate_inbox",
                        reason_params={"dst": str(duplicate_existing_dst)},
                        locale=str(rec.get("locale") or ""),
                        matched_title=str(rec.get("matched_title") or ""),
                        tmdb_id=rec.get("tmdb_id"),
                        imdb_id=str(rec.get("imdb_id") or ""),
                    )
                    await self._prompt_manual(p.name, dup_result)
                continue

            result = await classify_item(p, self.cfg, self.settings, self.tmdb, self.ai, allow_split=True)
            log.info(
                "[%s] %s -> action=%s category=%s locale=%s (%s)",
                result.case_label, p.name, result.action, result.category, result.locale, result.reason,
            )

            if result.action == "skip":
                if not self.cfg.dry_run:
                    self.state.set(
                        p.name,
                        status="skipped",
                        reason=result.reason,
                        reason_code=result.reason_code,
                        reason_params=result.reason_params,
                    )
                    self._stability.forget(p.name)
                continue

            if self.cfg.dry_run:
                continue

            if result.action == "auto" and result.category and result.split_pieces:
                self._stability.forget(p.name)
                await self.execute_split(p.name, result)
            elif result.action == "auto" and result.category:
                self._stability.forget(p.name)
                ok, err_detail = await self.execute_move(
                    p.name,
                    result.category,
                    result.reason,
                    auto=True,
                    locale=result.locale,
                    matched_title=result.matched_title,
                    original_title=result.original_title,
                    year=result.year,
                    media_type=result.media_type,
                    country=result.country,
                    origin_country=result.origin_country,
                    original_language=result.original_language,
                    primary_genre=result.primary_genre,
                    tmdb_id=result.tmdb_id,
                    imdb_id=result.imdb_id,
                    dest_rel_dir=result.dest_rel_dir,
                )
                # Option 2: If duplicate folder collision occurred (auto-numbering off), route to Pending
                if not ok and "already exists" in err_detail.lower():
                    result.action = "ask"
                    result.reason = f"{result.reason} [duplicate folder: {err_detail}]"
                    await self._prompt_manual(p.name, result)
            else:
                self._stability.forget(p.name)
                await self._prompt_manual(p.name, result)

        # Prune missing items and close orphaned Discord prompts
        if not self.cfg.dry_run:
            present_names = {p.name for p in self.cfg.torrent_dir.iterdir()}
            self._stability.prune(present_names)
            pruned = self.state.prune_missing(present_names)
            for entry in pruned:
                if entry.get("status") == "pending" and entry.get("message_id") and self.bot_hub:
                    await self.bot_hub.discord.edit_prompt(
                        int(entry["message_id"]),
                        t("bot_source_removed", self.settings.ui_language, name=entry["name"]),
                    )
            if pruned:
                log.info("Pruned %d stale state entries no longer in %s", len(pruned), self.cfg.torrent_dir)
            if self.http_session is not None and self.settings.integration_enabled("plex"):
                await sync_plex_locations(self.cfg, self.settings, self.http_session)

    async def execute_move(
        self,
        name: str,
        category_id: str,
        reason: str,
        auto: bool,
        locale: str | None = None,
        matched_title: str = "",
        original_title: str = "",
        year: int | None = None,
        media_type: str = "",
        country: str = "",
        origin_country: list[str] | None = None,
        original_language: str = "",
        primary_genre: str = "",
        tmdb_id: int | None = None,
        imdb_id: str = "",
        dest_rel_dir: str = "",
        item_id: str | None = None,
        links: list[tuple[str, str]] | None = None,
    ) -> tuple[bool, str]:
        assert self.tr is not None and self.arr is not None and self.tmdb is not None
        cat = self.settings.get_category(category_id)
        if not cat:
            return False, f"Unknown category: {category_id}"

        title_folder_name = ""
        if cat.uses_title_folder and matched_title:
            title_folder_name = render_title_folder_name(
                cat.title_folder_template,
                title=matched_title,
                original_title=original_title,
                year=year,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                country=country or (locale or ""),
                original_name=name,
            )

        split = load_split((self.state.get_by_id(item_id) or {}).get("split")) if item_id else {}
        split.pop("phase", None)
        link_source = str(split.get("pack") or "") if links is not None else ""

        async with self._move_lock:
            # Pause seeding torrent before non-symlink move so open file handles are released (avoids Windows lock errors)
            if self.downloader and self.downloader.enabled and self.cfg.move_backend != "symlink":
                try:
                    paused_labels = await self.downloader.pause_by_name(name)
                    if paused_labels:
                        await asyncio.sleep(0.5)
                except Exception as exc:
                    log.debug("Pre-move downloader pause skipped for %s: %s", name, exc)

            try:
                move_res = await move_item_detailed(
                    self.cfg,
                    name,
                    cat,
                    locale=locale,
                    dest_rel_dir=dest_rel_dir or None,
                    title_folder_name=title_folder_name,
                    # Auto-moves never silently append (2); manual moves from Queue/bots allow numbering
                    auto_number_duplicates=not auto,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                    matched_title=matched_title,
                    year=year,
                    subtitle_exts=self.settings.subtitle_extensions,
                    link_source=link_source,
                    links=links,
                )
            except Exception as exc:
                msg = t("bot_move_failed_engine", self.settings.ui_language, name=name, cat_name=cat.name, error=exc)
                log.error(msg)
                if auto and self.bot_hub:
                    await self.bot_hub.notify_text(
                        t("bot_notif_move_failed_title", self.settings.ui_language),
                        f"{name} -> {cat.name}\nError: {exc}",
                        discord_markdown=f"⚠️ {msg}",
                    )
                if auto and self.notifier:
                    await self.notifier.notify(
                        "error",
                        t("bot_notif_move_failed_title", self.settings.ui_language),
                        f"{name} -> {cat.name}\nError: {exc}",
                        click_url=self.cfg.web_ui_public_url if self.cfg.web_ui_enabled else "",
                    )
                return False, str(exc)

            rel_dir = move_res.rel_dir
            if move_res.wrapped_file:
                final_dst_path = self.cfg.media_dir / rel_dir / move_res.dest_name / name
            elif move_res.wrapped_folder:
                final_dst_path = self.cfg.media_dir / rel_dir / move_res.dest_name / (move_res.leaf_name or name)
            else:
                final_dst_path = self.cfg.media_dir / rel_dir / move_res.dest_name
            title_folder_path = self.cfg.media_dir / move_res.title_folder_rel_path

            # Persist self-contained .movarr.json metadata (folder-level or bucket-level for loose files)
            resolved_origin_country = origin_country or normalize_origin_country(fallback_country=country or (locale or "")) or None
            if not move_res.is_file or move_res.wrapped_file or move_res.wrapped_folder:
                record_folder_source(
                    title_folder_path,
                    source_name=name,
                    is_file=move_res.is_file,
                    move_backend=self.cfg.move_backend,
                    sidecars=move_res.sidecars,
                    category_id=cat.id,
                    media_type=media_type,
                    title=matched_title,
                    original_title=original_title,
                    year=year,
                    origin_country=resolved_origin_country,
                    original_language=original_language,
                    primary_genre=primary_genre,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                    wrapped_folder=move_res.wrapped_folder,
                    leaf_name=move_res.leaf_name,
                    split=split,
                )
            else:
                record_loose_file_meta(
                    self.cfg.media_dir / rel_dir,
                    move_res.dest_name,
                    move_backend=self.cfg.move_backend,
                    sidecars=move_res.sidecars,
                    category_id=cat.id,
                    media_type=media_type,
                    title=matched_title,
                    original_title=original_title,
                    year=year,
                    origin_country=resolved_origin_country,
                    original_language=original_language,
                    primary_genre=primary_genre,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                )

            if self.settings.should_write_plexmatch(cat.id) and (tmdb_id or imdb_id) and matched_title:
                write_plexmatch_if_needed(
                    title_folder_path,
                    matched_title,
                    tmdb_id,
                    imdb_id=imdb_id,
                    overwrite=bool(move_res.wrapped_folder),
                    include_episodes=(media_type == "tv"),
                    video_exts=self.settings.video_extensions,
                )

            # Persist DB state immediately after move succeeds so external API failures never cause duplicate moves
            self.state.set(
                name,
                item_id=item_id,
                status="moved",
                category=rel_dir,
                suggested="",
                locale=locale,
                matched_title=matched_title,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                src_path=str(self.cfg.torrent_dir / (link_source or name)),
                dst_path=str(final_dst_path),
                move_backend=self.cfg.move_backend,
            )

            notes: list[str] = []
            # Skip download-client auto-remove in symlink mode so seeding stays intact
            if self.downloader and self.downloader.enabled and self.cfg.move_backend != "symlink":
                try:
                    removed_labels = await self.downloader.remove_from_list(name)
                    for lbl in removed_labels:
                        notes.append(f"removed from {lbl}")
                except Exception as exc:
                    notes.append(f"downloader remove failed: {exc}")

            arr_rule = self.settings.arr_rule_for_category(cat.id)
            if arr_rule and tmdb_id and self.settings.integration_enabled(arr_rule[0]):
                try:
                    arr_type, arr_countries = arr_rule
                    cat_for_arr = cat
                    cat_for_arr.arr_type = arr_type
                    cat_for_arr.arr_countries = arr_countries
                    tvdb_id = None
                    if arr_type == "sonarr":
                        tvdb_id = await self.tmdb.fetch_tvdb_id(tmdb_id)
                    try:
                        arr_rel = title_folder_path.relative_to(self.cfg.media_dir)
                        arr_rel_dir = arr_rel.parent.as_posix()
                        arr_leaf = arr_rel.name
                    except ValueError:
                        arr_rel_dir = rel_dir
                        arr_leaf = move_res.dest_name
                    arr_note = await self.arr.register_if_applicable(
                        cat_for_arr, arr_rel_dir, arr_leaf, resolved_origin_country or locale, tmdb_id, tvdb_id
                    )
                    if arr_note:
                        notes.append(arr_note.strip(" ()"))
                except Exception as exc:
                    log.warning("Arr registration failed for %s: %s", name, exc)
                    notes.append(f"{arr_rule[0]} failed: {exc}")

            if self.http_session is not None and self.settings.integration_enabled("plex"):
                try:
                    if any(m["category_id"] == cat.id for m in self.settings.plex_tv_sync_mappings()):
                        await sync_plex_locations(self.cfg, self.settings, self.http_session)
                    await refresh_plex_path(self.cfg, self.http_session, rel_dir)
                except Exception as exc:
                    log.warning("Plex refresh failed for %s: %s", name, exc)

            note_str = f" ({', '.join(notes)})" if notes else ""
            if auto:
                if self.bot_hub:
                    await self.bot_hub.notify_text(
                        t("bot_notif_moved_title", self.settings.ui_language, rel_dir=rel_dir),
                        f"{name}\nReason: {reason}{note_str}",
                        discord_markdown=t(
                            "bot_auto_moved_discord",
                            self.settings.ui_language,
                            note_str=note_str,
                            name=name,
                            rel_dir=rel_dir,
                            reason=reason,
                        ),
                    )
                if self.notifier:
                    await self.notifier.notify(
                        "auto_move",
                        t("bot_notif_moved_title", self.settings.ui_language, rel_dir=rel_dir),
                        f"{name}\nDestination: {rel_dir}\nReason: {reason}{note_str}",
                        click_url=self.cfg.web_ui_public_url if self.cfg.web_ui_enabled else "",
                    )
            return True, t("bot_moved_detail", self.settings.ui_language, rel_dir=rel_dir, note_str=note_str)

    async def execute_split(
        self, name: str, result: Classification, item_id: str | None = None
    ) -> tuple[bool, str]:
        """Detach movies from a mixed pack into their own Inbox folders, then move every part.

        Symlink mode leaves the pack untouched (still seeding) and links each part to its own destination.
        """
        use_links = self.cfg.move_backend == "symlink"
        pieces = result.split_pieces
        inbox = self.cfg.torrent_dir

        # Reserve unique top-level names before touching any file
        taken = {name.casefold()} | {p.name.casefold() for p in inbox.iterdir()}
        names: list[str] = []
        for piece, _ in pieces:
            cand, idx = piece.inbox_name, 2
            while cand.casefold() in taken:
                cand, idx = f"{piece.inbox_name} ({idx})", idx + 1
            taken.add(cand.casefold())
            names.append(cand)

        base = {"id": self.state.new_id(), "pack": name, "pieces": len(pieces) + 1}
        if use_links:
            base["links"] = True
        records = [{**base, "kind": "rest", "path": ""}]
        records += [{**base, "kind": p.kind, "path": p.path, "files": p.files} for p, _ in pieces]
        results = [result, *(r for _, r in pieces)]

        async with self._move_lock:
            # Seeding ends here: the client must not look for files that are about to move
            if self.downloader and self.downloader.enabled and not use_links:
                try:
                    if await self.downloader.pause_by_name(name):
                        await asyncio.sleep(0.5)
                    await self.downloader.remove_from_list(name)
                except Exception as exc:
                    log.warning("Pre-split downloader removal failed for %s: %s", name, exc)

            # Written before any file moves so an interrupted split can be merged back on the next scan
            ids: list[str] = []
            for idx, (n, split, res) in enumerate(zip([name, *names], records, results)):
                ids.append(
                    self.state.set(
                        n,
                        item_id=item_id if idx == 0 else None,
                        status="pending",
                        suggested=res.category,
                        locale=res.locale,
                        matched_title=res.matched_title,
                        tmdb_id=res.tmdb_id,
                        imdb_id=res.imdb_id,
                        reason=res.reason,
                        reason_code=res.reason_code,
                        reason_params=res.reason_params,
                        split=dump_split({**split, "phase": "splitting"}),
                    )
                )
            try:
                for (piece, _), n in zip([] if use_links else pieces, names):
                    if piece.kind == "folder":
                        await move_within_inbox(self.cfg, f"{name}/{piece.path}", n)
                    else:
                        prefix = f"{name}/{piece.path}" if piece.path else name
                        for fn in piece.files:
                            await move_within_inbox(self.cfg, f"{prefix}/{fn}", f"{n}/{fn}")
            except Exception as exc:
                log.exception("Split failed for %s", name)
                summary, full_detail = _summarize_error_detail(str(exc))
                merged, detail = await self._merge_split_group(
                    base["id"],
                    f"Split failed: {summary}",
                    reason_code="split_failed",
                    reason_params={"summary": summary, **({"detail": full_detail} if full_detail else {})},
                )
                return False, f"Split failed: {summary}" + ("" if merged else f" ({detail})")
            link_plans: list[Any] = [None] * len(ids)
            if use_links:
                link_plans = split_link_plans(inbox / name, records)
            else:
                for iid, split in zip(ids, records):
                    self.state.update_by_id(iid, split=dump_split(split))

        log.info("Split mixed pack %s into: %s", name, ", ".join(names))
        failures: list[str] = []
        for iid, n, res, links in zip(ids, [name, *names], results, link_plans):
            ok, detail = await self.execute_move(
                n,
                str(res.category),
                res.reason,
                auto=True,
                locale=res.locale,
                matched_title=res.matched_title,
                original_title=res.original_title,
                year=res.year,
                media_type=res.media_type,
                country=res.country,
                origin_country=res.origin_country,
                original_language=res.original_language,
                primary_genre=res.primary_genre,
                tmdb_id=res.tmdb_id,
                imdb_id=res.imdb_id,
                dest_rel_dir=res.dest_rel_dir,
                item_id=iid,
                links=links,
            )
            if not ok and use_links:
                # All parts share one Inbox folder, so a failed part sends the whole pack to Queue
                await self._unlink_split_group(base["id"], "")
                result.action = "ask"
                result.reason = f"{result.reason} [split failed: {n}: {detail}]"
                await self._prompt_manual(name, result)
                return False, f"{n}: {detail}"
            if not ok:
                res.action = "ask"
                res.reason = f"{res.reason} [move failed: {detail}]"
                await self._prompt_manual(n, res)
                failures.append(f"{n}: {detail}")
        if failures:
            return False, "; ".join(failures)
        if use_links:
            for iid, split in zip(ids, records):
                self.state.update_by_id(iid, split=dump_split(split))
        return True, f"Split `{name}` into {len(names) + 1} items"

    def _split_group(self, group_id: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """Return (record, split) pairs of one split pack, the TV part first."""
        group = [(r, load_split(r.get("split"))) for r in self.state.list_split_items()]
        return sorted((g for g in group if g[1].get("id") == group_id), key=lambda g: g[1].get("kind") != "rest")

    async def _undo_split_group(self, rec: dict[str, Any]) -> tuple[bool, str]:
        """Return every piece of a split pack to Inbox and rebuild the original folder."""
        split = load_split(rec.get("split"))
        group = self._split_group(str(split.get("id")))
        inbox = self.cfg.torrent_dir

        if split.get("links"):
            if len(group) != split.get("pieces") or group[0][1].get("kind") != "rest":
                return False, f"Cannot undo: some pieces of `{split.get('pack')}` are no longer tracked"
            return await self._unlink_split_group(
                str(split["id"]), "Reverted to Inbox (awaiting manual classification)"
            )

        # Validate everything first: nothing moves unless the whole pack can be rebuilt
        if self.cfg.move_backend == "symlink":
            return False, "Cannot undo a split pack in symlink mode"
        if len(group) != split.get("pieces") or group[0][1].get("kind") != "rest":
            return False, f"Cannot undo: some pieces of `{split.get('pack')}` are no longer tracked"
        for r, _ in group:
            in_inbox = (inbox / str(r["name"])).exists()
            if r.get("status") == "moved":
                if in_inbox:
                    return False, f"Cannot undo: `{r['name']}` already exists in Inbox"
                if not r.get("dst_path") or not Path(str(r["dst_path"])).is_dir():
                    return False, f"Cannot undo: `{r['name']}` no longer exists at {r.get('dst_path')}"
            elif not in_inbox:
                return False, f"Cannot undo: `{r['name']}` is missing from Inbox"
        rest = group[0][0]
        rest_root = Path(str(rest["dst_path"])) if rest.get("status") == "moved" else inbox / str(rest["name"])
        for _, s in group[1:]:
            base = rest_root / str(s.get("path") or "")
            targets = [base] if s.get("kind") == "folder" else [base / fn for fn in s.get("files") or []]
            for target in targets:
                if target.exists():
                    return False, f"Cannot undo: {target} already exists"

        for r, _ in group:
            if r.get("status") == "moved":
                ok, detail = await self._undo_single_item(r)
                if not ok:
                    return False, detail
        async with self._move_lock:
            for r, s in group:
                self.state.update_by_id(str(r["id"]), split=dump_split({**s, "phase": "merging"}))
            return await self._merge_split_group(
                str(split["id"]),
                "Reverted to Inbox (awaiting manual classification)",
                reason_code="reverted_to_inbox",
            )

    async def _unlink_split_group(
        self,
        group_id: str,
        reason: str,
        *,
        reason_code: str = "",
        reason_params: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        """Symlink mode: drop the links of every part; the original pack never left Inbox."""
        group = self._split_group(group_id)
        if not group or group[0][1].get("kind") != "rest":
            return False, "Split pack record is missing"
        rest = group[0][0]
        pack = str(rest["name"])
        if not (self.cfg.torrent_dir / pack).exists():
            return False, f"Cannot undo: original source `{pack}` is missing from Inbox"
        generated = {MOVARR_META_FILENAME, ".DS_Store", "Thumbs.db", "desktop.ini", ".plexmatch"}
        moved = [r for r, _ in group if r.get("status") == "moved" and os.path.lexists(str(r.get("dst_path") or ""))]
        # Validate every part first so a real file never leaves the pack half undone
        for r in moved:
            for root, _, files in os.walk(str(r["dst_path"])):
                for fn in files:
                    fp = Path(root) / fn
                    if not fp.is_symlink() and fn not in generated:
                        return False, f"Refusing to delete real file inside symlink folder: {fp}"
        for r in moved:
            ok, detail = await self._undo_single_item(r)
            if not ok:
                return False, detail
        for r, _ in group[1:]:
            self.state.delete_by_id(str(r["id"]))
        self.state.update_by_id(
            str(rest["id"]),
            status="pending",
            reason=reason,
            reason_code=reason_code,
            reason_params=reason_params or {},
            dst_path="",
            split="",
        )
        return True, f"Returned `{pack}` to Inbox as one item (pending manual classification)"

    async def _merge_split_group(
        self,
        group_id: str,
        reason: str,
        *,
        reason_code: str = "",
        reason_params: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        """Put pieces waiting in Inbox back into their pack. Safe to repeat; caller holds the move lock."""
        group = self._split_group(group_id)
        if not group or group[0][1].get("kind") != "rest":
            return False, "Split pack record is missing"
        rest = group[0][0]
        pack = str(rest["name"])
        inbox = self.cfg.torrent_dir
        try:
            for r, s in group[1:]:
                name = str(r["name"])
                src = inbox / name
                if src.is_dir():
                    for junk in (MOVARR_META_FILENAME, ".plexmatch"):
                        (src / junk).unlink(missing_ok=True)
                    parent = f"{pack}/{s['path']}" if s.get("path") else pack
                    if s.get("kind") == "folder":
                        await move_within_inbox(self.cfg, name, parent)
                    else:
                        # Files added after the split (e.g. downloaded subtitles) return as well
                        for child in sorted(src.iterdir()):
                            await move_within_inbox(self.cfg, f"{name}/{child.name}", f"{parent}/{child.name}")
                        src.rmdir()
                if r.get("message_id") and self.bot_hub:
                    await self.bot_hub.discord.edit_prompt(
                        int(r["message_id"]), t("bot_source_removed", self.settings.ui_language, name=name)
                    )
                self.state.delete_by_id(str(r["id"]))
        except Exception as exc:
            log.exception("Could not merge split pack %s", pack)
            return False, f"Could not merge `{pack}`: {exc}"
        self.state.update_by_id(
            str(rest["id"]),
            status="pending",
            reason=reason,
            reason_code=reason_code,
            reason_params=reason_params or {},
            split="",
        )
        return True, f"Returned `{pack}` to Inbox as one item (pending manual classification)"

    async def _recover_split_groups(self) -> None:
        """Merge packs whose split or undo was interrupted (e.g. by a restart)."""
        interrupted = {
            str(s["id"]): bool(s.get("links"))
            for s in (load_split(r.get("split")) for r in self.state.list_split_items())
            if s.get("phase")
        }
        for group_id, linked in interrupted.items():
            reason = "Interrupted split was merged back"
            if linked:
                ok, detail = await self._unlink_split_group(group_id, reason, reason_code="split_interrupted")
            else:
                async with self._move_lock:
                    ok, detail = await self._merge_split_group(group_id, reason, reason_code="split_interrupted")
            log.log(logging.INFO if ok else logging.WARNING, "Split recovery: %s", detail)

    async def _prompt_manual(self, name: str, result: Classification) -> None:
        iid = self.state.set(
            name,
            status="pending",
            suggested=result.category,
            locale=result.locale,
            matched_title=result.matched_title,
            tmdb_id=result.tmdb_id,
            imdb_id=result.imdb_id,
            reason=result.reason,
            reason_code=result.reason_code,
            reason_params=result.reason_params,
        )
        if self.bot_hub:
            await self.bot_hub.ask_all(iid, name, result)
        if self.notifier:
            web_url = self.cfg.web_ui_public_url if self.cfg.web_ui_enabled else ""
            body = f"{name}\n{result.case_label} — {result.reason}"
            if web_url:
                body += f"\nClassify in WebUI: {web_url}"
            await self.notifier.notify(
                "pending",
                t("bot_notif_pending_title", self.settings.ui_language),
                body,
                click_url=web_url,
            )

    async def handle_torrent_add(
        self,
        *,
        magnet: str = "",
        torrent_bytes: bytes | None = None,
        filename: str = "",
        backend: str = "",
    ) -> tuple[bool, str]:
        """Shared handler for adding a magnet or .torrent file from WebUI or interactive bots."""
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)
        if not self.downloader:
            return False, "Downloader router not initialized"
        ok, detail = await self.downloader.add_torrent(
            magnet=magnet,
            torrent_bytes=torrent_bytes,
            filename=filename,
            backend=backend,
        )
        if ok:
            self.notify_download_added()
        return ok, detail

    async def handle_item_action(
        self, item_id: str, action: str, category_id: str = ""
    ) -> tuple[bool, str]:
        """Shared manual Move / Ignore handler used by WebUI and all interactive bots."""
        self.settings.reload_if_changed()
        self.state.reload_if_changed()
        rec = self.state.get_by_id(item_id)
        if not rec:
            return False, "Item not found in state"

        name = str(rec.get("name") or "")
        if not name:
            return False, "Item name missing"
        if action == "reclassify":
            return await self.reclassify_item(rec)

        if rec.get("status") == "moved":
            if action == "move":
                return await self.relocate_moved_item(rec, category_id)
            if action == "undo":
                return await self.undo_moved_item(rec)
            if action == "restore_original_name":
                return await self.restore_original_name(rec)
            if action == "reorganize":
                target_cat = (
                    self.settings.get_category(category_id)
                    if category_id
                    else resolve_moved_item_category(rec, self.cfg.media_dir, self.settings.categories)
                )
                if not target_cat:
                    return False, "Could not determine owning category for reorganize"
                return await self.relocate_moved_item(rec, target_cat.id)
            return False, "Item is already moved"

        if action == "ignore":
            self.state.set(name, item_id=item_id, status="ignored")
            if self.bot_hub:
                await self.bot_hub.discord.edit_prompt(
                    rec.get("message_id"),
                    t("bot_ignored", self.settings.ui_language, name=name),
                )
            return True, f"Ignored `{name}`"

        if action == "move":
            if not (self.cfg.torrent_dir / name).exists():
                return False, f"Source item no longer exists in {self.cfg.torrent_dir}"
            cat = self.settings.get_category(category_id)
            if not cat:
                return False, f"Unknown category: {category_id}"
            ok, detail = await self.execute_move(
                name,
                cat.id,
                "Manual selection",
                auto=False,
                locale=rec.get("locale"),
                matched_title=rec.get("matched_title", ""),
                tmdb_id=rec.get("tmdb_id"),
                item_id=item_id,
            )
            if ok and self.bot_hub:
                await self.bot_hub.discord.edit_prompt(
                    rec.get("message_id"),
                    t("bot_moved", self.settings.ui_language, name=name, detail=detail),
                )
            return ok, detail

        return False, f"Unsupported action: {action}"

    async def relocate_moved_item(self, rec: dict[str, Any], category_id: str) -> tuple[bool, str]:
        """Relocate an already-moved item from History to a different category, keeping symlinks & .movarr.json intact."""
        name = str(rec.get("name") or "")
        dst_raw = str(rec.get("dst_path") or "").strip()
        if not name or not dst_raw:
            return False, "Moved item path is missing from history"

        cat = self.settings.get_category(category_id)
        if not cat:
            return False, f"Unknown category: {category_id}"

        current_path = Path(dst_raw)
        if not current_path.exists() and not current_path.is_symlink():
            return False, f"Moved item no longer exists at {current_path}"

        try:
            cur_rel = current_path.relative_to(self.cfg.media_dir)
        except ValueError:
            return False, f"Moved item is outside MEDIA_DIR: {current_path}"

        meta_probe_dir = current_path if current_path.is_dir() else current_path.parent
        meta_probe = read_meta(meta_probe_dir) or {}
        loose_probe = (
            meta_probe.get("files", {}).get(current_path.name, {})
            if (not current_path.is_dir() and isinstance(meta_probe.get("files"), dict))
            else {}
        )
        if not isinstance(loose_probe, dict):
            loose_probe = {}
        probe_year = meta_probe.get("year") if meta_probe.get("year") is not None else loose_probe.get("year")
        probe_lang = str(meta_probe.get("original_language") or loose_probe.get("original_language") or "").strip() or None
        probe_genre = str(meta_probe.get("primary_genre") or loose_probe.get("primary_genre") or "").strip() or None
        probe_orig_title = str(meta_probe.get("original_title") or loose_probe.get("original_title") or "").strip()
        cat_tmdb_lang = cat.effective_tmdb_language(self.cfg.tmdb_language)
        probe_origin_country, locale_str = resolve_meta_country(
            meta_probe,
            loose_entry=loose_probe,
            fallback_locale=str(rec.get("locale") or ""),
            tmdb_language=cat_tmdb_lang,
            home_country=self.settings.home_country,
        )
        locale = locale_str or None
        if cat.has_path_tokens:
            new_rel_dir = render_destination_path(
                cat.folder,
                original_language=probe_lang,
                origin_country=probe_origin_country or None,
                year=int(probe_year) if probe_year else None,
                primary_genre=probe_genre,
                tmdb_language=cat_tmdb_lang,
                home_country=self.settings.home_country,
            ) or cat.base_folder
        else:
            new_rel_dir = cat.resolve_rel_folder(self.cfg.media_dir)
        new_rel_dir = new_rel_dir.strip("/")
        if not new_rel_dir:
            return False, f"Invalid target folder for category {cat.name}"

        async with self._move_lock:
            is_file_entry = current_path.is_file() or current_path.is_symlink()
            parent_dir = current_path.parent
            parent_meta = read_meta(parent_dir) if is_file_entry and parent_dir != self.cfg.media_dir else None
            parent_sources = (
                parent_meta.get("sources")
                if isinstance(parent_meta, dict) and isinstance(parent_meta.get("sources"), list)
                else []
            )
            in_wrapped_folder = bool(is_file_entry and any(get_source_original_name(s) == name for s in parent_sources))

            try:
                # Case 1: Single file inside a multi-file wrapped folder -> separate ONLY this file (+ sidecars)
                if in_wrapped_folder and len(parent_sources) > 1:
                    existing_src = next(
                        (s for s in parent_sources if get_source_original_name(s) == name),
                        {},
                    )
                    sidecars = list((existing_src or {}).get("sidecars") or [])
                    title = str((parent_meta or {}).get("title") or rec.get("matched_title") or "")
                    year = (parent_meta or {}).get("year")
                    tmdb_id = (parent_meta or {}).get("tmdb_id") or rec.get("tmdb_id")
                    imdb_id = str((parent_meta or {}).get("imdb_id") or "")
                    media_type = str((parent_meta or {}).get("media_type") or "")

                    target_dir_rel = Path(new_rel_dir)
                    wrapped_folder_name = ""
                    if cat.wrap_single_files and title:
                        wrapped_folder_name = render_title_folder_name(
                            cat.title_folder_template,
                            title=title,
                            original_title=probe_orig_title,
                            year=year,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            country=str(locale or ""),
                            original_name=name,
                        )
                        if wrapped_folder_name:
                            target_dir_rel = target_dir_rel / wrapped_folder_name

                    await move_media_relative(self.cfg, cur_rel, target_dir_rel)
                    # Only remove source metadata AFTER move succeeds
                    remove_folder_source(parent_dir, name)
                    moved_sidecars: list[str] = []
                    for sub_name in sidecars:
                        sub_src = parent_dir / sub_name
                        if sub_src.exists() or sub_src.is_symlink():
                            try:
                                await move_media_relative(self.cfg, sub_src.relative_to(self.cfg.media_dir), target_dir_rel)
                                moved_sidecars.append(sub_name)
                            except Exception as exc:
                                log.warning("Failed to relocate sidecar %s: %s", sub_name, exc)

                    new_dst_path = self.cfg.media_dir / target_dir_rel / current_path.name
                    if wrapped_folder_name:
                        record_folder_source(
                            self.cfg.media_dir / target_dir_rel,
                            source_name=name,
                            is_file=True,
                            move_backend=self.cfg.move_backend,
                            sidecars=moved_sidecars,
                            category_id=cat.id,
                            media_type=media_type,
                            title=title,
                            original_title=probe_orig_title,
                            year=year,
                            origin_country=probe_origin_country or None,
                            original_language=probe_lang or "",
                            primary_genre=probe_genre or "",
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                        )
                    else:
                        record_loose_file_meta(
                            self.cfg.media_dir / target_dir_rel,
                            current_path.name,
                            move_backend=self.cfg.move_backend,
                            sidecars=moved_sidecars,
                            category_id=cat.id,
                            media_type=media_type,
                            title=title,
                            original_title=probe_orig_title,
                            year=year,
                            origin_country=probe_origin_country or None,
                            original_language=probe_lang or "",
                            primary_genre=probe_genre or "",
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                        )

                    if is_effectively_empty_dir(parent_dir):
                        try:
                            await remove_empty_media_dir(self.cfg, parent_dir.relative_to(self.cfg.media_dir))
                        except Exception as exc:
                            log.warning("Failed to remove empty folder %s: %s", parent_dir, exc)
                    elif dir_has_only_plexmatch_and_junk(parent_dir):
                        log.warning("Keeping empty folder %s because it contains .plexmatch", parent_dir)

                # Case 2: Whole folder OR sole-source wrapped folder -> move entire folder intact (and apply new folder template if enabled)
                elif not is_file_entry or in_wrapped_folder:
                    folder_to_move = parent_dir if in_wrapped_folder else current_path
                    folder_rel = folder_to_move.relative_to(self.cfg.media_dir)
                    existing_meta = read_meta(folder_to_move) or {}
                    title = str(existing_meta.get("title") or rec.get("matched_title") or "")
                    year = existing_meta.get("year")
                    tmdb_id = existing_meta.get("tmdb_id") or rec.get("tmdb_id")
                    imdb_id = str(existing_meta.get("imdb_id") or "")

                    target_folder_name = folder_to_move.name
                    target_parent_rel = Path(new_rel_dir)
                    should_wrap_dir = (not is_file_entry) and (not in_wrapped_folder) and cat.folder_mode == "wrap"
                    should_rename_dir = (
                        (cat.wrap_single_files if in_wrapped_folder else cat.folder_mode == "rename")
                        and bool(title)
                    )
                    if should_wrap_dir and title:
                        rendered = render_title_folder_name(
                            cat.title_folder_template,
                            title=title,
                            year=year,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            country=str(locale or ""),
                            original_name=name,
                        )
                        if rendered:
                            target_parent_rel = target_parent_rel / rendered
                    elif should_rename_dir:
                        rendered = render_title_folder_name(
                            cat.title_folder_template,
                            title=title,
                            year=year,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            country=str(locale or ""),
                            original_name=name,
                        )
                        if rendered:
                            target_folder_name = rendered

                    if (
                        folder_rel.parent.as_posix().strip("/") == target_parent_rel.as_posix().strip("/")
                        and target_folder_name == folder_to_move.name
                    ):
                        return True, f"Already in `{target_parent_rel.as_posix().strip('/')}/{target_folder_name}`"

                    await move_media_relative(
                        self.cfg, folder_rel, target_parent_rel, target_name=target_folder_name
                    )
                    moved_folder = self.cfg.media_dir / target_parent_rel / target_folder_name
                    new_dst_path = (moved_folder / current_path.name) if in_wrapped_folder else moved_folder
                    if should_wrap_dir and target_parent_rel != Path(new_rel_dir):
                        series_dir = self.cfg.media_dir / target_parent_rel
                        removed_src, _ = remove_folder_source(moved_folder, name)
                        record_folder_source(
                            series_dir,
                            source_name=name,
                            is_file=False,
                            move_backend=self.cfg.move_backend,
                            category_id=cat.id,
                            media_type=str(existing_meta.get("media_type") or ""),
                            title=title,
                            year=year,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            wrapped_folder=True,
                            leaf_name=target_folder_name,
                            split=load_split((removed_src or {}).get("split") or rec.get("split")),
                        )
                    else:
                        meta = read_meta(moved_folder)
                        if meta and isinstance(meta.get("sources"), list):
                            for src in meta["sources"]:
                                if get_source_original_name(src) == name:
                                    record_folder_source(
                                        moved_folder,
                                        source_name=name,
                                        is_file=bool(src.get("is_file", False)),
                                        move_backend=str(src.get("move_backend") or self.cfg.move_backend),
                                        sidecars=src.get("sidecars"),
                                        category_id=cat.id,
                                        media_type=str(meta.get("media_type") or ""),
                                        title=str(meta.get("title") or ""),
                                        year=meta.get("year"),
                                        tmdb_id=meta.get("tmdb_id"),
                                        imdb_id=str(meta.get("imdb_id") or ""),
                                    )
                                    break

                # Case 3: Loose unwrapped file -> move file (+ sidecars) and migrate bucket-level .movarr.json['files']
                else:
                    old_entry = dict(loose_probe)
                    sidecars = list(old_entry.get("sidecars") or [])
                    title = str(old_entry.get("title") or rec.get("matched_title") or "")
                    year = old_entry.get("year")
                    tmdb_id = old_entry.get("tmdb_id") or rec.get("tmdb_id")
                    imdb_id = str(old_entry.get("imdb_id") or "")
                    media_type = str(old_entry.get("media_type") or "")

                    target_dir_rel = Path(new_rel_dir)
                    wrapped_folder_name = ""
                    if cat.wrap_single_files and title:
                        wrapped_folder_name = render_title_folder_name(
                            cat.title_folder_template,
                            title=title,
                            original_title=probe_orig_title,
                            year=year,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            country=str(locale or ""),
                            original_name=name,
                        )
                        if wrapped_folder_name:
                            target_dir_rel = target_dir_rel / wrapped_folder_name

                    if cur_rel.parent.as_posix().strip("/") == target_dir_rel.as_posix().strip("/"):
                        return True, f"Already in `{target_dir_rel.as_posix().strip('/')}`"

                    await move_media_relative(self.cfg, cur_rel, target_dir_rel)
                    # Only pop old loose metadata AFTER move succeeds
                    pop_loose_file_meta(parent_dir, current_path.name)
                    moved_sidecars = []
                    for sub_name in sidecars:
                        sub_src = parent_dir / sub_name
                        if sub_src.exists() or sub_src.is_symlink():
                            try:
                                await move_media_relative(self.cfg, sub_src.relative_to(self.cfg.media_dir), target_dir_rel)
                                moved_sidecars.append(sub_name)
                            except Exception as exc:
                                log.warning("Failed to relocate sidecar %s: %s", sub_name, exc)

                    new_dst_path = self.cfg.media_dir / target_dir_rel / current_path.name
                    if wrapped_folder_name:
                        record_folder_source(
                            self.cfg.media_dir / target_dir_rel,
                            source_name=name,
                            is_file=True,
                            move_backend=str(old_entry.get("move_backend") or self.cfg.move_backend),
                            sidecars=moved_sidecars,
                            category_id=cat.id,
                            media_type=media_type,
                            title=title,
                            original_title=probe_orig_title,
                            year=year,
                            origin_country=probe_origin_country or None,
                            original_language=probe_lang or "",
                            primary_genre=probe_genre or "",
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                        )
                    else:
                        record_loose_file_meta(
                            self.cfg.media_dir / target_dir_rel,
                            current_path.name,
                            move_backend=str(old_entry.get("move_backend") or self.cfg.move_backend),
                            sidecars=moved_sidecars,
                            category_id=cat.id,
                            media_type=media_type,
                            title=title,
                            original_title=probe_orig_title,
                            year=year,
                            origin_country=probe_origin_country or None,
                            original_language=probe_lang or "",
                            primary_genre=probe_genre or "",
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                        )
            except Exception as exc:
                return False, f"Relocate failed: {exc}"

            self.state.set(
                name,
                item_id=str(rec.get("id") or "") or None,
                status="moved",
                category=new_rel_dir,
                dst_path=str(new_dst_path),
            )
            if self.http_session is not None and self.settings.integration_enabled("plex"):
                if any(m["category_id"] == cat.id for m in self.settings.plex_tv_sync_mappings()):
                    await sync_plex_locations(self.cfg, self.settings, self.http_session)
                await refresh_plex_path(self.cfg, self.http_session, new_rel_dir)

            return True, f"Relocated `{name}` → `{new_rel_dir}`"

    async def undo_moved_item(self, rec: dict[str, Any]) -> tuple[bool, str]:
        """Undo a completed move; pieces of a split mixed pack return together and are merged back."""
        if load_split(rec.get("split")):
            return await self._undo_split_group(rec)
        return await self._undo_single_item(rec)

    async def _undo_single_item(self, rec: dict[str, Any]) -> tuple[bool, str]:
        """Undo a completed move: restore item to INBOX_DIR (or remove symlinks) and return to pending manual status."""
        name = str(rec.get("name") or "").strip()
        dst_raw = str(rec.get("dst_path") or "").strip()
        if not name or not dst_raw:
            return False, "Moved item path is missing from history"

        current_path = Path(dst_raw)
        if not current_path.exists() and not current_path.is_symlink():
            return False, f"Moved item no longer exists at {current_path}"

        try:
            cur_rel = current_path.relative_to(self.cfg.media_dir)
        except ValueError:
            return False, f"Item path is outside MEDIA_DIR: {current_path}"

        split = load_split(rec.get("split"))
        # Linked parts of a split pack all point into the original pack folder
        inbox_target = self.cfg.torrent_dir / (str(split["pack"]) if split.get("links") else name)
        parent_dir = current_path.parent
        is_file_entry = current_path.is_file() or current_path.is_symlink()

        parent_meta = read_meta(parent_dir) or {}
        parent_sources = parent_meta.get("sources") if isinstance(parent_meta.get("sources"), list) else []
        matched_src = next(
            (s for s in parent_sources if get_source_original_name(s) == name),
            None,
        )
        folder_meta = (read_meta(current_path) or {}) if current_path.is_dir() and not current_path.is_symlink() else {}
        folder_sources = folder_meta.get("sources") if isinstance(folder_meta.get("sources"), list) else []
        matched_folder_src = next(
            (s for s in folder_sources if get_source_original_name(s) == name),
            None,
        )
        loose_entry = (
            parent_meta["files"].get(current_path.name)
            if isinstance(parent_meta.get("files"), dict) and is_file_entry
            else None
        )
        sidecars: list[str] = []
        recorded_backend = ""
        if isinstance(matched_src, dict):
            sidecars = list(matched_src.get("sidecars") or [])
            recorded_backend = str(matched_src.get("move_backend") or "")
        elif isinstance(loose_entry, dict):
            sidecars = list(loose_entry.get("sidecars") or [])
            recorded_backend = str(loose_entry.get("move_backend") or "")
        elif isinstance(matched_folder_src, dict):
            recorded_backend = str(matched_folder_src.get("move_backend") or "")

        is_symlink_entry = (
            self.cfg.move_backend == "symlink"
            or recorded_backend == "symlink"
            or current_path.is_symlink()
        )
        old_cat = resolve_moved_item_category(rec, self.cfg.media_dir, self.settings.categories)
        old_rel_dir = cur_rel.parent.as_posix().strip("/")

        async with self._move_lock:
            try:
                # Case 1: Symlink mode -> original stays in Inbox; remove only symlinks & Movarr metadata in MEDIA_DIR
                if is_symlink_entry:
                    if not inbox_target.exists():
                        return False, f"Cannot undo symlink: original source is missing from Inbox ({inbox_target})"
                    if is_file_entry:
                        if not current_path.is_symlink():
                            return False, f"Refusing to delete non-symlink file in symlink undo: {current_path}"
                        current_path.unlink()
                        for sub_name in sidecars:
                            sub_p = parent_dir / sub_name
                            if sub_p.is_symlink():
                                try:
                                    sub_p.unlink()
                                except OSError:
                                    pass
                        if matched_src is not None:
                            remove_folder_source(parent_dir, name)
                        elif loose_entry is not None:
                            pop_loose_file_meta(parent_dir, current_path.name)
                        if parent_dir != self.cfg.media_dir:
                            if is_effectively_empty_dir(parent_dir):
                                await remove_empty_media_dir(self.cfg, parent_dir.relative_to(self.cfg.media_dir))
                            elif dir_has_only_plexmatch_and_junk(parent_dir):
                                log.warning("Keeping empty folder %s because it contains .plexmatch", parent_dir)
                    else:
                        for root_s, _, files_s in os.walk(current_path):
                            for fn in files_s:
                                fp = Path(root_s) / fn
                                if not fp.is_symlink() and fn not in (MOVARR_META_FILENAME, ".DS_Store", "Thumbs.db", "desktop.ini", ".plexmatch"):
                                    return False, f"Refusing to delete real file inside symlink folder: {fp}"
                        for root_s, dirs_s, files_s in os.walk(current_path, topdown=False):
                            r_p = Path(root_s)
                            for fn in files_s:
                                fp = r_p / fn
                                if fp.is_symlink() or fn in (MOVARR_META_FILENAME, ".DS_Store", "Thumbs.db", "desktop.ini"):
                                    fp.unlink()
                            for dn in dirs_s:
                                dp = r_p / dn
                                if is_effectively_empty_dir(dp):
                                    await remove_empty_media_dir(self.cfg, dp.relative_to(self.cfg.media_dir))
                        if is_effectively_empty_dir(current_path):
                            await remove_empty_media_dir(self.cfg, cur_rel)
                        elif dir_has_only_plexmatch_and_junk(current_path):
                            log.warning("Keeping empty folder %s because it contains .plexmatch", current_path)

                # Case 2: Physical move backend (local / ssh_linux / ssh_windows) -> move back to INBOX_DIR
                else:
                    if inbox_target.exists() or inbox_target.is_symlink():
                        return False, f"Cannot undo: `{name}` already exists in Inbox"

                    await move_media_to_inbox(self.cfg, cur_rel, name)
                    if is_file_entry:
                        for sub_name in sidecars:
                            sub_src = parent_dir / sub_name
                            sub_dst = self.cfg.torrent_dir / sub_name
                            if (sub_src.exists() or sub_src.is_symlink()) and not sub_dst.exists() and not sub_dst.is_symlink():
                                try:
                                    await move_media_to_inbox(self.cfg, sub_src.relative_to(self.cfg.media_dir), sub_name)
                                except Exception as exc:
                                    log.warning("Failed to restore sidecar %s to Inbox: %s", sub_name, exc)
                        if matched_src is not None:
                            remove_folder_source(parent_dir, name)
                        elif loose_entry is not None:
                            pop_loose_file_meta(parent_dir, current_path.name)
                        if parent_dir != self.cfg.media_dir:
                            if is_effectively_empty_dir(parent_dir):
                                await remove_empty_media_dir(self.cfg, parent_dir.relative_to(self.cfg.media_dir))
                            elif dir_has_only_plexmatch_and_junk(parent_dir):
                                log.warning("Keeping empty folder %s because it contains .plexmatch", parent_dir)
                    else:
                        restored_meta = inbox_target / MOVARR_META_FILENAME
                        if restored_meta.is_file():
                            try:
                                restored_meta.unlink()
                            except OSError:
                                pass
                        if matched_src is not None:
                            remove_folder_source(parent_dir, name)
                        if parent_dir != self.cfg.media_dir:
                            if is_effectively_empty_dir(parent_dir):
                                await remove_empty_media_dir(self.cfg, parent_dir.relative_to(self.cfg.media_dir))
                            elif dir_has_only_plexmatch_and_junk(parent_dir):
                                log.warning("Keeping empty folder %s because it contains .plexmatch", parent_dir)

                # Return DB record to pending manual classification (60s scan skips tracked pending rows)
                self.state.set(
                    name,
                    item_id=str(rec.get("id") or "") or None,
                    status="pending",
                    category="",
                    suggested=old_cat.name if old_cat else str(rec.get("suggested") or ""),
                    locale=rec.get("locale"),
                    matched_title=str(rec.get("matched_title") or ""),
                    tmdb_id=rec.get("tmdb_id"),
                    imdb_id=str(rec.get("imdb_id") or ""),
                    src_path=str(inbox_target),
                    dst_path="",
                    reason="Reverted to Inbox (awaiting manual classification)",
                    reason_code="reverted_to_inbox",
                )

                if old_rel_dir and self.http_session is not None and self.settings.integration_enabled("plex"):
                    try:
                        await refresh_plex_path(self.cfg, self.http_session, old_rel_dir)
                    except Exception as exc:
                        log.warning("Plex refresh after undo failed: %s", exc)

                return True, f"Returned `{name}` to Inbox (pending manual classification)"
            except Exception as exc:
                log.exception("Undo failed for %s", name)
                return False, str(exc)

    async def restore_original_name(self, rec: dict[str, Any]) -> tuple[bool, str]:
        """Rename a moved folder back to its recorded original_name from .movarr.json."""
        rec_id = str(rec.get("id") or "").strip()
        dst_raw = str(rec.get("dst_path") or "").strip()
        if not dst_raw:
            return False, "Missing destination path"
        current_path = Path(dst_raw)
        if not current_path.is_dir() or current_path.is_symlink():
            return False, "Target is not an accessible directory"
        try:
            cur_rel = current_path.relative_to(self.cfg.media_dir)
        except ValueError:
            return False, "Destination path is outside MEDIA_DIR"

        meta = read_meta(current_path) or {}
        sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
        if len(sources) != 1 or not isinstance(sources[0], dict):
            return False, "Original folder name is not uniquely recorded in .movarr.json"
        src_entry = sources[0]
        if src_entry.get("is_file") or src_entry.get("wrapped_folder"):
            return False, "Cannot restore folder name on wrapped file or series folder"
        orig_name = get_source_original_name(src_entry)
        if not orig_name or "/" in orig_name or "\\" in orig_name or orig_name in (".", ".."):
            return False, "Invalid original_name recorded in .movarr.json"
        if current_path.name == orig_name:
            return False, "Folder already has its original name"

        target_path = current_path.parent / orig_name
        if target_path.exists() or target_path.is_symlink():
            return False, f"Target folder already exists: {orig_name}"

        old_name = current_path.name
        async with self._move_lock:
            try:
                await move_media_relative(self.cfg, cur_rel, cur_rel.parent, target_name=orig_name)
                if rec_id:
                    self.state.update_by_id(rec_id, dst_path=str(target_path))
            except Exception as exc:
                return False, f"Restore original name failed: {exc}"

        if self.http_session is not None and self.settings.integration_enabled("plex"):
            try:
                rel_parent = target_path.parent.relative_to(self.cfg.media_dir).as_posix()
                await refresh_plex_path(self.cfg, self.http_session, rel_parent)
            except Exception as exc:
                log.warning("Plex refresh after restore_original_name failed: %s", exc)

        log.info("Restored original folder name: '%s' -> '%s'", old_name, orig_name)
        return True, f"Restored folder name: '{old_name}' -> '{orig_name}'"

    async def reclassify_item(self, rec: dict[str, Any]) -> tuple[bool, str]:
        """Re-run classification on a single Queue or History item and refresh its metadata/location."""
        name = str(rec.get("name") or "").strip()
        if not name:
            return False, "Item name missing"

        # Ensure metadata/AI routers are available
        session_owned = False
        session = self.http_session
        if session is None:
            session = aiohttp.ClientSession()
            session_owned = True
        tmdb = self.tmdb or build_metadata_router(self.cfg, self.settings, session)
        gemini = self.ai or AIDecisionRouter(self.cfg, self.settings, session)

        try:
            # Case 1: History moved item -> classify on disk, refresh .movarr.json & DB, and relocate if needed
            if rec.get("status") == "moved":
                dst_raw = str(rec.get("dst_path") or "").strip()
                cur_path = Path(dst_raw) if dst_raw else None
                if not cur_path or (not cur_path.exists() and not cur_path.is_symlink()):
                    return False, f"Moved item not found on disk: {dst_raw}"

                res = await classify_item(cur_path, self.cfg, self.settings, tmdb, gemini)
                if not res.category:
                    return False, f"Could not classify `{name}`: {res.reason}"

                country_val = res.country or (res.locale or "")
                is_dir = cur_path.is_dir()
                if is_dir:
                    record_folder_source(
                        cur_path,
                        source_name=name,
                        is_file=False,
                        move_backend=self.cfg.move_backend,
                        category_id=res.category,
                        media_type=res.media_type,
                        title=res.matched_title,
                        original_title=res.original_title,
                        year=res.year,
                        origin_country=res.origin_country or normalize_origin_country(fallback_country=country_val) or None,
                        original_language=res.original_language,
                        primary_genre=res.primary_genre,
                        tmdb_id=res.tmdb_id,
                        imdb_id=res.imdb_id,
                    )
                else:
                    parent_meta = read_meta(cur_path.parent) or {}
                    parent_sources = parent_meta.get("sources") if isinstance(parent_meta.get("sources"), list) else []
                    if any(get_source_original_name(s) == name for s in parent_sources):
                        record_folder_source(
                            cur_path.parent,
                            source_name=name,
                            is_file=True,
                            move_backend=self.cfg.move_backend,
                            category_id=res.category,
                            media_type=res.media_type,
                            title=res.matched_title,
                            original_title=res.original_title,
                            year=res.year,
                            origin_country=res.origin_country or normalize_origin_country(fallback_country=country_val) or None,
                            original_language=res.original_language,
                            primary_genre=res.primary_genre,
                            tmdb_id=res.tmdb_id,
                            imdb_id=res.imdb_id,
                        )
                    else:
                        record_loose_file_meta(
                            cur_path.parent,
                            cur_path.name,
                            move_backend=self.cfg.move_backend,
                            category_id=res.category,
                            media_type=res.media_type,
                            title=res.matched_title,
                            original_title=res.original_title,
                            year=res.year,
                            origin_country=res.origin_country or normalize_origin_country(fallback_country=country_val) or None,
                            original_language=res.original_language,
                            primary_genre=res.primary_genre,
                            tmdb_id=res.tmdb_id,
                            imdb_id=res.imdb_id,
                        )

                rec_id = str(rec.get("id") or "") or None
                self.state.set(
                    name,
                    item_id=rec_id,
                    status="moved",
                    locale=res.locale or (res.origin_country[0] if res.origin_country else None),
                    matched_title=res.matched_title,
                    tmdb_id=res.tmdb_id,
                    imdb_id=res.imdb_id,
                    reason=res.reason,
                    reason_code=res.reason_code,
                    reason_params=res.reason_params,
                )
                updated_rec = (self.state.get_by_id(rec_id) if rec_id else None) or rec
                ok, detail = await self.relocate_moved_item(updated_rec, res.category)
                return ok, f"Reclassified ({res.reason}) — {detail}"

            # Case 2: Queue / non-moved item in INBOX_DIR -> run full classify flow (auto-move on match, else refresh pending)
            rec_id = str(rec.get("id") or "") or None
            inbox_path = self.cfg.torrent_dir / name
            if not inbox_path.exists():
                return False, f"Source item no longer exists in {self.cfg.torrent_dir}"
            # An already split pack keeps its pieces; only untouched packs may be split here
            res = await classify_item(
                inbox_path, self.cfg, self.settings, tmdb, gemini, allow_split=not rec.get("split")
            )
            if res.action == "auto" and res.split_pieces:
                ok, detail = await self.execute_split(name, res, item_id=rec_id)
                return ok, f"Reclassified ({res.reason}) — {detail}"
            if res.action == "auto" and res.category:
                self._stability.forget(name)
                ok, detail = await self.execute_move(
                    name,
                    res.category,
                    res.reason,
                    auto=True,
                    locale=res.locale,
                    matched_title=res.matched_title,
                    original_title=res.original_title,
                    year=res.year,
                    media_type=res.media_type,
                    country=res.country,
                    origin_country=res.origin_country,
                    original_language=res.original_language,
                    primary_genre=res.primary_genre,
                    tmdb_id=res.tmdb_id,
                    imdb_id=res.imdb_id,
                    dest_rel_dir=res.dest_rel_dir,
                    item_id=rec_id,
                )
                if ok:
                    if self.bot_hub and rec.get("message_id"):
                        await self.bot_hub.discord.edit_prompt(
                            rec.get("message_id"),
                            t("bot_moved", self.settings.ui_language, name=name, detail=detail),
                        )
                    return True, f"Reclassified & moved ({res.reason}) — {detail}"
                self.state.set(
                    name,
                    item_id=rec_id,
                    status="pending",
                    suggested=res.category,
                    locale=res.locale or (res.origin_country[0] if res.origin_country else None),
                    matched_title=res.matched_title,
                    tmdb_id=res.tmdb_id,
                    imdb_id=res.imdb_id,
                    reason=f"{res.reason} — {_summarize_error_detail(detail)[0]}",
                    reason_code="move_failed",
                    reason_params={
                        "summary": _summarize_error_detail(detail)[0],
                        **({"detail": _summarize_error_detail(detail)[1]} if _summarize_error_detail(detail)[1] else {}),
                    },
                )
                return False, f"Reclassified `{name}` but move failed: {_summarize_error_detail(detail)[0]}"

            self.state.set(
                name,
                item_id=rec_id,
                status="pending",
                suggested=res.category or "",
                locale=res.locale or (res.origin_country[0] if res.origin_country else None),
                matched_title=res.matched_title,
                tmdb_id=res.tmdb_id,
                imdb_id=res.imdb_id,
                reason=res.reason,
                reason_code=res.reason_code,
                reason_params=res.reason_params,
            )
            return True, f"Reclassified `{name}`: {res.reason}"
        finally:
            if session_owned:
                await session.close()
