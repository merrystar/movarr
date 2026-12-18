"""SyncPlexmatchJob: backfill missing .plexmatch files for DB-tracked media folders."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from ..core.config import Config, SettingsStore
from ..core.media_meta import (
    read_item_meta,
    read_meta,
    resolve_moved_item_category,
    resolve_title_folder_path,
)
from ..core.state import StateStore
from ..integrations import write_plexmatch_if_needed
from .base import BaseJob, JobRunContext, build_result_groups, make_result_group


class SyncPlexmatchJob(BaseJob):
    """Scan DB-tracked media folders and write missing .plexmatch files using cached or TMDB metadata."""

    supports_dry_run = True
    option_flags = [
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
            "Scan DB-tracked media folders in categories with .plexmatch enabled and generate or "
            "update .plexmatch files from existing .movarr.json / DB metadata."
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

            # For wrapped series folders, target the parent series directory where .movarr.json & .plexmatch live
            target_dir = resolve_title_folder_path(dst_path, media_dir, cat, is_dir=True)
            if target_dir == dst_path:
                _, meta_dir, in_parent = read_item_meta(dst_path, str(rec.get("name") or ""), is_dir=True)
                if in_parent and meta_dir.is_dir():
                    target_dir = meta_dir

            if target_dir in seen_dirs:
                continue
            seen_dirs.add(target_dir)

            try:
                rel_path = target_dir.relative_to(media_dir)
            except ValueError:
                rel_path = Path(target_dir.name)
            targets.append((target_dir, rel_path, rec))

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

        ctx.set_progress(0, 0, stage="Scanning", detail=str(self.cfg.media_dir))
        targets = await asyncio.to_thread(self._collect_tracked_targets)
        total = len(targets)
        ctx.log("INFO", f"Found {total} tracked media folders to check for .plexmatch")
        ctx.set_progress(0, total, stage="Checking", detail="")

        created_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []
        already_ok = 0

        for idx, (full_dir, rel_path, db_row) in enumerate(targets, start=1):
            pm_exists = await asyncio.to_thread((full_dir / ".plexmatch").is_file)
            if not overwrite and pm_exists:
                already_ok += 1
                ctx.inc_metric("already_ok")
                ctx.set_progress(idx, total, stage="Checking", detail=str(rel_path))
                continue

            # Pure local metadata lookup: root .movarr.json first, child .movarr.json & DB fallback (zero external API calls)
            def _load_meta() -> dict[str, Any]:
                m_dict = dict(read_meta(full_dir) or {})
                if not m_dict.get("title") or (m_dict.get("tmdb_id") is None and not m_dict.get("imdb_id")):
                    rec_dst = Path(str(db_row.get("dst_path") or "").strip())
                    if rec_dst.is_dir() and rec_dst != full_dir:
                        child_meta = read_meta(rec_dst) or {}
                        for k in ("title", "tmdb_id", "imdb_id", "media_type"):
                            if not m_dict.get(k) and child_meta.get(k):
                                m_dict[k] = child_meta[k]
                return m_dict

            meta = await asyncio.to_thread(_load_meta)
            c_title = str(meta.get("title") or db_row.get("matched_title") or "").strip()
            c_tmdb = meta.get("tmdb_id") if meta.get("tmdb_id") is not None else db_row.get("tmdb_id")
            c_imdb = str(meta.get("imdb_id") or db_row.get("imdb_id") or "").strip()
            if not c_title or (not c_tmdb and not c_imdb):
                ctx.log("INFO", f"[SKIP] incomplete metadata | {rel_path} (run Refresh Metadata first)")
                skipped_items.append({
                    "path": str(rel_path),
                    "case": "Incomplete Metadata",
                    "reason": "Missing cached title or TMDB/IMDb ID (run Refresh Metadata first)",
                })
                ctx.inc_metric("skipped")
                ctx.set_progress(idx, total, stage="Checking", detail=str(rel_path))
                continue

            matched_title = c_title
            tmdb_id = int(c_tmdb) if c_tmdb else None
            imdb_id = c_imdb
            if isinstance(meta.get("plexmatch_include_episodes"), bool):
                include_eps = bool(meta["plexmatch_include_episodes"])
            else:
                include_eps = str(meta.get("media_type") or "").lower() == "tv"

            wrote = await asyncio.to_thread(
                write_plexmatch_if_needed,
                full_dir,
                matched_title,
                tmdb_id,
                dry_run=dry_run,
                imdb_id=imdb_id,
                overwrite=overwrite,
                include_episodes=include_eps,
                video_exts=self.settings.video_extensions,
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
            "groups": build_result_groups(
                make_result_group("planned_changes" if dry_run else "created_files", created_items, kind="changes"),
                make_result_group("skipped_items", skipped_items, kind="issues", tone="warn"),
            ),
        }
