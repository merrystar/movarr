"""ScanInboxJob: run an on-demand inbox scan (live or dry-run preview)."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

import aiohttp

from ..classifiers import AIDecisionRouter, build_metadata_router, classify_item
from ..core.config import Config, SettingsStore
from ..core.state import StateStore
from ..integrations import TransmissionClient
from .base import BaseJob, JobRunContext, build_result_groups, make_result_group


class ScanInboxJob(BaseJob):
    """Run an immediate inbox scan without waiting for the next scan interval."""

    supports_dry_run = True

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        state: StateStore,
        scan_callback: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state
        self._scan_callback = scan_callback

    @property
    def id(self) -> str:
        return "scan_inbox"

    @property
    def name(self) -> str:
        return "Scan Inbox Now"

    @property
    def description(self) -> str:
        return (
            "Immediately scan the Inbox Folder for new media items without waiting for the next "
            "Scan Interval."
        )

    async def run(self, ctx: JobRunContext, *, dry_run: bool = False) -> dict[str, Any]:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)
        self.state.reload_if_changed()

        if not self.cfg.torrent_dir.is_dir():
            raise RuntimeError(f"Inbox folder not accessible: {self.cfg.torrent_dir}")

        if not dry_run and self._scan_callback is not None:
            ctx.set_progress(0, 1, stage="Scanning Inbox", detail=str(self.cfg.torrent_dir))
            before_counts = self.state.counts()
            await self._scan_callback()
            after_counts = self.state.counts()
            delta_moved = max(0, after_counts.get("moved", 0) - before_counts.get("moved", 0))
            delta_pending = max(0, after_counts.get("pending", 0) - before_counts.get("pending", 0))
            if delta_moved:
                ctx.inc_metric("moved", delta_moved)
            if delta_pending:
                ctx.inc_metric("pending", delta_pending)
            ctx.set_progress(1, 1, stage="Done", detail="")
            ctx.log(
                "INFO",
                f"Inbox scan completed: +{delta_moved} moved, +{delta_pending} pending "
                f"(total pending={after_counts.get('pending', 0)})",
            )
            return {
                "dry_run": False,
                "moved": delta_moved,
                "pending": delta_pending,
                "total_pending": after_counts.get("pending", 0),
            }

        # Dry-run preview (or standalone CLI scan preview)
        entries = sorted(self.cfg.torrent_dir.iterdir(), key=lambda p: p.name.lower())
        total = len(entries)
        ctx.log("INFO", f"Inspecting {total} entries in {self.cfg.torrent_dir} (dry_run=True)")
        ctx.set_progress(0, total, stage="Scanning", detail="")

        planned_items: list[dict[str, str]] = []
        skipped_items: list[dict[str, str]] = []

        async with aiohttp.ClientSession() as session:
            tmdb = build_metadata_router(self.cfg, self.settings, session)
            ai = AIDecisionRouter(self.cfg, self.settings, session)
            tr = TransmissionClient(self.cfg, session)

            for idx, p in enumerate(entries, start=1):
                ctx.set_progress(idx - 1, total, stage="Classifying", detail=p.name)
                rec = self.state.get(p.name)
                if rec and not (self.cfg.include_existing and rec.get("status") == "existing_skipped"):
                    ctx.inc_metric("already_tracked")
                    ctx.set_progress(idx, total, stage="Scanning", detail=p.name)
                    continue

                if self.settings.integration_enabled("transmission") and await tr.is_active_download(p.name):
                    ctx.log("INFO", f"[ACTIVE] {p.name}")
                    skipped_items.append({"path": p.name, "case": "Active Download", "reason": "Downloading/verifying in Transmission"})
                    ctx.inc_metric("skipped")
                    ctx.set_progress(idx, total, stage="Scanning", detail=p.name)
                    continue

                res = await classify_item(p, self.cfg, self.settings, tmdb, ai, allow_split=True)
                ctx.log(
                    "INFO",
                    f"[DRY-RUN] {res.case_label} | action={res.action} | cat={res.category or '-'} | "
                    f"locale={res.locale or '-'} | {p.name} ({res.reason})",
                )
                if res.action == "auto" and res.category:
                    cat = self.settings.get_category(res.category)
                    dst = f"{cat.folder}/{res.locale}/{p.name}" if (cat and res.locale) else (f"{cat.folder}/{p.name}" if cat else p.name)
                    planned_items.append({"src": p.name, "dst": dst, "reason": res.reason})
                    for piece, p_res in res.split_pieces:
                        p_cat = self.settings.get_category(p_res.category or "")
                        planned_items.append({
                            "src": f"{p.name}/{piece.main_video}",
                            "dst": f"{p_cat.folder if p_cat else '-'}/{piece.inbox_name}",
                            "reason": f"Split from mixed pack: {p_res.reason}",
                        })
                    ctx.inc_metric("planned")
                else:
                    skipped_items.append({"path": p.name, "case": res.case_label, "reason": res.reason})
                    ctx.inc_metric("skipped")
                ctx.set_progress(idx, total, stage="Scanning", detail=p.name)

        ctx.set_progress(total, total, stage="Done", detail="")
        ctx.log("INFO", f"Dry-run finished: {len(planned_items)} planned, {len(skipped_items)} skipped/manual")
        return {
            "dry_run": True,
            "total": total,
            "moved": len(planned_items),
            "skipped": len(skipped_items),
            "moved_items": planned_items,
            "skipped_items": skipped_items,
            "groups": build_result_groups(
                make_result_group("planned_changes", planned_items, kind="changes"),
                make_result_group("skipped_items", skipped_items, kind="issues", tone="warn"),
            ),
        }
