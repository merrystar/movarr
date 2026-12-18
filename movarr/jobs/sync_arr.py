"""SyncArrJob: register existing tracked media items with known TMDB IDs into Radarr / Sonarr."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiohttp

from ..classifiers import build_metadata_router
from ..core.config import CategoryRule, Config, SettingsStore
from ..core.media_meta import (
    read_meta,
    resolve_meta_country,
    resolve_moved_item_category,
    resolve_title_folder_path,
)
from ..core.state import StateStore
from ..integrations import ArrClient
from ..integrations.clients import map_to_service_path
from .base import BaseJob, JobRunContext, build_result_groups, make_result_group


class SyncArrJob(BaseJob):
    """Scan tracked moved media items with existing TMDB IDs and register missing ones in Radarr/Sonarr."""

    supports_dry_run = True

    def __init__(self, cfg: Config, settings: SettingsStore, state: StateStore) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state

    @property
    def id(self) -> str:
        return "sync_arr"

    @property
    def name(self) -> str:
        return "Sync Radarr & Sonarr"

    @property
    def description(self) -> str:
        return (
            "Scan moved media items with existing TMDB IDs (from .movarr.json or DB) "
            "and register any missing titles in Radarr or Sonarr according to your Integration rules."
        )

    async def run(self, ctx: JobRunContext, *, dry_run: bool = False) -> dict[str, Any]:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)

        radarr_on = self.settings.integration_enabled("radarr")
        sonarr_on = self.settings.integration_enabled("sonarr")
        if not radarr_on and not sonarr_on:
            ctx.log("INFO", "Both Radarr and Sonarr integrations are disabled — nothing to sync.")
            ctx.set_progress(0, 0, stage="Done", detail="Integrations disabled")
            return {
                "dry_run": dry_run,
                "total": 0,
                "registered": 0,
                "already_ok": 0,
                "skipped": 0,
                "errors": 0,
            }

        moved_rows = self.state.list_items(status="moved")
        total = len(moved_rows)
        ctx.log("INFO", f"Inspecting {total} moved items for Radarr/Sonarr registration")
        ctx.set_progress(0, total, stage="Fetching Arr libraries", detail="")

        registered_count = 0
        updated_count = 0
        already_ok_count = 0
        filtered_count = 0
        skipped_count = 0
        error_count = 0
        registered_items: list[dict[str, str]] = []
        updated_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []
        error_items: list[dict[str, str]] = []

        async with aiohttp.ClientSession() as session:
            arr = ArrClient(self.cfg, session)
            tmdb = build_metadata_router(self.cfg, self.settings, session)

            existing_radarr = await arr.list_radarr_movies() if radarr_on else {}
            existing_sonarr = await arr.list_sonarr_series() if sonarr_on else {}
            if radarr_on:
                ctx.log("INFO", f"Loaded {len(existing_radarr)} existing movies from Radarr")
            if sonarr_on:
                ctx.log("INFO", f"Loaded {len(existing_sonarr)} existing series from Sonarr")

            for idx, rec in enumerate(moved_rows, start=1):
                name = str(rec.get("name") or "")
                dst_raw = str(rec.get("dst_path") or "").strip()
                ctx.set_progress(idx - 1, total, stage="Syncing Arr", detail=name)

                if not dst_raw:
                    skipped_count += 1
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                dst_path = Path(dst_raw)
                if not dst_path.exists() and not dst_path.is_symlink():
                    skipped_count += 1
                    ctx.inc_metric("skipped")
                    skipped_items.append({"path": name, "case": "Missing on disk", "reason": dst_raw})
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                cat = resolve_moved_item_category(rec, self.cfg.media_dir, self.settings.categories)
                if not cat:
                    filtered_count += 1
                    ctx.inc_metric("filtered")
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                arr_rule = self.settings.arr_rule_for_category(cat.id)
                if not arr_rule:
                    filtered_count += 1
                    ctx.inc_metric("filtered")
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                arr_type, arr_countries = arr_rule
                if not self.settings.integration_enabled(arr_type):
                    filtered_count += 1
                    ctx.inc_metric("filtered")
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                meta_dir = dst_path if dst_path.is_dir() else dst_path.parent
                meta = read_meta(meta_dir) or {}
                loose_entry = (
                    meta.get("files", {}).get(dst_path.name, {})
                    if (not dst_path.is_dir() and isinstance(meta.get("files"), dict))
                    else {}
                )
                if not isinstance(loose_entry, dict):
                    loose_entry = {}

                raw_tmdb = (
                    meta.get("tmdb_id")
                    if meta.get("tmdb_id") is not None
                    else (loose_entry.get("tmdb_id") if loose_entry.get("tmdb_id") is not None else rec.get("tmdb_id"))
                )
                tmdb_id = int(raw_tmdb) if raw_tmdb else None
                origin_codes, primary_iso = resolve_meta_country(
                    meta,
                    loose_entry=loose_entry,
                    fallback_locale=str(rec.get("locale") or ""),
                    tmdb_language=cat.effective_tmdb_language(self.cfg.tmdb_language),
                    home_country=self.settings.home_country,
                )
                country = origin_codes or (primary_iso or None)
                title = str(meta.get("title") or loose_entry.get("title") or rec.get("matched_title") or name).strip()

                if not tmdb_id:
                    skipped_count += 1
                    ctx.inc_metric("skipped")
                    skipped_items.append({"path": name, "case": "No TMDB ID", "reason": "No cached tmdb_id"})
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                cat_for_arr = CategoryRule.from_dict(cat.to_dict())
                cat_for_arr.arr_type = arr_type
                cat_for_arr.arr_countries = list(arr_countries)
                if not arr.should_register(cat_for_arr, country):
                    filtered_count += 1
                    ctx.inc_metric("filtered")
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                arr_target_path = resolve_title_folder_path(dst_path, self.cfg.media_dir, cat)
                try:
                    rel_item = arr_target_path.relative_to(self.cfg.media_dir)
                except ValueError:
                    skipped_count += 1
                    ctx.inc_metric("skipped")
                    skipped_items.append({"path": name, "case": "Outside MEDIA_DIR", "reason": str(arr_target_path)})
                    ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                    continue

                rel_dir = rel_item.parent.as_posix()
                leaf_name = rel_item.name
                rel_full = rel_item.as_posix()

                if arr_type == "radarr":
                    existing_entry = existing_radarr.get(tmdb_id)
                    expected_svc_path = map_to_service_path(self.cfg.media_dir, self.cfg.radarr_media_root, rel_full).rstrip("/")
                    if existing_entry is not None:
                        cur_path = str(existing_entry.get("path") or "").rstrip("/")
                        if cur_path != expected_svc_path:
                            if dry_run:
                                ctx.log("INFO", f"[PLAN] Would update Radarr path: {title} ({cur_path} -> {expected_svc_path})")
                                updated_count += 1
                                ctx.inc_metric("planned")
                                updated_items.append({"src": cur_path or name, "dst": expected_svc_path, "reason": f"Radarr · {title} (tmdb:{tmdb_id})"})
                            else:
                                try:
                                    ok = await arr.update_radarr_movie_path(existing_entry, expected_svc_path)
                                    if ok:
                                        existing_entry["path"] = expected_svc_path
                                        updated_count += 1
                                        ctx.inc_metric("updated")
                                        ctx.log("INFO", f"[UPDATED] Radarr path: {title} -> {expected_svc_path}")
                                        updated_items.append({"src": cur_path or name, "dst": expected_svc_path, "reason": f"Radarr · {title} (tmdb:{tmdb_id})"})
                                    else:
                                        error_count += 1
                                        ctx.inc_metric("errors")
                                        error_items.append({"path": expected_svc_path, "case": "Radarr Update Error", "reason": f"{title} (tmdb:{tmdb_id})"})
                                except Exception as exc:
                                    error_count += 1
                                    ctx.inc_metric("errors")
                                    ctx.log("ERROR", f"[FAIL] Radarr path update {title}: {exc}")
                                    error_items.append({"path": expected_svc_path, "case": "Radarr Update Error", "reason": f"{title} (tmdb:{tmdb_id}) — {exc}"})
                        else:
                            already_ok_count += 1
                            ctx.inc_metric("already_ok")
                        ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                        continue
                    if dry_run:
                        ctx.log("INFO", f"[PLAN] Would register in Radarr: {title} (tmdb:{tmdb_id}) -> {expected_svc_path}")
                        registered_count += 1
                        ctx.inc_metric("planned")
                        registered_items.append({"src": expected_svc_path, "dst": "Radarr", "reason": f"{title} (tmdb:{tmdb_id})"})
                    else:
                        try:
                            add_status, add_err = await arr.add_radarr_movie(tmdb_id, expected_svc_path)
                            if add_status == "added":
                                existing_radarr[tmdb_id] = {"tmdbId": tmdb_id, "path": expected_svc_path}
                                registered_count += 1
                                ctx.inc_metric("registered")
                                ctx.log("INFO", f"[REGISTERED] Radarr: {title} (tmdb:{tmdb_id})")
                                registered_items.append({"src": expected_svc_path, "dst": "Radarr", "reason": f"{title} (tmdb:{tmdb_id})"})
                            elif add_status == "exists":
                                already_ok_count += 1
                                ctx.inc_metric("already_ok")
                            else:
                                error_count += 1
                                ctx.inc_metric("errors")
                                ctx.log("ERROR", f"[FAIL] Radarr {title} (tmdb:{tmdb_id}): {add_err}")
                                error_items.append({"path": expected_svc_path, "case": "Radarr Error", "reason": f"{title} (tmdb:{tmdb_id}) — {add_err}"})
                        except Exception as exc:
                            error_count += 1
                            ctx.inc_metric("errors")
                            ctx.log("ERROR", f"[FAIL] Radarr {title} (tmdb:{tmdb_id}): {exc}")
                            error_items.append({"path": expected_svc_path, "case": "Radarr Error", "reason": f"{title} (tmdb:{tmdb_id}) — {exc}"})
                elif arr_type == "sonarr":
                    try:
                        tvdb_id = await tmdb.fetch_tvdb_id(tmdb_id)
                        if not tvdb_id:
                            skipped_count += 1
                            ctx.inc_metric("skipped")
                            skipped_items.append({"path": name, "case": "No TVDB ID", "reason": f"No TVDB mapping for tmdb:{tmdb_id}"})
                            ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                            continue
                        existing_entry = existing_sonarr.get(tvdb_id)
                        expected_svc_path = map_to_service_path(self.cfg.media_dir, self.cfg.sonarr_media_root, rel_full).rstrip("/")
                        if existing_entry is not None:
                            cur_path = str(existing_entry.get("path") or "").rstrip("/")
                            if cur_path != expected_svc_path:
                                if dry_run:
                                    ctx.log("INFO", f"[PLAN] Would update Sonarr path: {title} ({cur_path} -> {expected_svc_path})")
                                    updated_count += 1
                                    ctx.inc_metric("planned")
                                    updated_items.append({"src": cur_path or name, "dst": expected_svc_path, "reason": f"Sonarr · {title} (tvdb:{tvdb_id})"})
                                else:
                                    ok = await arr.update_sonarr_series_path(existing_entry, expected_svc_path)
                                    if ok:
                                        existing_entry["path"] = expected_svc_path
                                        updated_count += 1
                                        ctx.inc_metric("updated")
                                        ctx.log("INFO", f"[UPDATED] Sonarr path: {title} -> {expected_svc_path}")
                                        updated_items.append({"src": cur_path or name, "dst": expected_svc_path, "reason": f"Sonarr · {title} (tvdb:{tvdb_id})"})
                                    else:
                                        error_count += 1
                                        ctx.inc_metric("errors")
                                        error_items.append({"path": expected_svc_path, "case": "Sonarr Update Error", "reason": f"{title} (tvdb:{tvdb_id})"})
                            else:
                                already_ok_count += 1
                                ctx.inc_metric("already_ok")
                            ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)
                            continue
                        if dry_run:
                            ctx.log("INFO", f"[PLAN] Would register in Sonarr: {title} (tvdb:{tvdb_id}) -> {expected_svc_path}")
                            registered_count += 1
                            ctx.inc_metric("planned")
                            registered_items.append({"src": expected_svc_path, "dst": "Sonarr", "reason": f"{title} (tvdb:{tvdb_id})"})
                        else:
                            add_status, add_err = await arr.add_sonarr_series(tmdb_id, tvdb_id, expected_svc_path)
                            if add_status == "added":
                                existing_sonarr[tvdb_id] = {"tvdbId": tvdb_id, "path": expected_svc_path}
                                registered_count += 1
                                ctx.inc_metric("registered")
                                ctx.log("INFO", f"[REGISTERED] Sonarr: {title} (tvdb:{tvdb_id})")
                                registered_items.append({"src": expected_svc_path, "dst": "Sonarr", "reason": f"{title} (tvdb:{tvdb_id})"})
                            elif add_status == "exists":
                                already_ok_count += 1
                                ctx.inc_metric("already_ok")
                            else:
                                error_count += 1
                                ctx.inc_metric("errors")
                                ctx.log("ERROR", f"[FAIL] Sonarr {title} (tvdb:{tvdb_id}): {add_err}")
                                error_items.append({"path": expected_svc_path, "case": "Sonarr Error", "reason": f"{title} (tvdb:{tvdb_id}) — {add_err}"})
                    except Exception as exc:
                        error_count += 1
                        ctx.inc_metric("errors")
                        ctx.log("ERROR", f"[FAIL] Sonarr {title} (tmdb:{tmdb_id}): {exc}")
                        error_items.append({"path": name, "case": "Sonarr Error", "reason": f"{title} (tmdb:{tmdb_id}) — {exc}"})

                ctx.set_progress(idx, total, stage="Syncing Arr", detail=name)

        ctx.set_progress(total, total, stage="Done", detail="")
        ctx.log(
            "INFO",
            f"Summary (dry_run={dry_run}): {registered_count} {'planned' if dry_run else 'registered'}, "
            f"{updated_count} {'path updates planned' if dry_run else 'paths updated'}, "
            f"{already_ok_count} already up to date, {filtered_count} filtered out, "
            f"{skipped_count} skipped, {error_count} errors",
        )
        return {
            "dry_run": dry_run,
            "total": total,
            "registered": registered_count,
            "updated": updated_count,
            "already_ok": already_ok_count,
            "filtered": filtered_count,
            "skipped": skipped_count,
            "errors": error_count,
            "moved_items": registered_items,
            "updated_items": updated_items,
            "skipped_items": skipped_items,
            "error_items": error_items,
            "groups": build_result_groups(
                make_result_group(
                    "registered_items_plan" if dry_run else "registered_items",
                    registered_items,
                    kind="changes",
                ),
                make_result_group(
                    "updated_items_plan" if dry_run else "updated_items",
                    updated_items,
                    kind="changes",
                ),
                make_result_group("error_items", error_items, kind="issues", tone="danger"),
                make_result_group("skipped_items", skipped_items, kind="issues", tone="warn"),
            ),
        }
