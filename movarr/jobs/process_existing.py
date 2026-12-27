"""ProcessExistingInboxJob: classify and move pre-existing Inbox items skipped on initial snapshot."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

import aiohttp

from ..classifiers import AIDecisionRouter, Classification, build_metadata_router, classify_item
from ..core.config import Config, SettingsStore
from ..core.state import StateStore
from ..integrations import TransmissionClient
from .base import (
    BaseJob,
    DryRunClassificationCache,
    JobRunContext,
    build_result_groups,
    make_path_cache_key,
    make_result_group,
    make_settings_fingerprint,
)

MoveCallback = Callable[
    [str, str, str, bool, str | None, str, int | None],
    Awaitable[tuple[bool, str]],
]
SplitCallback = Callable[[str, Classification], Awaitable[tuple[bool, str]]]
PromptCallback = Callable[[str, Classification], Awaitable[None]]


class ProcessExistingInboxJob(BaseJob):
    """Process pre-existing Inbox items that were safely skipped during the initial snapshot."""

    supports_dry_run = True

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        state: StateStore,
        move_callback: MoveCallback | None = None,
        prompt_callback: PromptCallback | None = None,
        split_callback: SplitCallback | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state
        self._move_callback = move_callback
        self._prompt_callback = prompt_callback
        self._split_callback = split_callback
        self._dry_run_cache = DryRunClassificationCache(ttl_sec=600.0)

    def dry_run_cache_status(self) -> dict[str, Any] | None:
        self.settings.reload_if_changed()
        return self._dry_run_cache.status(make_settings_fingerprint(self.settings))

    @property
    def id(self) -> str:
        return "process_existing_inbox"

    @property
    def name(self) -> str:
        return "Process Existing Inbox"

    @property
    def description(self) -> str:
        return (
            "Classify and process pre-existing Inbox items that were skipped on first launch "
            "(equivalent to --include-existing)."
        )

    async def run(self, ctx: JobRunContext, *, dry_run: bool = False) -> dict[str, Any]:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)
        self.state.reload_if_changed()

        if not self.cfg.torrent_dir.is_dir():
            raise RuntimeError(f"Inbox folder not accessible: {self.cfg.torrent_dir}")

        existing_records = self.state.list_items(status="existing_skipped")
        targets = [
            self.cfg.torrent_dir / str(rec["name"])
            for rec in existing_records
            if rec.get("name") and (self.cfg.torrent_dir / str(rec["name"])).exists()
        ]
        total = len(targets)
        ctx.log("INFO", f"Found {total} pre-existing Inbox item(s) to process (dry_run={dry_run})")
        ctx.set_progress(0, total, stage="Processing", detail="")

        moved_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []
        error_items: list[dict[str, str]] = []
        cache_hits = 0
        settings_fp = make_settings_fingerprint(self.settings)

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)
            ai = AIDecisionRouter(self.cfg, self.settings, session)
            tr = TransmissionClient(self.cfg, session)

            for idx, p in enumerate(targets, start=1):
                ctx.set_progress(idx - 1, total, stage="Classifying", detail=p.name)
                if self.settings.integration_enabled("transmission") and await tr.is_active_download(p.name):
                    ctx.log("INFO", f"[ACTIVE] {p.name}")
                    skipped_items.append({"path": p.name, "case": "Active Download", "reason": "Downloading/verifying in Transmission"})
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Processing", detail=p.name)
                    continue

                cache_key = make_path_cache_key(p, settings_fp)
                cached_res = None if dry_run else self._dry_run_cache.pop(cache_key)
                if cached_res is not None:
                    res = cached_res
                    cache_hits += 1
                else:
                    res = await classify_item(p, self.cfg, self.settings, tmdb, ai, allow_split=True)
                    if dry_run:
                        self._dry_run_cache.put(cache_key, res)
                ctx.log(
                    "INFO",
                    f"[{res.case_label}] {p.name} -> action={res.action} cat={res.category or '-'} ({res.reason})",
                )

                if res.action == "skip":
                    if not dry_run:
                        self.state.set(p.name, status="skipped", reason=res.reason)
                    skipped_items.append({"path": p.name, "case": res.case_label, "reason": res.reason})
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Processing", detail=p.name)
                    continue

                if dry_run:
                    if res.action == "auto" and res.category:
                        cat = self.settings.get_category(res.category)
                        dst = f"{cat.folder}/{res.locale}/{p.name}" if (cat and res.locale) else (f"{cat.folder}/{p.name}" if cat else p.name)
                        moved_items.append({"src": p.name, "dst": dst, "reason": res.reason})
                        for piece, p_res in res.split_pieces:
                            p_cat = self.settings.get_category(p_res.category or "")
                            moved_items.append({
                                "src": f"{p.name}/{piece.main_video}",
                                "dst": f"{p_cat.folder if p_cat else '-'}/{piece.inbox_name}",
                                "reason": f"Split from mixed pack: {p_res.reason}",
                            })
                        ctx.inc_metric("planned")
                    else:
                        skipped_items.append({"path": p.name, "case": res.case_label, "reason": f"Manual confirmation: {res.reason}"})
                        ctx.inc_metric("pending")
                    ctx.set_progress(idx, total, stage="Processing", detail=p.name)
                    continue

                if res.action == "auto" and res.category and self._move_callback:
                    if res.split_pieces and self._split_callback:
                        ok, detail = await self._split_callback(p.name, res)
                    else:
                        ok, detail = await self._move_callback(
                            p.name,
                            res.category,
                            res.reason,
                            True,
                            res.locale,
                            res.matched_title,
                            res.tmdb_id,
                        )
                    if ok:
                        cat = self.settings.get_category(res.category)
                        dst = f"{cat.folder}/{res.locale}/{p.name}" if (cat and res.locale) else (f"{cat.folder}/{p.name}" if cat else p.name)
                        moved_items.append({"src": p.name, "dst": dst, "reason": res.reason})
                        ctx.inc_metric("moved")
                    else:
                        error_items.append({"path": p.name, "case": "Move Error", "reason": detail})
                        ctx.inc_metric("errors")
                elif self._prompt_callback:
                    await self._prompt_callback(p.name, res)
                    skipped_items.append({"path": p.name, "case": res.case_label, "reason": f"Sent to Queue: {res.reason}"})
                    ctx.inc_metric("pending")
                ctx.set_progress(idx, total, stage="Processing", detail=p.name)

        if cache_hits:
            ctx.log("INFO", f"Reused {cache_hits} cached dry-run classification result(s)")
        ctx.set_progress(total, total, stage="Done", detail="")
        ctx.log("INFO", f"Finished (dry_run={dry_run}): {len(moved_items)} {'planned' if dry_run else 'moved'}, {len(skipped_items)} skipped/pending")
        return {
            "dry_run": dry_run,
            "total": total,
            "moved": len(moved_items),
            "skipped": len(skipped_items),
            "moved_items": moved_items,
            "skipped_items": skipped_items,
            "error_items": error_items,
            "groups": build_result_groups(
                make_result_group("planned_changes" if dry_run else "moved_items", moved_items, kind="changes"),
                make_result_group("error_items", error_items, kind="issues", tone="danger"),
                make_result_group("skipped_items", skipped_items, kind="issues", tone="warn"),
            ),
        }
