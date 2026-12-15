"""Download client integrations package (Transmission, qBittorrent, and router)."""

from .base import BaseDownloadClient, DownloadItem
from .qbittorrent import QBittorrentClient
from .router import DownloadClientRouter
from .transmission import TransmissionClient

__all__ = [
    "BaseDownloadClient",
    "DownloadClientRouter",
    "DownloadItem",
    "QBittorrentClient",
    "TransmissionClient",
]
