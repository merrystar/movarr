"""External service integrations: Downloaders (Transmission/qBittorrent), Plex, Radarr/Sonarr, and one-way notifications."""

from .clients import (
    ArrClient,
    list_plex_libraries,
    map_to_service_path,
    ping_plex,
    refresh_plex_path,
    sync_plex_locations,
    write_plexmatch_if_needed,
)
from .downloaders import (
    BaseDownloadClient,
    DownloadClientRouter,
    DownloadItem,
    QBittorrentClient,
    TransmissionClient,
)
from .notifications import NotificationManager

__all__ = [
    "ArrClient",
    "BaseDownloadClient",
    "DownloadClientRouter",
    "DownloadItem",
    "NotificationManager",
    "QBittorrentClient",
    "TransmissionClient",
    "list_plex_libraries",
    "map_to_service_path",
    "ping_plex",
    "refresh_plex_path",
    "sync_plex_locations",
    "write_plexmatch_if_needed",
]
