"""CLI entrypoint and batch modes (--dry-run, --reorganize-media, --include-existing, --no-gemini)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import aiohttp

from .core.config import Config, SecretStore, SettingsStore, load_env_file
from .core.state import StateStore
from .engine import MovarrEngine
from .jobs import JobManager, ReorganizeMediaJob, ScanInboxJob, iter_media_reorganize_targets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("movarr")
from .web.server import install_log_broadcaster  # noqa: E402

install_log_broadcaster()


async def run_dry_only(cfg: Config, settings: SettingsStore) -> None:
    """CLI wrapper around ScanInboxJob in dry-run mode."""
    state = StateStore(cfg.db_file)
    mgr = JobManager(state=state)
    job = ScanInboxJob(cfg, settings, state)
    mgr.register(job)
    ok, detail = mgr.start_job(job.id, dry_run=True)
    if not ok:
        log.error("Could not start job: %s", detail)
        return
    st = mgr._states.get(job.id)
    if st and st.task:
        await st.task


async def run_reorganize_media(cfg: Config, settings: SettingsStore) -> None:
    """CLI wrapper around ReorganizeMediaJob (also persists result to SQLite)."""
    state = StateStore(cfg.db_file)
    mgr = JobManager(state=state)
    job = ReorganizeMediaJob(cfg, settings)
    mgr.register(job)
    ok, detail = mgr.start_job(job.id, dry_run=cfg.dry_run)
    if not ok:
        log.error("Could not start job: %s", detail)
        return
    st = mgr._states.get(job.id)
    if st and st.task:
        await st.task


def main() -> int:
    parser = argparse.ArgumentParser(description="Movarr: automated media torrent classifier and mover")
    parser.add_argument(
        "--env-file",
        default="./.env",
        help="Path to .env file (default: ./.env)",
    )
    parser.add_argument(
        "--include-existing",
        action="store_true",
        help="Also classify/process items that already existed in INBOX_DIR",
    )
    parser.add_argument(
        "--reorganize-media",
        action="store_true",
        help="Retroactively reorganize existing media into country folders and write .plexmatch",
    )
    parser.add_argument(
        "--no-gemini",
        action="store_true",
        help="Disable Gemini Decisions API calls for this run (use TMDB only)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without moving files or messaging Discord",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single scan cycle and exit",
    )
    args = parser.parse_args()

    load_env_file(Path(args.env_file))
    cfg = Config.from_env(args)
    settings = SettingsStore(cfg.settings_file)
    settings.apply_runtime_overrides(cfg)
    secrets = SecretStore(cfg.settings_file.with_name("secrets.json"), cfg)

    if cfg.reorganize_media:
        asyncio.run(run_reorganize_media(cfg, settings))
        return 0

    if cfg.dry_run:
        asyncio.run(run_dry_only(cfg, settings))
        return 0

    state = StateStore(cfg.db_file)
    engine = MovarrEngine(cfg, settings, state, secrets=secrets)
    asyncio.run(engine.run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
