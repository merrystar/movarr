"""Movarr runnable jobs package (ABC interface + JobManager + built-in jobs)."""

from .base import BaseJob, JobLogEntry, JobManager, JobProgress, JobRunContext
from .import_existing import ImportExistingMediaJob
from .process_existing import ProcessExistingInboxJob
from .refresh_metadata import RefreshMetadataJob
from .reorganize import ReorganizeMediaJob, iter_media_reorganize_targets
from .scan_inbox import ScanInboxJob
from .sync_arr import SyncArrJob
from .sync_plex import SyncPlexJob
from .sync_plexmatch import SyncPlexmatchJob
from .sync_repair import SyncRepairJob

__all__ = [
    "BaseJob",
    "ImportExistingMediaJob",
    "JobLogEntry",
    "JobManager",
    "JobProgress",
    "JobRunContext",
    "ProcessExistingInboxJob",
    "RefreshMetadataJob",
    "ReorganizeMediaJob",
    "ScanInboxJob",
    "SyncArrJob",
    "SyncPlexJob",
    "SyncPlexmatchJob",
    "SyncRepairJob",
    "iter_media_reorganize_targets",
]
