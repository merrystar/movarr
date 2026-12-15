"""Refresh Metadata job: re-fetch TMDB/IMDb/AI metadata for tracked items without moving files."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import aiohttp

from ..classifiers import AIDecisionRouter, build_metadata_router, classify_item
from ..core.config import Config, SettingsStore
from ..core.media_meta import (
    is_meta_incomplete,
    normalize_origin_country,
    read_meta,
    record_folder_source,
    record_loose_file_meta,
    resolve_moved_item_category,
)
from ..core.state import StateStore
from .base import BaseJob, JobRunContext


class RefreshMetadataJob(BaseJob):
    """Re-fetch external metadata for tracked library items and refresh .movarr.json & DB without moving files."""

    supports_dry_run = True
    option_flags = [
        {
            "key": "incomplete_only",
            "label": "Only refresh incomplete metadata items",
            "default": True,
        },
    ]

    def __init__(self, cfg: Config, settings: SettingsStore, state: StateStore) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state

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
            if incomplete_only and not is_meta_incomplete(rec, media_dir):
                continue
            targets.append((rec, dst_path, cat))

        total = len(targets)
        ctx.log(
            "INFO",
            f"Found {total} tracked item(s) to refresh metadata (incomplete_only={incomplete_only})",
        )
        ctx.set_progress(0, total, stage="Refreshing", detail="")

        refreshed = 0
        skipped = 0
        errors = 0
        updated_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)
            ai = AIDecisionRouter(self.cfg, self.settings, session)

            for idx, (rec, dst_path, cat) in enumerate(targets, start=1):
                if ctx.is_cancelled():
                    ctx.log("WARNING", "Refresh Metadata cancelled by user.")
                    break

                name = str(rec.get("name") or dst_path.name).strip()
                rel_str = dst_path.relative_to(media_dir).as_posix()
                ctx.set_progress(idx - 1, total, stage="Refreshing", detail=rel_str)

                try:
                    res = await classify_item(dst_path, self.cfg, self.settings, tmdb, ai)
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

                    if not dry_run:
                        is_dir = dst_path.is_dir()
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
                            if any(isinstance(s, dict) and s.get("name") == name for s in parent_sources):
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
                            status="moved",
                            locale=target_locale,
                            matched_title=res.matched_title,
                            tmdb_id=res.tmdb_id,
                            imdb_id=res.imdb_id,
                            reason=res.reason,
                        )

                    refreshed += 1
                    ctx.inc_metric("refreshed")
                    tag = "PLAN" if dry_run else "REFRESHED"
                    updated_items.append({"src": rel_str, "dst": res.matched_title or rel_str, "reason": res.reason})
                    ctx.log("INFO", f"[{tag}] {rel_str} -> {res.matched_title or name} ({res.reason})")
                except Exception as exc:
                    errors += 1
                    ctx.inc_metric("errors")
                    ctx.log("ERROR", f"[ERROR] {rel_str}: {exc}")

                ctx.set_progress(idx, total, stage="Refreshing", detail=rel_str)
                await asyncio.sleep(0)

        mode_lbl = "Dry-run complete" if dry_run else "Refresh Metadata complete"
        summary = f"{mode_lbl}: {refreshed} refreshed, {skipped} skipped, {errors} errors"
        return {
            "summary": summary,
            "metrics": {
                "scanned": total,
                "refreshed": refreshed,
                "skipped": skipped,
                "errors": errors,
            },
            "moved": updated_items[:200],
            "skipped": skipped_items[:200],
        }
