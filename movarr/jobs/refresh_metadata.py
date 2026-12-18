"""Refresh Metadata job: re-fetch TMDB/IMDb/AI metadata for tracked items without moving files."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import aiohttp

from ..classifiers import AIDecisionRouter, build_metadata_router, classify_item
from ..core.config import Config, SettingsStore
from ..core.media_meta import (
    get_source_original_name,
    is_meta_incomplete,
    is_meta_unmatched,
    normalize_origin_country,
    read_meta,
    record_folder_source,
    record_loose_file_meta,
    resolve_moved_item_category,
)
from ..core.state import StateStore
from .base import (
    BaseJob,
    DryRunClassificationCache,
    JobRunContext,
    build_result_groups,
    make_path_cache_key,
    make_result_group,
    make_settings_fingerprint,
)


class RefreshMetadataJob(BaseJob):
    """Re-fetch external metadata for tracked library items and refresh .movarr.json & DB without moving files."""

    supports_dry_run = True
    option_flags = [
        {
            "key": "incomplete_only",
            "label": "Only refresh incomplete metadata items",
            "default": True,
        },
        {
            "key": "unmatched_only",
            "label": "Only refresh not-matched items (no TMDB/IMDb ID)",
            "default": False,
        },
        {
            "key": "category_ids",
            "type": "categories",
            "label": "Target Categories",
            "default": [],
        },
    ]

    def __init__(self, cfg: Config, settings: SettingsStore, state: StateStore) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state
        self._dry_run_cache = DryRunClassificationCache(ttl_sec=600.0)

    def dry_run_cache_status(self) -> dict[str, Any] | None:
        self.settings.reload_if_changed()
        return self._dry_run_cache.status(make_settings_fingerprint(self.settings))

    @property
    def id(self) -> str:
        return "refresh_metadata"

    @property
    def name(self) -> str:
        return "Refresh Metadata"

    @property
    def description(self) -> str:
        return (
            "Re-query configured metadata/AI classifiers for tracked media items to refresh "
            ".movarr.json and movarr.db records without moving or renaming any files."
        )

    async def run(
        self,
        ctx: JobRunContext,
        *,
        dry_run: bool = False,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)
        self.state.reload_if_changed()

        opts = options or {}
        incomplete_only = bool(opts.get("incomplete_only", True))
        unmatched_only = bool(opts.get("unmatched_only", False))
        raw_cat_ids = opts.get("category_ids")
        target_cat_ids = (
            {str(c).strip() for c in raw_cat_ids if str(c).strip()}
            if isinstance(raw_cat_ids, list)
            else set()
        )
        media_dir = self.cfg.media_dir

        if not media_dir.is_dir():
            raise RuntimeError(f"Media folder not accessible: {media_dir}")

        ctx.set_progress(0, 0, stage="Scanning", detail=str(media_dir))
        moved_rows = self.state.list_items(status="moved")

        targets: list[tuple[dict[str, Any], Path, Any]] = []
        for rec in moved_rows:
            dst_raw = str(rec.get("dst_path") or "").strip()
            if not dst_raw:
                continue
            dst_path = Path(dst_raw)
            if not dst_path.exists() and not dst_path.is_symlink():
                continue
            try:
                dst_path.relative_to(media_dir)
            except ValueError:
                continue
            cat = resolve_moved_item_category(rec, media_dir, self.settings.categories)
            if not cat or cat.is_adult_category or not cat.tmdb_rule.enabled:
                continue
            if target_cat_ids and cat.id not in target_cat_ids:
                continue
            if incomplete_only or unmatched_only:
                is_inc = is_meta_incomplete(rec, media_dir, cat=cat) if incomplete_only else False
                is_unm = is_meta_unmatched(rec, media_dir, cat=cat) if unmatched_only else False
                if not (is_inc or is_unm):
                    continue
            targets.append((rec, dst_path, cat))

        total = len(targets)
        cat_desc = ",".join(sorted(target_cat_ids)) if target_cat_ids else "all"
        ctx.log(
            "INFO",
            f"Found {total} tracked item(s) to refresh metadata (incomplete_only={incomplete_only}, unmatched_only={unmatched_only}, categories={cat_desc})",
        )
        ctx.set_progress(0, total, stage="Refreshing", detail="")

        refreshed = 0
        unchanged = 0
        skipped = 0
        errors = 0
        cache_hits = 0
        settings_fp = make_settings_fingerprint(self.settings)
        updated_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []
        error_items: list[dict[str, str]] = []

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)
            ai = AIDecisionRouter(self.cfg, self.settings, session)

            for idx, (rec, dst_path, cat) in enumerate(targets, start=1):
                name = str(rec.get("name") or dst_path.name).strip()
                rel_str = dst_path.relative_to(media_dir).as_posix()
                ctx.set_progress(idx - 1, total, stage="Refreshing", detail=rel_str)

                try:
                    is_dir = dst_path.is_dir()
                    was_incomplete = is_meta_incomplete(rec, media_dir, cat=cat)
                    if is_dir:
                        prev_meta = read_meta(dst_path) or {}
                    else:
                        parent_meta = read_meta(dst_path.parent) or {}
                        parent_sources = parent_meta.get("sources") if isinstance(parent_meta.get("sources"), list) else []
                        if any(get_source_original_name(s) == name for s in parent_sources):
                            prev_meta = parent_meta
                        else:
                            files_map = parent_meta.get("files") if isinstance(parent_meta.get("files"), dict) else {}
                            entry_meta = files_map.get(dst_path.name)
                            prev_meta = entry_meta if isinstance(entry_meta, dict) else {}

                    cache_key = make_path_cache_key(dst_path, settings_fp, extra=cat.id)
                    cached_res = None if dry_run else self._dry_run_cache.pop(cache_key)
                    if cached_res is not None:
                        res = cached_res
                        cache_hits += 1
                    else:
                        res = await classify_item(dst_path, self.cfg, self.settings, tmdb, ai)
                        if cat and res.tmdb_id and res.media_type in ("movie", "tv"):
                            res_cat = self.settings.get_category(res.category) if res.category else None
                            res_lang = res_cat.effective_tmdb_language(self.cfg.tmdb_language) if res_cat else self.cfg.tmdb_language
                            cat_lang = cat.effective_tmdb_language(self.cfg.tmdb_language)
                            if cat_lang.lower() != (res_lang or "").strip().lower():
                                localized_title = await tmdb.fetch_localized_title(res.media_type, int(res.tmdb_id), cat_lang)
                                if localized_title:
                                    res.matched_title = localized_title
                        if dry_run:
                            self._dry_run_cache.put(cache_key, res)
                    has_match = bool(res.tmdb_id or res.imdb_id or res.matched_title or res.origin_country)
                    if not has_match:
                        skipped += 1
                        ctx.inc_metric("skipped")
                        skipped_items.append({"path": rel_str, "case": res.case_label, "reason": res.reason})
                        ctx.log("INFO", f"[SKIP] {rel_str} ({res.reason})")
                        ctx.set_progress(idx, total, stage="Refreshing", detail=rel_str)
                        continue

                    resolved_oc = (
                        res.origin_country
                        or normalize_origin_country(fallback_country=res.country or (res.locale or ""))
                        or None
                    )
                    target_locale = res.locale or (resolved_oc[0] if resolved_oc else None)

                    # Compute concise field-level diff (old -> new)
                    changes: list[str] = []
                    old_title = str(prev_meta.get("title") or rec.get("matched_title") or "").strip()
                    new_title = str(res.matched_title or "").strip()
                    if old_title != new_title:
                        changes.append(f"title: {old_title or '-'} → {new_title or '-'}")

                    old_year = prev_meta.get("year")
                    if old_year != res.year:
                        changes.append(f"year: {old_year or '-'} → {res.year or '-'}")

                    old_oc = normalize_origin_country(prev_meta.get("origin_country") if isinstance(prev_meta.get("origin_country"), list) else None)
                    new_oc = resolved_oc or []
                    if old_oc != new_oc:
                        changes.append(f"country: {','.join(old_oc) or '-'} → {','.join(new_oc) or '-'}")

                    old_lang = str(prev_meta.get("original_language") or "").strip()
                    new_lang = str(res.original_language or "").strip()
                    if old_lang != new_lang:
                        changes.append(f"lang: {old_lang or '-'} → {new_lang or '-'}")

                    old_tmdb = prev_meta.get("tmdb_id") if prev_meta.get("tmdb_id") is not None else rec.get("tmdb_id")
                    if old_tmdb != res.tmdb_id:
                        changes.append(f"tmdb: {old_tmdb or '-'} → {res.tmdb_id or '-'}")

                    old_imdb = str(prev_meta.get("imdb_id") or rec.get("imdb_id") or "").strip()
                    new_imdb = str(res.imdb_id or "").strip()
                    if old_imdb != new_imdb:
                        changes.append(f"imdb: {old_imdb or '-'} → {new_imdb or '-'}")

                    old_db_locale = str(rec.get("locale") or "").strip()
                    new_db_locale = str(target_locale or "").strip()
                    if old_db_locale != new_db_locale and not any(c.startswith("country:") for c in changes):
                        changes.append(f"locale: {old_db_locale or '-'} → {new_db_locale or '-'}")

                    if was_incomplete:
                        changes.append("meta: incomplete → complete")

                    if not changes:
                        unchanged += 1
                        ctx.inc_metric("unchanged")
                        ctx.log("INFO", f"[UNCHANGED] {rel_str} ({res.reason})")
                        ctx.set_progress(idx, total, stage="Refreshing", detail=rel_str)
                        continue

                    if not dry_run:
                        if is_dir:
                            record_folder_source(
                                dst_path,
                                source_name=name,
                                is_file=False,
                                move_backend=self.cfg.move_backend,
                                category_id=cat.id,
                                media_type=res.media_type,
                                title=res.matched_title,
                                original_title=res.original_title,
                                year=res.year,
                                origin_country=resolved_oc,
                                original_language=res.original_language,
                                primary_genre=res.primary_genre,
                                tmdb_id=res.tmdb_id,
                                imdb_id=res.imdb_id,
                                incomplete=False,
                            )
                        else:
                            parent_meta = read_meta(dst_path.parent) or {}
                            parent_sources = parent_meta.get("sources") if isinstance(parent_meta.get("sources"), list) else []
                            if any(get_source_original_name(s) == name for s in parent_sources):
                                record_folder_source(
                                    dst_path.parent,
                                    source_name=name,
                                    is_file=True,
                                    move_backend=self.cfg.move_backend,
                                    category_id=cat.id,
                                    media_type=res.media_type,
                                    title=res.matched_title,
                                    original_title=res.original_title,
                                    year=res.year,
                                    origin_country=resolved_oc,
                                    original_language=res.original_language,
                                    primary_genre=res.primary_genre,
                                    tmdb_id=res.tmdb_id,
                                    imdb_id=res.imdb_id,
                                    incomplete=False,
                                )
                            else:
                                record_loose_file_meta(
                                    dst_path.parent,
                                    dst_path.name,
                                    move_backend=self.cfg.move_backend,
                                    category_id=cat.id,
                                    media_type=res.media_type,
                                    title=res.matched_title,
                                    original_title=res.original_title,
                                    year=res.year,
                                    origin_country=resolved_oc,
                                    original_language=res.original_language,
                                    primary_genre=res.primary_genre,
                                    tmdb_id=res.tmdb_id,
                                    imdb_id=res.imdb_id,
                                    incomplete=False,
                                )

                        self.state.set(
                            name,
                            item_id=str(rec.get("id") or "") or None,
                            status="moved",
                            locale=target_locale,
                            matched_title=res.matched_title,
                            tmdb_id=res.tmdb_id,
                            imdb_id=res.imdb_id,
                            reason=res.reason,
                        )

                    refreshed += 1
                    ctx.inc_metric("planned" if dry_run else "refreshed")
                    tag = "PLAN" if dry_run else "REFRESHED"
                    diff_str = " · ".join(changes)
                    updated_items.append({"src": rel_str, "dst": diff_str, "reason": res.reason})
                    ctx.log("INFO", f"[{tag}] {rel_str} | {diff_str} ({res.reason})")
                except Exception as exc:
                    errors += 1
                    ctx.inc_metric("errors")
                    ctx.log("ERROR", f"[ERROR] {rel_str}: {exc}")
                    error_items.append({"path": rel_str, "case": "Refresh Error", "reason": str(exc)})

                ctx.set_progress(idx, total, stage="Refreshing", detail=rel_str)
                await asyncio.sleep(0)

        if cache_hits:
            ctx.log("INFO", f"Reused {cache_hits} cached dry-run classification result(s)")
        mode_lbl = "Dry-run complete" if dry_run else "Refresh Metadata complete"
        change_lbl = "planned" if dry_run else "refreshed"
        summary = f"{mode_lbl}: {refreshed} {change_lbl}, {unchanged} unchanged, {skipped} skipped, {errors} errors"
        return {
            "summary": summary,
            "metrics": {
                "scanned": total,
                "refreshed": refreshed,
                "unchanged": unchanged,
                "skipped": skipped,
                "errors": errors,
            },
            "moved_items": updated_items[:200],
            "skipped_items": skipped_items[:200],
            "error_items": error_items[:200],
            "groups": build_result_groups(
                make_result_group(
                    "planned_changes" if dry_run else "refreshed_items",
                    updated_items[:200],
                    kind="changes",
                ),
                make_result_group("error_items", error_items[:200], kind="issues", tone="danger"),
                make_result_group("skipped_items", skipped_items[:200], kind="issues", tone="warn"),
            ),
        }
