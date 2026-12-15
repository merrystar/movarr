"""SyncPlexJob: immediately sync country subfolders to Plex libraries and trigger scans."""

from __future__ import annotations

from typing import Any

import aiohttp

from ..core.config import Config, SettingsStore
from ..integrations import sync_plex_locations
from .base import BaseJob, JobRunContext


class SyncPlexJob(BaseJob):
    """Synchronize category country subfolders with Plex library locations and refresh."""

    supports_dry_run = False

    def __init__(self, cfg: Config, settings: SettingsStore) -> None:
        self.cfg = cfg
        self.settings = settings

    @property
    def id(self) -> str:
        return "sync_plex"

    @property
    def name(self) -> str:
        return "Sync Plex Libraries"

    @property
    def description(self) -> str:
        return (
            "Sync generated subfolder paths (country, year, etc.) into mapped Plex TV library "
            "sections and trigger a Plex library scan."
        )

    async def run(self, ctx: JobRunContext, *, dry_run: bool = False) -> dict[str, Any]:
        self.settings.reload_if_changed()
        self.settings.apply_runtime_overrides(self.cfg)

        if not self.settings.integration_enabled("plex"):
            raise RuntimeError("Plex integration is disabled in Settings → Integrations")
        if not self.cfg.plex_url or not self.cfg.plex_token:
            raise RuntimeError("Plex URL or Plex Token is not configured")

        ctx.set_progress(0, 1, stage="Syncing Plex", detail=self.cfg.plex_url)
        async with aiohttp.ClientSession() as session:
            await sync_plex_locations(self.cfg, self.settings, session, refresh_movies=True)
        ctx.inc_metric("synced")
        ctx.set_progress(1, 1, stage="Done", detail="")
        ctx.log("INFO", f"Plex library sync & refresh triggered on {self.cfg.plex_url}")
        return {"synced": True, "plex_url": self.cfg.plex_url}
