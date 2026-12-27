"""SyncRepairJob: repair broken relative symlinks, backfill .movarr.json, and re-sync/restore movarr.db."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from ..core.config import Config, SettingsStore
from ..core.media_meta import (
    MOVARR_META_FILENAME,
    cleanup_meta_for_record,
    get_source_original_name,
    invalidate_meta_cache,
    pop_loose_file_meta,
    read_meta,
    record_folder_source,
    record_loose_file_meta,
    resolve_meta_country,
)
from ..core.mixed_pack import dump_split, load_split
from ..core.mover import _create_relative_symlink
from ..core.state import StateStore
from .base import BaseJob, JobRunContext, build_result_groups, make_result_group
from .reorganize import resolve_category_scan_roots

# Safety threshold: skip automatic Pass 4 pruning when this many moved rows exist
# yet zero destinations were confirmed on disk (protects against unmounted NFS/USB shares).
MASS_PRUNE_MIN_RECORDS = 5


def _resolve_broken_symlink_inbox_target(
    link_path: Path,
    inbox_dir: Path,
    *,
    folder_root: Path | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> Path | None:
    """Resolve the original file in INBOX_DIR for a broken relative symlink."""
    # Case 1: Match against .movarr.json folder sources when available
    if folder_root is not None and sources:
        rel_in_folder = link_path.relative_to(folder_root)
        for src in sources:
            src_name = get_source_original_name(src)
            if not src_name:
                continue
            is_file = bool(src.get("is_file", False))
            if is_file:
                sidecars = src.get("sidecars") if isinstance(src.get("sidecars"), list) else []
                if link_path.name == src_name or link_path.name in sidecars:
                    cand = inbox_dir / link_path.name
                    if cand.exists():
                        return cand
            else:
                cand = inbox_dir / src_name / rel_in_folder
                if cand.exists():
                    return cand

    # Case 2: Direct filename match in INBOX_DIR (loose unwrapped single file)
    direct = inbox_dir / link_path.name
    if direct.exists():
        return direct

    # Case 3: Strip leading '../' segments from raw relative symlink target and match under INBOX_DIR
    try:
        raw = os.readlink(link_path)
    except OSError:
        return None
    if os.path.isabs(raw):
        return None
    parts = [p for p in Path(raw).parts if p not in ("..", ".")]
    inbox_name = inbox_dir.name
    for idx in range(len(parts)):
        # Sub-case 3a: Drop matching inbox folder name prefix (e.g. 'Torrent/Show/ep.mkv' -> 'Show/ep.mkv')
        if parts[idx] == inbox_name and idx + 1 < len(parts):
            cand = inbox_dir.joinpath(*parts[idx + 1 :])
            if cand.exists():
                return cand
        cand = inbox_dir.joinpath(*parts[idx:])
        if cand.exists():
            return cand
    return None


def _scan_category_roots(
    media_dir: Path,
    scan_roots: list[Path],
) -> tuple[list[tuple[Path, dict[str, Any]]], list[tuple[Path, dict[str, Any]]], dict[str, list[Path]], list[Path]]:
    """Scan configured category roots using os.scandir() off the event loop (safe for large NFS mounts)."""
    folder_meta_dirs: list[tuple[Path, dict[str, Any]]] = []
    bucket_meta_dirs: list[tuple[Path, dict[str, Any]]] = []
    loose_file_index: dict[str, list[Path]] = {}
    all_symlinks: list[Path] = []
    visited_dirs: set[Path] = set()

    for root_dir in scan_roots:
        if not root_dir.is_dir():
            continue
        stack: list[Path] = [root_dir]
        while stack:
            rpath = stack.pop()
            if rpath in visited_dirs:
                continue
            visited_dirs.add(rpath)

            try:
                with os.scandir(rpath) as it:
                    entries = list(it)
            except OSError:
                continue

            has_meta_file = any(e.name == MOVARR_META_FILENAME and not e.is_dir(follow_symlinks=False) for e in entries)
            meta = read_meta(rpath, use_cache=False) if has_meta_file else None
            has_sources = bool(meta and isinstance(meta.get("sources"), list) and meta["sources"])
            has_files_map = bool(meta and isinstance(meta.get("files"), dict) and meta["files"])
            if has_sources and meta is not None:
                folder_meta_dirs.append((rpath, meta))
            if has_files_map and meta is not None:
                bucket_meta_dirs.append((rpath, meta))

            subdirs: list[Path] = []
            for entry in entries:
                fn = entry.name
                if fn.startswith("."):
                    continue
                try:
                    is_link = entry.is_symlink()
                    is_dir = not is_link and entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                fp = Path(entry.path)
                if is_dir:
                    subdirs.append(fp)
                    continue
                if is_link:
                    all_symlinks.append(fp)
                if not has_sources:
                    loose_file_index.setdefault(fn, []).append(fp)

            if subdirs:
                subdirs.sort(key=lambda p: p.name.lower(), reverse=True)
                stack.extend(subdirs)

    return folder_meta_dirs, bucket_meta_dirs, loose_file_index, all_symlinks


class SyncRepairJob(BaseJob):
    """Backfill .movarr.json, repair broken relative symlinks after manual moves, and re-sync/restore DB state."""

    supports_dry_run = True
    option_flags = [
        {"key": "full_sync", "label": "Force Full Sync (refresh all DB records from .movarr.json)", "default": False},
    ]

    def __init__(self, cfg: Config, settings: SettingsStore, state: StateStore) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state

    @property
    def id(self) -> str:
        return "sync_repair"

    @property
    def name(self) -> str:
        return "Sync DB & File System"

    @property
    def description(self) -> str:
        return (
            "Reconcile movarr.db with the file system and .movarr.json files: restore or update DB history from .movarr.json, "
            "backfill missing .movarr.json entries from DB as incomplete, prune DB records missing from disk, and repair broken relative symlinks after manual moves."
        )

    def _category_scan_roots(self) -> list[Path]:
        roots: list[Path] = []
        seen: set[Path] = set()
        for cat in self.settings.categories:
            for root_dir, _, _ in resolve_category_scan_roots(self.cfg.media_dir, cat, self.settings.categories):
                if root_dir in seen or not root_dir.is_dir():
                    continue
                seen.add(root_dir)
                roots.append(root_dir)
        return roots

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
        invalidate_meta_cache()
        full_sync = bool((options or {}).get("full_sync", False))

        media_dir = self.cfg.media_dir
        inbox_dir = self.cfg.torrent_dir
        if not media_dir.is_dir():
            ctx.log("WARNING", f"MEDIA_DIR does not exist: {media_dir}")
            return {"repaired_links": 0, "orphaned_links": 0, "synced_records": 0, "backfilled_meta": 0}

        repaired_links = 0
        orphaned_links = 0
        synced_records = 0
        backfilled_meta = 0
        migrated_meta = 0
        pruned_meta = 0
        pruned_records = 0
        confirmed_present_ids: set[str] = set()
        confirmed_present_dsts: set[str] = set()
        actions_log: list[dict[str, str]] = []

        # Pass 0: Repair missing dst_path in legacy DB records & backfill missing .movarr.json for moved items
        moved_rows = self.state.list_items(status="moved")
        ctx.set_progress(0, len(moved_rows), stage="Backfilling DB & .movarr.json", detail="")
        for idx, rec in enumerate(moved_rows, start=1):
            name = str(rec.get("name") or "")
            cat_rel = str(rec.get("category") or "").strip("/")
            dst_raw = str(rec.get("dst_path") or "").strip()
            if not name:
                continue

            resolved_path: Path | None = None
            if dst_raw and (Path(dst_raw).exists() or Path(dst_raw).is_symlink()):
                resolved_path = Path(dst_raw)
            elif cat_rel:
                cand = media_dir / cat_rel / name
                if cand.exists() or cand.is_symlink():
                    resolved_path = cand

            if resolved_path is None:
                continue
            if rec.get("id"):
                confirmed_present_ids.add(str(rec["id"]))
            confirmed_present_dsts.add(str(resolved_path))

            # Backfill missing dst_path on legacy DB rows (e.g. Friends moved before dst_path existed)
            if dst_raw != str(resolved_path):
                if not dry_run:
                    self.state.set(
                        name,
                        item_id=str(rec.get("id") or "") or None,
                        status="moved",
                        dst_path=str(resolved_path),
                    )
                synced_records += 1
                ctx.inc_metric("synced_records")
                rel_p = resolved_path.relative_to(media_dir).as_posix() if media_dir in resolved_path.parents else str(resolved_path)
                actions_log.append({"src": name, "dst": rel_p, "reason": "Repaired missing dst_path in DB"})
                ctx.log("INFO", f"[{'PLAN' if dry_run else 'FIX-DST'}] {name} -> {resolved_path}")

            # Backfill missing .movarr.json for existing moved folders / loose files
            if resolved_path.is_dir():
                meta = read_meta(resolved_path)
                has_src = bool(
                    meta
                    and isinstance(meta.get("sources"), list)
                    and any(get_source_original_name(s) == name for s in meta["sources"])
                )
                if not has_src:
                    if not dry_run:
                        record_folder_source(
                            resolved_path,
                            source_name=name,
                            is_file=False,
                            move_backend=self.cfg.move_backend,
                            split=load_split(rec.get("split")),
                            title=str(rec.get("matched_title") or ""),
                            tmdb_id=rec.get("tmdb_id"),
                            incomplete=True,
                        )
                    backfilled_meta += 1
                    ctx.inc_metric("backfilled_meta")
                    actions_log.append({
                        "src": name,
                        "dst": str(resolved_path.relative_to(media_dir).as_posix()) if media_dir in resolved_path.parents else str(resolved_path),
                        "reason": "Backfilled .movarr.json",
                    })
                    ctx.log("INFO", f"[{'PLAN' if dry_run else 'META-BACKFILL'}] {resolved_path / MOVARR_META_FILENAME}")
            else:
                parent = resolved_path.parent
                meta = read_meta(parent)
                in_sources = bool(
                    meta
                    and isinstance(meta.get("sources"), list)
                    and any(get_source_original_name(s) == name for s in meta["sources"])
                )
                in_files = bool(
                    meta
                    and isinstance(meta.get("files"), dict)
                    and resolved_path.name in meta["files"]
                )
                if not in_sources and not in_files:
                    if not dry_run:
                        record_loose_file_meta(
                            parent,
                            resolved_path.name,
                            move_backend=self.cfg.move_backend,
                            title=str(rec.get("matched_title") or ""),
                            tmdb_id=rec.get("tmdb_id"),
                            incomplete=True,
                        )
                    backfilled_meta += 1
                    ctx.inc_metric("backfilled_meta")
                    actions_log.append({
                        "src": name,
                        "dst": str(resolved_path.relative_to(media_dir).as_posix()) if media_dir in resolved_path.parents else str(resolved_path),
                        "reason": "Backfilled loose-file .movarr.json",
                    })
                    ctx.log("INFO", f"[{'PLAN' if dry_run else 'META-BACKFILL'}] {parent / MOVARR_META_FILENAME} ({resolved_path.name})")

            if idx % 20 == 0:
                ctx.set_progress(idx, len(moved_rows), stage="Backfilling DB & .movarr.json", detail=name)
                await asyncio.sleep(0)

        # Scan configured category roots one-by-one in a worker thread with live per-root progress
        scan_roots = self._category_scan_roots()
        folder_meta_dirs: list[tuple[Path, dict[str, Any]]] = []
        bucket_meta_dirs: list[tuple[Path, dict[str, Any]]] = []
        loose_file_index: dict[str, list[Path]] = {}
        all_symlinks: list[Path] = []
        for root_idx, root_dir in enumerate(scan_roots, start=1):
            rel_root = root_dir.relative_to(media_dir).as_posix()
            ctx.set_progress(root_idx - 1, len(scan_roots), stage="Scanning category folders", detail=rel_root)
            ctx.log("INFO", f"[SCAN] ({root_idx}/{len(scan_roots)}) {rel_root}")
            f_dirs, b_dirs, l_idx, syms = await asyncio.to_thread(_scan_category_roots, media_dir, [root_dir])
            folder_meta_dirs.extend(f_dirs)
            bucket_meta_dirs.extend(b_dirs)
            for k, v in l_idx.items():
                loose_file_index.setdefault(k, []).extend(v)
            all_symlinks.extend(syms)
            ctx.set_progress(root_idx, len(scan_roots), stage="Scanning category folders", detail=rel_root)

        repaired_set: set[Path] = set()
        # Index symlinks collected during the single scandir pass by their owning .movarr.json folder
        # so Pass 1 does not trigger a second os.walk() over every media directory.
        folder_meta_set = {folder for folder, _ in folder_meta_dirs}
        symlinks_by_folder: dict[Path, list[Path]] = {}
        for fp in all_symlinks:
            cur = fp.parent
            while cur != media_dir and cur != cur.parent:
                if cur in folder_meta_set:
                    symlinks_by_folder.setdefault(cur, []).append(fp)
                    break
                cur = cur.parent

        total_steps = len(folder_meta_dirs) + len(bucket_meta_dirs) + len(all_symlinks)
        done_steps = 0
        ctx.set_progress(0, total_steps, stage="Syncing & Repairing", detail="")

        # Pass 1: Folder-level .movarr.json (relink broken symlinks + restore/sync DB records)
        for folder, meta in folder_meta_dirs:
            sources = meta.get("sources") or []
            folder_links = symlinks_by_folder.get(folder) or []
            broken_links: list[Path] = (
                await asyncio.to_thread(lambda links=folder_links: [fp for fp in links if not fp.exists()])
                if folder_links
                else []
            )
            for fp in broken_links:
                target = _resolve_broken_symlink_inbox_target(
                    fp, inbox_dir, folder_root=folder, sources=sources
                )
                repaired_set.add(fp)
                if target is not None:
                    rel_fp = fp.relative_to(media_dir).as_posix()
                    if not dry_run:
                        fp.unlink()
                        _create_relative_symlink(target, fp)
                    repaired_links += 1
                    ctx.inc_metric("repaired_links")
                    actions_log.append({"src": rel_fp, "dst": str(target), "reason": "Repaired symlink"})
                    ctx.log("INFO", f"[{'PLAN' if dry_run else 'REPAIR'}] {rel_fp} -> {target}")
                else:
                    orphaned_links += 1
                    ctx.inc_metric("orphaned_links")
                    ctx.log("WARNING", f"[ORPHAN] Broken symlink with missing Inbox source: {fp}")

            rel_parent = folder.parent.relative_to(media_dir).as_posix() if folder != media_dir else ""
            for src in sources:
                src_name = get_source_original_name(src)
                if not src_name:
                    continue
                is_file = bool(src.get("is_file", False))
                is_wrapped_folder = bool(src.get("wrapped_folder", False))
                if is_file:
                    expected_dst = folder / src_name
                elif is_wrapped_folder:
                    expected_dst = folder / str(src.get("leaf_name") or src_name)
                else:
                    expected_dst = folder
                if expected_dst.exists() or expected_dst.is_symlink():
                    confirmed_present_dsts.add(str(expected_dst))
                existing_rec = self.state.get_moved(src_name, dst_path=str(expected_dst)) or self.state.get_moved(src_name)
                needs_sync = (
                    existing_rec is None
                    or existing_rec.get("status") != "moved"
                    or existing_rec.get("dst_path") != str(expected_dst)
                    or existing_rec.get("category") != rel_parent
                    or bool(src.get("split") and not existing_rec.get("split"))
                )
                if full_sync or needs_sync:
                    _, resolved_country = resolve_meta_country(
                        meta,
                        tmdb_language=self.cfg.tmdb_language,
                        home_country=self.settings.home_country,
                    )
                    if not dry_run:
                        self.state.set(
                            src_name,
                            item_id=str(existing_rec["id"]) if existing_rec else None,
                            status="moved",
                            category=rel_parent,
                            locale=resolved_country or None,
                            matched_title=str(meta.get("title") or ""),
                            tmdb_id=meta.get("tmdb_id"),
                            imdb_id=str(meta.get("imdb_id") or ""),
                            src_path=str(inbox_dir / src_name),
                            dst_path=str(expected_dst),
                            split=dump_split(load_split(src.get("split"))) or (existing_rec or {}).get("split") or "",
                        )
                    synced_records += 1
                    ctx.inc_metric("synced_records")
                    actions_log.append({
                        "src": src_name,
                        "dst": str(expected_dst.relative_to(media_dir).as_posix()),
                        "reason": "Synced DB from .movarr.json",
                    })
                    ctx.log("INFO", f"[{'PLAN' if dry_run else 'SYNC-DB'}] {src_name} -> {expected_dst}")

            done_steps += 1
            if done_steps % 10 == 0 or done_steps == total_steps:
                ctx.set_progress(done_steps, total_steps, stage="Syncing folders", detail=folder.name)
                await asyncio.sleep(0)

        # Pass 2: Bucket-level .movarr.json["files"] (sync DB, migrate manually moved loose files, prune deleted)
        for bucket_dir, meta in bucket_meta_dirs:
            files_map = dict(meta.get("files") or {})
            for fname, entry in files_map.items():
                if not isinstance(entry, dict):
                    continue
                cur_fp = bucket_dir / fname
                if cur_fp.exists() or cur_fp.is_symlink():
                    confirmed_present_dsts.add(str(cur_fp))
                    rel_bucket = bucket_dir.relative_to(media_dir).as_posix() if bucket_dir != media_dir else ""
                    existing_rec = self.state.get_moved(fname, dst_path=str(cur_fp)) or self.state.get_moved(fname)
                    if full_sync or (
                        existing_rec is None
                        or existing_rec.get("status") != "moved"
                        or existing_rec.get("dst_path") != str(cur_fp)
                        or existing_rec.get("category") != rel_bucket
                    ):
                        if not dry_run:
                            self.state.set(
                                fname,
                                item_id=str(existing_rec["id"]) if existing_rec else None,
                                status="moved",
                                category=rel_bucket,
                                matched_title=str(entry.get("title") or ""),
                                tmdb_id=entry.get("tmdb_id"),
                                imdb_id=str(entry.get("imdb_id") or ""),
                                src_path=str(inbox_dir / fname),
                                dst_path=str(cur_fp),
                            )
                        synced_records += 1
                        ctx.inc_metric("synced_records")
                else:
                    matches = [p for p in loose_file_index.get(fname, []) if p.parent != bucket_dir]
                    if len(matches) == 1:
                        new_fp = matches[0]
                        confirmed_present_dsts.add(str(new_fp))
                        new_rel_bucket = new_fp.parent.relative_to(media_dir).as_posix() if new_fp.parent != media_dir else ""
                        if not dry_run:
                            _, resolved_entry_country = resolve_meta_country(
                                entry,
                                tmdb_language=self.cfg.tmdb_language,
                                home_country=self.settings.home_country,
                            )
                            pop_loose_file_meta(bucket_dir, fname)
                            record_loose_file_meta(
                                new_fp.parent,
                                fname,
                                move_backend=str(entry.get("move_backend") or self.cfg.move_backend),
                                sidecars=entry.get("sidecars"),
                                category_id=str(entry.get("category_id") or ""),
                                media_type=str(entry.get("media_type") or ""),
                                title=str(entry.get("title") or ""),
                                original_title=str(entry.get("original_title") or ""),
                                year=entry.get("year"),
                                origin_country=entry.get("origin_country") if isinstance(entry.get("origin_country"), list) else None,
                                original_language=str(entry.get("original_language") or ""),
                                primary_genre=str(entry.get("primary_genre") or ""),
                                tmdb_id=entry.get("tmdb_id"),
                                imdb_id=str(entry.get("imdb_id") or ""),
                            )
                            existing_moved = self.state.get_moved(fname, dst_path=str(cur_fp)) or self.state.get_moved(fname)
                            self.state.set(
                                fname,
                                item_id=str(existing_moved["id"]) if existing_moved else None,
                                status="moved",
                                category=new_rel_bucket,
                                locale=resolved_entry_country or None,
                                matched_title=str(entry.get("title") or ""),
                                tmdb_id=entry.get("tmdb_id"),
                                imdb_id=str(entry.get("imdb_id") or ""),
                                src_path=str(inbox_dir / fname),
                                dst_path=str(new_fp),
                            )
                        migrated_meta += 1
                        synced_records += 1
                        ctx.inc_metric("migrated_meta")
                        ctx.inc_metric("synced_records")
                        actions_log.append({
                            "src": fname,
                            "dst": new_fp.relative_to(media_dir).as_posix(),
                            "reason": "Migrated loose-file metadata & DB",
                        })
                        ctx.log("INFO", f"[{'PLAN' if dry_run else 'MIGRATE'}] {fname} -> {new_fp}")
                    else:
                        if not dry_run:
                            pop_loose_file_meta(bucket_dir, fname)
                        pruned_meta += 1
                        ctx.inc_metric("pruned_meta")
                        ctx.log("INFO", f"[{'PLAN' if dry_run else 'PRUNE'}] Removed stale metadata entry: {fname}")

            done_steps += 1
            if done_steps % 10 == 0 or done_steps == total_steps:
                ctx.set_progress(done_steps, total_steps, stage="Syncing loose files", detail=bucket_dir.name)
                await asyncio.sleep(0)

        # Pass 3: Repair any remaining broken symlinks (e.g. unwrapped loose files or folders without .movarr.json)
        for fp in all_symlinks:
            done_steps += 1
            if fp in repaired_set:
                continue
            if fp.is_symlink() and not fp.exists():
                target = _resolve_broken_symlink_inbox_target(fp, inbox_dir)
                if target is not None:
                    rel_fp = fp.relative_to(media_dir).as_posix()
                    if not dry_run:
                        fp.unlink()
                        _create_relative_symlink(target, fp)
                    repaired_links += 1
                    ctx.inc_metric("repaired_links")
                    actions_log.append({"src": rel_fp, "dst": str(target), "reason": "Repaired loose symlink"})
                    ctx.log("INFO", f"[{'PLAN' if dry_run else 'REPAIR'}] {rel_fp} -> {target}")
                else:
                    orphaned_links += 1
                    ctx.inc_metric("orphaned_links")
                    ctx.log("WARNING", f"[ORPHAN] Broken symlink with missing Inbox source: {fp}")
            if done_steps % 25 == 0 or done_steps == total_steps:
                ctx.set_progress(done_steps, total_steps, stage="Checking symlinks", detail=fp.name)
                await asyncio.sleep(0)

        # Pass 4: Always prune moved DB records whose destination no longer exists on disk (guarded against unmounted shares)
        if not scan_roots:
            ctx.log(
                "WARNING",
                "[PRUNE-SKIP] Skipping missing-record pruning because no configured category folders exist under MEDIA_DIR.",
            )
        else:
            remaining_moved = self.state.list_items(status="moved")
            if (
                len(remaining_moved) >= MASS_PRUNE_MIN_RECORDS
                and not confirmed_present_ids
                and not confirmed_present_dsts
            ):
                ctx.log(
                    "WARNING",
                    f"[PRUNE-SKIP] Skipping missing-record pruning: {len(remaining_moved)} moved record(s) in DB "
                    "but zero destinations confirmed on disk (media share may be unmounted).",
                )
            else:
                ctx.set_progress(0, len(remaining_moved), stage="Pruning missing records", detail="")
                for rec in remaining_moved:
                    rec_id = str(rec.get("id") or "").strip()
                    name = str(rec.get("name") or "")
                    dst_raw = str(rec.get("dst_path") or "").strip()
                    if not name:
                        continue
                    if (rec_id and rec_id in confirmed_present_ids) or (dst_raw and dst_raw in confirmed_present_dsts):
                        continue
                    cat_rel = str(rec.get("category") or "").strip("/")
                    exists_on_disk = False
                    if dst_raw and (Path(dst_raw).exists() or Path(dst_raw).is_symlink()):
                        exists_on_disk = True
                    elif cat_rel:
                        cand = media_dir / cat_rel / name
                        if cand.exists() or cand.is_symlink():
                            exists_on_disk = True
                    if exists_on_disk:
                        continue

                    if not dry_run:
                        cleanup_meta_for_record(media_dir, rec)
                        if rec_id:
                            self.state.delete_by_id(rec_id)
                    pruned_records += 1
                    ctx.inc_metric("pruned_records")
                    target_label = dst_raw or (f"{cat_rel}/{name}" if cat_rel else "(missing)")
                    actions_log.append({
                        "src": name,
                        "dst": target_label,
                        "reason": "Pruned missing moved record",
                    })
                    ctx.log("INFO", f"[{'PLAN' if dry_run else 'PRUNE-DB'}] Missing from disk: {name} ({target_label})")

        invalidate_meta_cache()

        ctx.set_progress(total_steps, total_steps, stage="Done", detail="")
        ctx.log(
            "INFO",
            f"Summary (dry_run={dry_run}): {backfilled_meta} backfilled .movarr.json, "
            f"{repaired_links} repaired links, {orphaned_links} orphaned, "
            f"{synced_records} DB synced, {migrated_meta} migrated, {pruned_meta} pruned meta, "
            f"{pruned_records} pruned records",
        )
        sync_group_items = [
            {
                "path": item["dst"],
                "case": item["reason"],
                "reason": item["src"] if item["src"] != item["dst"] else "",
            }
            for item in actions_log
        ]
        return {
            "dry_run": dry_run,
            "backfilled_meta": backfilled_meta,
            "repaired_links": repaired_links,
            "orphaned_links": orphaned_links,
            "synced_records": synced_records,
            "migrated_meta": migrated_meta,
            "pruned_meta": pruned_meta,
            "pruned_records": pruned_records,
            "moved_items": actions_log,
            "groups": build_result_groups(
                make_result_group(
                    "planned_changes" if dry_run else "synced_items",
                    sync_group_items,
                    kind="issues",
                    tone="default",
                ),
            ),
        }
