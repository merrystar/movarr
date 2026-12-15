"""SyncPlexmatchJob: backfill missing .plexmatch files for DB-tracked media folders."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiohttp

from ..classifiers import build_metadata_router, classify_item
from ..core.config import Config, SettingsStore
from ..core.media_meta import read_meta, resolve_moved_item_category
from ..core.state import StateStore
from ..integrations import write_plexmatch_if_needed
from .base import BaseJob, JobRunContext


class SyncPlexmatchJob(BaseJob):
    """Scan DB-tracked media folders and write missing .plexmatch files using cached or TMDB metadata."""

    supports_dry_run = True
    option_flags = [
        {"key": "ignore_cached_meta", "label": "Re-fetch metadata (ignore existing classification)", "default": False},
        {"key": "overwrite", "label": "Overwrite existing .plexmatch files", "default": False},
    ]

    def __init__(self, cfg: Config, settings: SettingsStore, state: StateStore | None = None) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state

    @property
    def id(self) -> str:
        return "sync_plexmatch"

    @property
    def name(self) -> str:
        return "Sync .plexmatch Files"

    @property
    def description(self) -> str:
        return (
            "Scan DB-tracked media folders in categories with .plexmatch enabled and generate "
            "missing .plexmatch files from existing classification or metadata matches."
        )

    def _collect_tracked_targets(self) -> list[tuple[Path, Path, dict[str, Any]]]:
        """Collect unique (full_dir, rel_path, db_row) for DB-tracked directory items with .plexmatch enabled."""
        if self.state is None:
            return []

        targets: list[tuple[Path, Path, dict[str, Any]]] = []
        seen_dirs: set[Path] = set()
        media_dir = self.cfg.media_dir

        for rec in self.state.list_items(status="moved"):
            dst_raw = str(rec.get("dst_path") or "").strip()
            if not dst_raw:
                continue
            dst_path = Path(dst_raw)
            if not dst_path.is_dir():
                continue

            cat = resolve_moved_item_category(rec, media_dir, self.settings.categories)
            if not cat or not self.settings.should_write_plexmatch(cat.id):
                continue

            if dst_path in seen_dirs:
                continue
            seen_dirs.add(dst_path)

            try:
                rel_path = dst_path.relative_to(media_dir)
            except ValueError:
                rel_path = Path(dst_path.name)
            targets.append((dst_path, rel_path, rec))

        targets.sort(key=lambda item: str(item[1]).lower())
        return targets

    async def run(
        self,
        ctx: JobRunContext,
        *,
        dry_run: bool = False,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)
        if self.state is not None:
            self.state.reload_if_changed()
        opts = options or {}
        overwrite = bool(opts.get("overwrite", False))
        force_rematch = bool(opts.get("ignore_cached_meta") or opts.get("force_rematch", False))

        ctx.set_progress(0, 0, stage="Scanning", detail=str(self.cfg.media_dir))
        targets = self._collect_tracked_targets()
        total = len(targets)
        ctx.log("INFO", f"Found {total} tracked media folders to check for .plexmatch")
        ctx.set_progress(0, total, stage="Checking", detail="")

        created_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []
        already_ok = 0

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)

            for idx, (full_dir, rel_path, db_row) in enumerate(targets, start=1):
                if not overwrite and (full_dir / ".plexmatch").is_file():
                    already_ok += 1
                    ctx.inc_metric("already_ok")
                    ctx.set_progress(idx, total, stage="Checking", detail=str(rel_path))
                    continue

                matched_title = ""
                tmdb_id: int | None = None
                imdb_id = ""

                # Case 1: Fast path using cached .movarr.json or DB metadata (zero external API calls)
                if not force_rematch:
                    meta = read_meta(full_dir) or {}
                    c_title = str(meta.get("title") or db_row.get("matched_title") or "").strip()
                    c_tmdb = meta.get("tmdb_id") if meta.get("tmdb_id") is not None else db_row.get("tmdb_id")
                    c_imdb = str(meta.get("imdb_id") or db_row.get("imdb_id") or "").strip()
                    if c_title and (c_tmdb or c_imdb):
                        matched_title = c_title
                        tmdb_id = int(c_tmdb) if c_tmdb else None
                        imdb_id = c_imdb

                # Case 2: Query metadata providers only (skip AI since AI never returns TMDB/IMDb IDs)
                if not matched_title:
                    ctx.set_progress(idx - 1, total, stage="Matching metadata", detail=str(rel_path))
                    res = await classify_item(full_dir, self.cfg, self.settings, tmdb, None)
                    if (not res.tmdb_id and not res.imdb_id) or not res.matched_title:
                        ctx.log("INFO", f"[SKIP] {res.case_label} | {rel_path} ({res.reason})")
                        skipped_items.append({"path": str(rel_path), "case": res.case_label, "reason": res.reason})
                        ctx.inc_metric("skipped")
                        ctx.set_progress(idx, total, stage="Checking", detail=str(rel_path))
                        continue
                    matched_title = res.matched_title
                    tmdb_id = res.tmdb_id
                    imdb_id = res.imdb_id

                wrote = write_plexmatch_if_needed(
                    full_dir,
                    matched_title,
                    tmdb_id,
                    dry_run=dry_run,
                    imdb_id=imdb_id,
                    overwrite=overwrite,
                )
                if wrote:
                    tag = "PLAN" if dry_run else "CREATED"
                    id_note = f"tmdb:{tmdb_id}" if tmdb_id else f"imdb:{imdb_id}"
                    ctx.log("INFO", f"[{tag}] {rel_path}/.plexmatch -> title={matched_title!r} {id_note}")
                    created_items.append({
                        "src": str(rel_path),
                        "dst": f"{rel_path}/.plexmatch",
                        "reason": f"{matched_title} ({id_note})",
                    })
                    ctx.inc_metric("planned" if dry_run else "created")
                else:
                    already_ok += 1
                    ctx.inc_metric("already_ok")
                ctx.set_progress(idx, total, stage="Checking", detail=str(rel_path))

        ctx.set_progress(total, total, stage="Done", detail="")
        ctx.log(
            "INFO",
            f"Summary (dry_run={dry_run}): {len(created_items)} {'planned' if dry_run else 'created'}, "
            f"{already_ok} already present, {len(skipped_items)} skipped",
        )
        return {
            "dry_run": dry_run,
            "total": total,
            "created": len(created_items),
            "already_ok": already_ok,
            "skipped": len(skipped_items),
            "moved_items": created_items,
            "skipped_items": skipped_items,
        }
