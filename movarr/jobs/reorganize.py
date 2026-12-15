"""ReorganizeMediaJob: retroactively organize media into country folders and write .plexmatch."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import aiohttp

from ..classifiers import AIDecisionRouter, Classification, build_metadata_router, classify_item
from ..core.config import Config, SettingsStore
from ..core.media_meta import (
    MOVARR_META_FILENAME,
    normalize_origin_country,
    pop_loose_file_meta,
    read_meta,
    record_folder_source,
    record_loose_file_meta,
    resolve_meta_country,
    resolve_moved_item_category,
)
from ..core.mover import (
    dir_has_only_plexmatch_and_junk,
    is_effectively_empty_dir,
    move_media_relative,
    remove_empty_media_dir,
)
from ..core.parser import (
    find_sidecar_subtitles,
    is_country_or_locale_folder,
    render_destination_path_with_missing,
    render_title_folder_name,
    resolve_country_folder,
    resolve_folder_to_country,
)
from ..integrations import ArrClient, sync_plex_locations, write_plexmatch_if_needed
from .base import BaseJob, JobRunContext


def _is_media_item_dir(path: Path, video_exts: set[str] | frozenset[str]) -> bool:
    """Return True if path looks like an individual media folder (has .movarr.json sources, .plexmatch, or video files)."""
    if (path / ".plexmatch").exists():
        return True
    meta = read_meta(path)
    if meta and isinstance(meta.get("sources"), list) and meta["sources"]:
        return True
    for child in path.iterdir():
        if child.is_file() and child.suffix.lower() in video_exts:
            return True
    return False


def resolve_category_scan_roots(
    media_dir: Path,
    cat: Any,
    all_categories: list[Any],
    *,
    excluded_top_folders: set[str] | None = None,
) -> list[tuple[Path, Path, int]]:
    """Resolve concrete on-disk scan roots for a category folder template.

    Handles both static-prefix templates ('Movies/{country}') and leading-token templates
    ('{country}/Movies', '{country}/Movies/{year}').
    Returns a list of (root_dir, rel_prefix_from_media_dir, trailing_dynamic_depth).
    """
    raw_folder = str(getattr(cat, "folder", "") or "").replace("\\", "/").strip("/")
    parts = [p for p in raw_folder.split("/") if p]
    if not parts or not media_dir.is_dir():
        return []

    # Build top-level static folders owned by other categories so a leading dynamic token never enters them
    blocked_top: set[str] = set(excluded_top_folders or set())
    for other in all_categories:
        if getattr(other, "id", None) == getattr(cat, "id", None):
            continue
        other_base = str(getattr(other, "base_folder", "") or "").replace("\\", "/").strip("/")
        if other_base:
            blocked_top.add(other_base.split("/", 1)[0])

    # Find the last static segment (e.g. 'Movies' in '{country}/Movies' or 'Movies/{country}')
    last_static_idx = -1
    for i, part in enumerate(parts):
        if not ("{" in part and "}" in part):
            last_static_idx = i

    trailing_depth = len(parts) - (last_static_idx + 1)

    # Case 1: Template has no static segments at all (e.g. '{country}')
    if last_static_idx < 0:
        roots: list[tuple[Path, Path, int]] = []
        for child in sorted(media_dir.iterdir(), key=lambda p: p.name.lower()):
            if child.name.startswith(".") or not child.is_dir() or child.name in blocked_top:
                continue
            roots.append((child, Path(child.name), max(0, trailing_depth - 1)))
        return roots

    # Case 2: Walk prefix segments up to and including the last static segment
    candidates: list[tuple[Path, Path]] = [(media_dir, Path())]
    for seg_idx, seg in enumerate(parts[: last_static_idx + 1]):
        next_candidates: list[tuple[Path, Path]] = []
        is_token = "{" in seg and "}" in seg
        for cur_dir, cur_rel in candidates:
            if not cur_dir.is_dir():
                continue
            if is_token:
                for child in sorted(cur_dir.iterdir(), key=lambda p: p.name.lower()):
                    if child.name.startswith(".") or not child.is_dir():
                        continue
                    if seg_idx == 0 and child.name in blocked_top:
                        continue
                    next_candidates.append((child, cur_rel / child.name))
            else:
                nxt = cur_dir / seg
                if nxt.is_dir():
                    next_candidates.append((nxt, cur_rel / seg))
        candidates = next_candidates
        if not candidates:
            break

    return [(d, rel, trailing_depth) for d, rel in candidates]


def iter_media_reorganize_targets(
    media_dir: Path, settings: SettingsStore
) -> list[tuple[Path, Path]]:
    """Yield (full_path, rel_path_from_media_dir) for categories with dynamic Destination Path or Media Folder renaming."""
    targets: list[tuple[Path, Path]] = []
    seen_roots: set[Path] = set()
    video_exts = settings.video_extensions

    for cat in settings.categories:
        if not cat.use_country_folder and not cat.rename_title_folder:
            continue
        roots = resolve_category_scan_roots(media_dir, cat, settings.categories)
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
                            targets.append((child, child_rel))
                    else:
                        targets.append((child, child_rel))

            _collect(cat_dir, root_rel, 0)
    return targets


class ReorganizeMediaJob(BaseJob):
    """Retroactively reorganize existing items in country-enabled media folders."""

    supports_dry_run = True
    option_flags = [
        {
            "key": "ignore_cached_meta",
            "label": "Re-fetch metadata (ignore existing classification)",
            "default": False,
        },
    ]

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        move_lock: asyncio.Lock | None = None,
        state: Any = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self._move_lock = move_lock
        self.state = state

    @property
    def id(self) -> str:
        return "reorganize_media"

    @property
    def name(self) -> str:
        return "Reorganize Media"

    @property
    def description(self) -> str:
        return (
            "Re-classify and relocate existing media items to match updated Destination Path and "
            "Title Folder Name Templates, move sidecar subtitles, write .plexmatch files, and clean up empty folders."
        )

    @staticmethod
    def _read_local_item_meta(full_path: Path) -> tuple[bool, dict[str, Any]]:
        """Return (has_meta, flat_meta_dict) from .movarr.json for a folder or loose file."""
        if full_path.is_dir():
            meta = read_meta(full_path)
            if meta and isinstance(meta.get("sources"), list) and meta["sources"]:
                return True, meta
            return False, {}
        parent_meta = read_meta(full_path.parent)
        if not parent_meta:
            return False, {}
        sources = parent_meta.get("sources")
        if isinstance(sources, list) and any(
            isinstance(s, dict) and s.get("name") == full_path.name for s in sources
        ):
            return True, parent_meta
        files_map = parent_meta.get("files")
        if isinstance(files_map, dict) and isinstance(files_map.get(full_path.name), dict):
            return True, files_map[full_path.name]
        return False, {}

    def _classify_from_local_meta(
        self,
        full_path: Path,
        src_rel: Path,
        local_meta: dict[str, Any],
        db_row: dict[str, Any] | None,
    ) -> Classification | None:
        """Build a Classification directly from cached .movarr.json metadata without external API calls."""
        rec = db_row or {"name": src_rel.name, "dst_path": str(full_path), "category": src_rel.parent.as_posix()}
        cat = resolve_moved_item_category(rec, self.cfg.media_dir, self.settings.categories)
        if not cat or (not cat.use_country_folder and not cat.rename_title_folder):
            return None

        title = str(local_meta.get("title") or (db_row.get("matched_title") if db_row else "") or "").strip()
        original_title = str(local_meta.get("original_title") or "").strip()
        raw_year = local_meta.get("year")
        year = int(raw_year) if isinstance(raw_year, (int, float)) or (isinstance(raw_year, str) and raw_year.isdigit()) else None
        origin_country, country = resolve_meta_country(
            local_meta,
            fallback_locale=str(db_row.get("locale") if db_row else ""),
            tmdb_language=self.cfg.tmdb_language,
            home_country=self.settings.home_country,
        )
        original_language = str(local_meta.get("original_language") or "").strip()
        primary_genre = str(local_meta.get("primary_genre") or "").strip()
        tmdb_id = local_meta.get("tmdb_id") if local_meta.get("tmdb_id") is not None else (db_row.get("tmdb_id") if db_row else None)
        imdb_id = str(local_meta.get("imdb_id") or "").strip()
        media_type = str(local_meta.get("media_type") or "").strip()

        if cat.rename_title_folder and not title:
            return None

        dest_rel_dir = ""
        if cat.has_path_tokens:
            dest_rel_dir, missing_toks = render_destination_path_with_missing(
                cat.folder,
                original_language=original_language or None,
                origin_country=origin_country or None,
                year=year,
                primary_genre=primary_genre or None,
                tmdb_language=self.cfg.tmdb_language,
                home_country=self.settings.home_country,
            )
            if missing_toks:
                return None
        else:
            dest_rel_dir = cat.resolve_rel_folder(self.cfg.media_dir)

        locale = (
            resolve_country_folder(
                original_language or None,
                None,
                country_format="english_name",
                tmdb_language=self.cfg.tmdb_language,
                home_country=self.settings.home_country,
            )
            if (cat.use_country_folder and not country and original_language)
            else (country or None)
        )

        return Classification(
            action="auto",
            case_label="Cached (.movarr.json)",
            category=cat.id,
            locale=locale if cat.use_country_folder else None,
            confidence=1.0,
            reason=f"Cached metadata ({title or src_rel.name})",
            matched_title=title,
            original_title=original_title,
            year=year,
            media_type=media_type,
            country=country,
            origin_country=origin_country,
            original_language=original_language,
            primary_genre=primary_genre,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            dest_rel_dir=dest_rel_dir,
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
        opts = options or {}
        force_reclassify = bool(opts.get("ignore_cached_meta") or opts.get("force_reclassify", False))

        ctx.set_progress(0, 0, stage="Scanning", detail=str(self.cfg.media_dir))
        targets = iter_media_reorganize_targets(self.cfg.media_dir, self.settings)
        video_exts = self.settings.video_extensions
        sub_exts = self.settings.subtitle_extensions

        # Pre-index moved DB rows once for O(1) lookup (avoids per-item DB scans)
        db_by_dst: dict[str, dict[str, Any]] = {}
        db_by_name: dict[str, dict[str, Any]] = {}
        if self.state is not None:
            for row in self.state.list_items(status="moved"):
                dst_s = str(row.get("dst_path") or "")
                nm_s = str(row.get("name") or "")
                if dst_s:
                    db_by_dst[dst_s] = row
                if nm_s:
                    db_by_name[nm_s] = row

        handled_sidecars: set[Path] = set()
        for full_path, _ in targets:
            if full_path.is_file() and full_path.suffix.lower() in video_exts:
                for sub in find_sidecar_subtitles(full_path, sub_exts):
                    handled_sidecars.add(sub)

        active_targets = [(fp, rel) for fp, rel in targets if fp not in handled_sidecars]
        total = len(active_targets)
        ctx.log(
            "INFO",
            f"Found {total} media items to inspect in {self.cfg.media_dir} "
            f"(force_reclassify={force_reclassify})",
        )
        ctx.set_progress(0, total, stage="Processing", detail="")

        moved_count = 0
        already_ok_count = 0
        error_count = 0
        removed_dirs = 0
        moved_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []
        removed_dirs_list: list[str] = []

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)
            ai = AIDecisionRouter(self.cfg, self.settings, session)
            arr = ArrClient(self.cfg, session)

            for idx, (full_path, src_rel) in enumerate(active_targets, start=1):
                has_local_meta, local_meta = self._read_local_item_meta(full_path)
                db_row = db_by_dst.get(str(full_path)) or db_by_name.get(src_rel.name)
                is_managed = has_local_meta or (db_row is not None)

                # Case 1: Skip unmanaged items (neither in DB nor .movarr.json)
                if not is_managed:
                    ctx.log("INFO", f"[SKIP] unmanaged | {src_rel} (not in DB or .movarr.json)")
                    skipped_items.append({
                        "path": str(src_rel),
                        "case": "Unmanaged",
                        "reason": "Not tracked in DB or .movarr.json (run Import Existing Media first)",
                    })
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Processing", detail=str(src_rel))
                    continue

                # Case 2: Fast path using cached .movarr.json metadata (zero external API calls)
                res: Classification | None = None
                if has_local_meta and not force_reclassify:
                    res = self._classify_from_local_meta(full_path, src_rel, local_meta, db_row)

                # Case 3: Fall back to external metadata/AI classification when forced or cached metadata is incomplete
                if res is None:
                    ctx.set_progress(idx - 1, total, stage="Classifying", detail=str(src_rel))
                    res = await classify_item(full_path, self.cfg, self.settings, tmdb, ai)
                cat = self.settings.get_category(res.category) if res.action == "auto" else None
                if not cat or (not cat.use_country_folder and not cat.rename_title_folder):
                    ctx.log("INFO", f"[SKIP] {res.case_label} | {src_rel} ({res.reason})")
                    skipped_items.append({"path": str(src_rel), "case": res.case_label, "reason": res.reason})
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Processing", detail=str(src_rel))
                    continue

                target_locale = res.locale
                if not target_locale and len(src_rel.parts) >= 3:
                    target_locale = resolve_folder_to_country(
                        src_rel.parts[1], self.settings.country_format
                    )

                if res.dest_rel_dir:
                    dst_rel_dir = Path(res.dest_rel_dir)
                else:
                    base_dir = Path(cat.base_folder or cat.folder)
                    dst_rel_dir = base_dir / target_locale if (target_locale and cat.use_country_folder) else base_dir

                # Apply Title Folder Name Template when enabled on the category
                is_dir_item = full_path.is_dir()
                rendered_folder_name = ""
                if cat.rename_title_folder and res.matched_title:
                    rendered_folder_name = render_title_folder_name(
                        cat.title_folder_template,
                        title=res.matched_title,
                        original_title=res.original_title,
                        year=res.year,
                        tmdb_id=res.tmdb_id,
                        imdb_id=res.imdb_id,
                        country=res.country or (target_locale or ""),
                        original_name=src_rel.name,
                    )

                if is_dir_item and rendered_folder_name:
                    move_parent_rel = dst_rel_dir
                    target_leaf_name = rendered_folder_name
                    dst_rel = dst_rel_dir / rendered_folder_name
                elif (not is_dir_item) and rendered_folder_name:
                    move_parent_rel = dst_rel_dir / rendered_folder_name
                    target_leaf_name = src_rel.name
                    dst_rel = move_parent_rel / src_rel.name
                else:
                    move_parent_rel = dst_rel_dir
                    target_leaf_name = src_rel.name
                    dst_rel = dst_rel_dir / src_rel.name

                if dst_rel == src_rel:
                    if not dry_run and (force_reclassify or not has_local_meta):
                        resolved_oc = (
                            res.origin_country
                            or normalize_origin_country(fallback_country=res.country or (target_locale or ""))
                            or None
                        )
                        if is_dir_item:
                            record_folder_source(
                                full_path,
                                source_name=src_rel.name,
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
                            )
                        else:
                            record_loose_file_meta(
                                full_path.parent,
                                src_rel.name,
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
                            )
                        if self.state is not None and db_row and db_row.get("name"):
                            self.state.set(
                                str(db_row["name"]),
                                status="moved",
                                category=dst_rel_dir.as_posix(),
                                locale=target_locale,
                                matched_title=res.matched_title,
                                tmdb_id=res.tmdb_id,
                                imdb_id=res.imdb_id,
                                dst_path=str(full_path),
                            )
                    if cat.write_plexmatch:
                        write_plexmatch_if_needed(
                            full_path, res.matched_title, res.tmdb_id, dry_run=dry_run, imdb_id=res.imdb_id
                        )
                    ctx.log("INFO", f"[OK] already in place: {src_rel}")
                    already_ok_count += 1
                    ctx.inc_metric("already_ok")
                    ctx.set_progress(idx, total, stage="Processing", detail=str(src_rel))
                    continue

                sidecars = find_sidecar_subtitles(full_path, sub_exts)
                sidecar_rels = [src_rel.parent / s.name for s in sidecars]

                if dry_run:
                    ctx.log("INFO", f"[PLAN] {src_rel} ==> {dst_rel} ({res.reason})")
                    for s_rel in sidecar_rels:
                        ctx.log("INFO", f"[PLAN]   + sidecar: {s_rel} ==> {move_parent_rel / s_rel.name}")
                    if cat.write_plexmatch and full_path.is_dir():
                        write_plexmatch_if_needed(
                            full_path, res.matched_title, res.tmdb_id, dry_run=True, imdb_id=res.imdb_id
                        )
                    moved_items.append({"src": str(src_rel), "dst": str(dst_rel), "reason": res.reason})
                    moved_count += 1
                    ctx.inc_metric("planned")
                    ctx.set_progress(idx, total, stage="Processing", detail=str(src_rel))
                    continue

                ctx.set_progress(idx - 1, total, stage="Moving", detail=str(src_rel))
                try:
                    if self._move_lock:
                        async with self._move_lock:
                            await move_media_relative(self.cfg, src_rel, move_parent_rel, target_name=target_leaf_name)
                    else:
                        await move_media_relative(self.cfg, src_rel, move_parent_rel, target_name=target_leaf_name)
                    ctx.log("INFO", f"[MOVED] {src_rel} ==> {dst_rel}")

                    moved_sidecars: list[str] = []
                    for s_rel in sidecar_rels:
                        try:
                            if self._move_lock:
                                async with self._move_lock:
                                    await move_media_relative(self.cfg, s_rel, move_parent_rel)
                            else:
                                await move_media_relative(self.cfg, s_rel, move_parent_rel)
                            moved_sidecars.append(s_rel.name)
                            ctx.log("INFO", f"[MOVED]   + sidecar: {s_rel} ==> {move_parent_rel / s_rel.name}")
                        except Exception as sub_exc:
                            error_count += 1
                            ctx.inc_metric("errors")
                            ctx.log("ERROR", f"[FAIL]    + sidecar {s_rel}: {sub_exc}")

                    title_folder_abs = self.cfg.media_dir / (dst_rel if is_dir_item else move_parent_rel)
                    new_dst_abs = self.cfg.media_dir / dst_rel
                    if is_dir_item or rendered_folder_name:
                        if not is_dir_item:
                            pop_loose_file_meta(full_path.parent, src_rel.name)
                        existing_meta = read_meta(title_folder_abs)
                        has_existing_sources = bool(
                            existing_meta and isinstance(existing_meta.get("sources"), list) and existing_meta["sources"]
                        )
                        if force_reclassify or not has_existing_sources:
                            record_folder_source(
                                title_folder_abs,
                                source_name=src_rel.name,
                                is_file=not is_dir_item,
                                move_backend=self.cfg.move_backend,
                                sidecars=moved_sidecars,
                                category_id=cat.id,
                                media_type=res.media_type,
                                title=res.matched_title,
                                original_title=res.original_title,
                                year=res.year,
                                origin_country=res.origin_country or normalize_origin_country(fallback_country=res.country or (target_locale or "")) or None,
                                original_language=res.original_language,
                                primary_genre=res.primary_genre,
                                tmdb_id=res.tmdb_id,
                                imdb_id=res.imdb_id,
                            )
                    else:
                        # Unwrapped loose file relocated to another bucket: migrate bucket-level .movarr.json['files']
                        pop_loose_file_meta(full_path.parent, src_rel.name)
                        record_loose_file_meta(
                            self.cfg.media_dir / move_parent_rel,
                            src_rel.name,
                            move_backend=self.cfg.move_backend,
                            sidecars=moved_sidecars,
                            category_id=cat.id,
                            media_type=res.media_type,
                            title=res.matched_title,
                            original_title=res.original_title,
                            year=res.year,
                            origin_country=res.origin_country or normalize_origin_country(fallback_country=res.country or (target_locale or "")) or None,
                            original_language=res.original_language,
                            primary_genre=res.primary_genre,
                            tmdb_id=res.tmdb_id,
                            imdb_id=res.imdb_id,
                        )

                    # Incrementally update ONLY the moved item's StateStore row so DB stays in sync immediately
                    if self.state is not None:
                        matched_name = str(db_row.get("name") or "") if db_row else None
                        if matched_name:
                            self.state.set(
                                matched_name,
                                status="moved",
                                category=dst_rel_dir.as_posix(),
                                locale=target_locale,
                                matched_title=res.matched_title,
                                tmdb_id=res.tmdb_id,
                                imdb_id=res.imdb_id,
                                dst_path=str(new_dst_abs),
                            )

                    if cat.write_plexmatch and (is_dir_item or rendered_folder_name):
                        write_plexmatch_if_needed(
                            title_folder_abs,
                            res.matched_title,
                            res.tmdb_id,
                            dry_run=False,
                            imdb_id=res.imdb_id,
                        )
                    if cat.arr_type in ("radarr", "sonarr") and res.tmdb_id and self.settings.integration_enabled(cat.arr_type):
                        tvdb_id = await tmdb.fetch_tvdb_id(res.tmdb_id) if cat.arr_type == "sonarr" else None
                        await arr.register_if_applicable(
                            cat, dst_rel_dir.as_posix(), target_leaf_name if is_dir_item else rendered_folder_name or src_rel.name, target_locale, res.tmdb_id, tvdb_id
                        )
                    moved_items.append({"src": str(src_rel), "dst": str(dst_rel), "reason": res.reason})
                    moved_count += 1
                    ctx.inc_metric("moved")
                except Exception as exc:
                    error_count += 1
                    ctx.inc_metric("errors")
                    ctx.log("ERROR", f"[FAIL] {src_rel} ==> {dst_rel}: {exc}")

                ctx.set_progress(idx, total, stage="Processing", detail=str(src_rel))

            # Clean up empty legacy locale/country folders
            ctx.set_progress(total, total, stage="Cleaning empty folders", detail="")
            seen_folders: set[str] = set()
            for cat in self.settings.categories:
                base_f = cat.base_folder.strip("/\\")
                if not cat.use_country_folder or not base_f or base_f in seen_folders:
                    continue
                seen_folders.add(base_f)
                cat_dir = self.cfg.media_dir / base_f
                if not cat_dir.is_dir():
                    continue
                for child in sorted(cat_dir.iterdir(), key=lambda p: p.name.lower()):
                    if not (child.is_dir() and is_country_or_locale_folder(child.name)):
                        continue
                    rel = Path(base_f) / child.name
                    if not is_effectively_empty_dir(child):
                        if dir_has_only_plexmatch_and_junk(child):
                            ctx.log("WARNING", f"[RMDIR-KEEP] Keeping empty folder {rel} because it contains .plexmatch")
                        continue
                    if dry_run:
                        ctx.log("INFO", f"[RMDIR-PLAN] empty folder would be removed: {rel}")
                        removed_dirs += 1
                        removed_dirs_list.append(str(rel))
                    else:
                        try:
                            await remove_empty_media_dir(self.cfg, rel)
                            ctx.log("INFO", f"[RMDIR] removed empty folder: {rel}")
                            removed_dirs += 1
                            removed_dirs_list.append(str(rel))
                            ctx.inc_metric("removed_dirs")
                        except Exception as exc:
                            error_count += 1
                            ctx.inc_metric("errors")
                            ctx.log("ERROR", f"[RMDIR-FAIL] {rel}: {exc}")

            if not dry_run and self.settings.integration_enabled("plex"):
                ctx.set_progress(total, total, stage="Syncing Plex", detail="")
                await sync_plex_locations(self.cfg, self.settings, session, refresh_movies=True)

        ctx.set_progress(total, total, stage="Done", detail="")
        ctx.log(
            "INFO",
            f"Summary (dry_run={dry_run}): {moved_count} {'planned' if dry_run else 'moved'}, "
            f"{already_ok_count} already in place, {len(skipped_items)} skipped, {error_count} errors",
        )
        if skipped_items:
            ctx.log("INFO", f"=== Skipped items ({len(skipped_items)}) ===")
            for item in skipped_items:
                ctx.log("INFO", f"  - {item['path']}  [{item['case']}: {item['reason']}]")
        return {
            "total": total,
            "moved": moved_count,
            "already_ok": already_ok_count,
            "skipped": len(skipped_items),
            "errors": error_count,
            "removed_dirs": removed_dirs,
            "dry_run": dry_run,
            "moved_items": moved_items,
            "skipped_items": skipped_items,
            "removed_dirs_list": removed_dirs_list,
        }
