"""ImportExistingMediaJob: discover unmanaged media items on disk and register them in Movarr without moving files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiohttp

from ..classifiers import AIDecisionRouter, build_metadata_router, classify_item
from ..core.config import CategoryRule, Config, SettingsStore, matches_ignore_pattern
from ..core.media_meta import (
    get_source_original_name,
    read_meta,
    normalize_origin_country,
    record_folder_source,
    record_loose_file_meta,
)
from ..core.parser import (
    find_sidecar_subtitles,
    is_country_or_locale_folder,
    resolve_folder_to_country,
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
from .reorganize import _is_media_item_dir, resolve_category_scan_roots


def _is_import_excluded_category(cat: CategoryRule, settings: SettingsStore) -> bool:
    """Return True if a category must be excluded from Import Existing Media for privacy or non-metadata safety."""
    # Case 1: Adult Keyword Guard target category (e.g. 'H') — never scan or send filenames to external APIs
    adult_guard = settings.data.get("adult_guard") if isinstance(settings.data, dict) else {}
    if isinstance(adult_guard, dict) and adult_guard.get("enabled"):
        target_cat_id = str(adult_guard.get("target_category") or "").strip()
        if target_cat_id and cat.id == target_cat_id:
            return True
    # Case 2: Adult-only TMDB category
    if cat.is_adult_category:
        return True
    # Case 3: Non-metadata category (e.g. Others) where TMDB classification is disabled
    if not cat.tmdb_rule.enabled:
        return True
    return False


def _iter_category_media_items(
    media_dir: Path, settings: SettingsStore
) -> list[tuple[Path, Path, CategoryRule]]:
    """Yield (full_path, rel_path_from_media_dir, category) for media items across eligible categories."""
    targets: list[tuple[Path, Path, CategoryRule]] = []
    seen_roots: set[Path] = set()
    video_exts = settings.video_extensions

    # Collect top-level folders of excluded categories so leading-token templates never enter them
    excluded_top_folders: set[str] = set()
    for cat in settings.categories:
        if _is_import_excluded_category(cat, settings):
            base = (cat.base_folder or "").replace("\\", "/").strip("/")
            if base:
                excluded_top_folders.add(base.split("/", 1)[0])

    for cat in settings.categories:
        if _is_import_excluded_category(cat, settings):
            continue
        roots = resolve_category_scan_roots(
            media_dir,
            cat,
            settings.categories,
            excluded_top_folders=excluded_top_folders,
        )
        for cat_dir, root_rel, trailing_depth in roots:
            if cat_dir in seen_roots or not cat_dir.is_dir():
                continue
            seen_roots.add(cat_dir)

            max_bucket_depth = max(1, trailing_depth) if trailing_depth > 0 else 0

            def _collect(cur_dir: Path, rel_prefix: Path, depth: int) -> None:
                for child in sorted(cur_dir.iterdir(), key=lambda p: p.name.lower()):
                    if child.name.startswith("."):
                        continue
                    child_rel = rel_prefix / child.name
                    if child.is_dir():
                        is_known_bucket = is_country_or_locale_folder(child.name) or (
                            len(child.name) == 4 and child.name.isdigit()
                        )
                        is_bucket = depth < max_bucket_depth and (
                            is_known_bucket
                            or (depth < trailing_depth and not _is_media_item_dir(child, video_exts))
                        )
                        if is_bucket:
                            _collect(child, child_rel, depth + 1)
                        else:
                            targets.append((child, child_rel, cat))
                    elif child.suffix.lower() in video_exts:
                        targets.append((child, child_rel, cat))

            _collect(cat_dir, root_rel, 0)
    return targets


def _has_local_item_meta(full_path: Path) -> bool:
    """Return True if .movarr.json already tracks this folder or loose file."""
    if full_path.is_dir():
        meta = read_meta(full_path)
        return bool(meta and isinstance(meta.get("sources"), list) and meta["sources"])
    parent_meta = read_meta(full_path.parent)
    if not parent_meta:
        return False
    sources = parent_meta.get("sources")
    if isinstance(sources, list) and any(
        get_source_original_name(s) == full_path.name for s in sources
    ):
        return True
    files_map = parent_meta.get("files")
    return bool(isinstance(files_map, dict) and isinstance(files_map.get(full_path.name), dict))


class ImportExistingMediaJob(BaseJob):
    """Scan configured category folders for unmanaged items and register them into DB & .movarr.json without moving."""

    supports_dry_run = True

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
        return "import_existing_media"

    @property
    def name(self) -> str:
        return "Import Existing Media"

    @property
    def description(self) -> str:
        return (
            "Scan configured category folders for unmanaged media items (not yet in DB or .movarr.json), "
            "match metadata using your configured classifier settings, and register them into Movarr without moving files."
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

        if not self.cfg.media_dir.is_dir():
            raise RuntimeError(f"Media folder not accessible: {self.cfg.media_dir}")

        ctx.set_progress(0, 0, stage="Scanning", detail=str(self.cfg.media_dir))
        all_targets = _iter_category_media_items(self.cfg.media_dir, self.settings)
        sub_exts = self.settings.subtitle_extensions

        # Pre-index moved & ignored DB rows once for O(1) lookup
        db_by_dst: dict[str, dict[str, Any]] = {}
        db_by_name: dict[str, dict[str, Any]] = {}
        for row in self.state.list_items(status="moved"):
            dst_s = str(row.get("dst_path") or "")
            nm_s = str(row.get("name") or "")
            if dst_s:
                db_by_dst[dst_s] = row
            if nm_s:
                db_by_name[nm_s] = row
        ignored_names: set[str] = {
            str(row.get("name") or "")
            for row in self.state.list_items(status="ignored")
            if row.get("name")
        }

        unmanaged_targets: list[tuple[Path, Path, CategoryRule]] = []
        skipped_items: list[dict[str, str]] = []
        already_managed = 0
        for full_path, src_rel, cat in all_targets:
            # Skip items matching Settings ignore_names or explicitly ignored in DB
            is_ign_name = matches_ignore_pattern(src_rel.name, self.cfg.ignore_names)
            if is_ign_name or src_rel.name in ignored_names:
                reason = "In ignore_names list" if is_ign_name else "Ignored in DB"
                ctx.log("INFO", f"[SKIP] {src_rel} ({reason})")
                skipped_items.append({"path": str(src_rel), "case": "Case 1 (Excluded)", "reason": reason})
                ctx.inc_metric("skipped")
                continue
            has_meta = _has_local_item_meta(full_path)
            db_row = db_by_dst.get(str(full_path)) or db_by_name.get(src_rel.name)
            if has_meta or db_row is not None:
                already_managed += 1
                ctx.inc_metric("already_managed")
                continue
            unmanaged_targets.append((full_path, src_rel, cat))

        total = len(unmanaged_targets)
        ctx.log(
            "INFO",
            f"Found {total} unmanaged media item(s) to import ({already_managed} already managed, dry_run={dry_run})",
        )
        ctx.set_progress(0, total, stage="Importing", detail="")

        imported_items: list[dict[str, str]] = []
        unmatched_items: list[dict[str, str]] = []
        error_items: list[dict[str, str]] = []
        error_count = 0
        cache_hits = 0
        settings_fp = make_settings_fingerprint(self.settings)

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)
            ai = AIDecisionRouter(self.cfg, self.settings, session)

            for idx, (full_path, src_rel, cat) in enumerate(unmanaged_targets, start=1):
                ctx.set_progress(idx - 1, total, stage="Classifying", detail=str(src_rel))
                try:
                    cache_key = make_path_cache_key(full_path, settings_fp, extra=cat.id)
                    cached_res = None if dry_run else self._dry_run_cache.pop(cache_key)
                    if cached_res is not None:
                        res = cached_res
                        cache_hits += 1
                    else:
                        res = await classify_item(full_path, self.cfg, self.settings, tmdb, ai)
                        if dry_run:
                            self._dry_run_cache.put(cache_key, res)
                except Exception as exc:
                    error_count += 1
                    ctx.inc_metric("errors")
                    ctx.log("ERROR", f"[FAIL] {src_rel}: {exc}")
                    error_items.append({"path": str(src_rel), "case": "Classify Error", "reason": str(exc)})
                    ctx.set_progress(idx, total, stage="Importing", detail=str(src_rel))
                    continue

                # Case 0: Excluded item (hidden, ignore_names, or folder with no video files) -> skip without registering
                if res.action == "skip":
                    ctx.log("INFO", f"[SKIP] {res.case_label} | {src_rel} ({res.reason})")
                    skipped_items.append({"path": str(src_rel), "case": res.case_label, "reason": res.reason})
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Importing", detail=str(src_rel))
                    continue

                rel_parent = src_rel.parent.as_posix()
                locale = res.locale
                if not locale and len(src_rel.parts) >= 3 and is_country_or_locale_folder(src_rel.parts[1]):
                    locale = resolve_folder_to_country(src_rel.parts[1], "iso_code")

                has_metadata_match = bool(res.tmdb_id or res.imdb_id or res.matched_title)

                if not dry_run:
                    try:
                        if full_path.is_dir():
                            record_folder_source(
                                full_path,
                                source_name=full_path.name,
                                is_file=False,
                                move_backend=self.cfg.move_backend,
                                category_id=cat.id,
                                media_type=res.media_type,
                                title=res.matched_title,
                                original_title=res.original_title,
                                year=res.year,
                                origin_country=res.origin_country or normalize_origin_country(fallback_country=res.country or (locale or "")) or None,
                                original_language=res.original_language,
                                primary_genre=res.primary_genre,
                                tmdb_id=res.tmdb_id,
                                imdb_id=res.imdb_id,
                            )
                        else:
                            sidecars = [s.name for s in find_sidecar_subtitles(full_path, sub_exts)]
                            record_loose_file_meta(
                                full_path.parent,
                                full_path.name,
                                move_backend=self.cfg.move_backend,
                                sidecars=sidecars,
                                category_id=cat.id,
                                media_type=res.media_type,
                                title=res.matched_title,
                                original_title=res.original_title,
                                year=res.year,
                                origin_country=res.origin_country or normalize_origin_country(fallback_country=res.country or (locale or "")) or None,
                                original_language=res.original_language,
                                primary_genre=res.primary_genre,
                                tmdb_id=res.tmdb_id,
                                imdb_id=res.imdb_id,
                            )

                        self.state.set(
                            full_path.name,
                            status="moved",
                            category=rel_parent,
                            locale=locale,
                            matched_title=res.matched_title,
                            tmdb_id=res.tmdb_id,
                            imdb_id=res.imdb_id,
                            dst_path=str(full_path),
                        )
                    except Exception as exc:
                        error_count += 1
                        ctx.inc_metric("errors")
                        ctx.log("ERROR", f"[FAIL] {src_rel}: {exc}")
                        error_items.append({"path": str(src_rel), "case": "Import Error", "reason": str(exc)})
                        ctx.set_progress(idx, total, stage="Importing", detail=str(src_rel))
                        continue

                # Case 1: Metadata matched — report in imported_items
                if has_metadata_match:
                    id_parts = []
                    if res.tmdb_id:
                        id_parts.append(f"tmdb:{res.tmdb_id}")
                    if res.imdb_id:
                        id_parts.append(f"imdb:{res.imdb_id}")
                    id_note = f" ({', '.join(id_parts)})" if id_parts else ""
                    title_label = res.matched_title or full_path.name
                    tag = "PLAN" if dry_run else "IMPORTED"
                    ctx.log("INFO", f"[{tag}] {src_rel} -> {title_label}{id_note}")
                    imported_items.append({
                        "src": str(src_rel),
                        "dst": f"{title_label}{id_note}",
                        "reason": res.reason,
                    })
                    ctx.inc_metric("planned" if dry_run else "imported")
                # Case 2: No metadata match — still registered in DB, but surfaced separately in unmatched_items
                else:
                    tag = "PLAN-UNMATCHED" if dry_run else "IMPORTED-UNMATCHED"
                    ctx.log("WARNING", f"[{tag}] {src_rel} ({res.case_label}: {res.reason})")
                    unmatched_items.append({
                        "path": str(src_rel),
                        "case": res.case_label,
                        "reason": res.reason,
                    })
                    ctx.inc_metric("unmatched")

                ctx.set_progress(idx, total, stage="Importing", detail=str(src_rel))

        if cache_hits:
            ctx.log("INFO", f"Reused {cache_hits} cached dry-run classification result(s)")
        ctx.set_progress(total, total, stage="Done", detail="")
        ctx.log(
            "INFO",
            f"Summary (dry_run={dry_run}): {len(imported_items)} {'planned' if dry_run else 'imported'}, "
            f"{len(unmatched_items)} unmatched, {len(skipped_items)} skipped, "
            f"{already_managed} already managed, {error_count} errors",
        )
        return {
            "dry_run": dry_run,
            "total": total,
            "imported": len(imported_items),
            "unmatched": len(unmatched_items),
            "skipped": len(skipped_items),
            "already_managed": already_managed,
            "errors": error_count,
            "moved_items": imported_items,
            "unmatched_items": unmatched_items,
            "skipped_items": skipped_items,
            "error_items": error_items,
            "groups": build_result_groups(
                make_result_group("planned_changes" if dry_run else "imported_items", imported_items, kind="changes"),
                make_result_group("error_items", error_items, kind="issues", tone="danger"),
                make_result_group(
                    "unmatched_items_plan" if dry_run else "unmatched_items",
                    unmatched_items,
                    kind="issues",
                    tone="warn",
                ),
                make_result_group("skipped_items", skipped_items, kind="issues", tone="warn"),
            ),
        }
