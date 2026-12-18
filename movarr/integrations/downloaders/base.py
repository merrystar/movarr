"""Abstract base interface and normalized DTO for torrent / download clients."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any


def _normalize_dir_path(raw: str) -> str:
    s = str(raw or "").strip().replace("\\", "/")
    while len(s) > 1 and s.endswith("/"):
        s = s[:-1]
    return s


def path_matches_inbox(save_path: str, inbox_root: str) -> bool:
    """Return True if save_path equals inbox_root or is a subdirectory inside it."""
    sp = _normalize_dir_path(save_path)
    ir = _normalize_dir_path(inbox_root)
    if not sp or not ir:
        return False
    # Case-insensitive comparison when Windows drive paths are used
    if (len(ir) >= 2 and ir[1] == ":") or (len(sp) >= 2 and sp[1] == ":"):
        sp, ir = sp.lower(), ir.lower()
    if sp == ir:
        return True
    prefix = ir if ir.endswith("/") else ir + "/"
    return sp.startswith(prefix)


@dataclass
class DownloadItem:
    id: str
    name: str
    backend: str  # "transmission" | "qbittorrent"
    status: str   # "downloading" | "retrieving_metadata" | "paused" | "queued" | "checking" | "moving" | "seeding" | "completed" | "error"
    progress: float = 0.0        # 0.0 .. 1.0
    size_bytes: int = 0
    download_speed: int = 0      # bytes/sec
    upload_speed: int = 0        # bytes/sec
    eta_sec: int = -1
    save_path: str = ""
    error_detail: str = ""

    @property
    def is_finished(self) -> bool:
        return self.progress >= 1.0 and self.status in ("completed", "seeding")

    @property
    def is_in_progress(self) -> bool:
        return self.progress < 1.0 or self.status in ("downloading", "retrieving_metadata", "queued", "checking", "moving")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["downloaded_bytes"] = int(self.size_bytes * max(0.0, min(1.0, self.progress)))
        d["is_in_progress"] = self.is_in_progress
        return d


class BaseDownloadClient(ABC):
    """Abstract interface for torrent download clients (Transmission, qBittorrent, etc.)."""

    backend_id: str = ""
    label: str = ""
    last_fetch_ok: bool = True

    @property
    @abstractmethod
    def enabled(self) -> bool:
        ...

    @abstractmethod
    async def ping(self) -> bool:
        ...

    @abstractmethod
    async def list_items(self) -> list[DownloadItem]:
        ...

    @abstractmethod
    async def add_torrent(
        self,
        *,
        magnet: str = "",
        torrent_bytes: bytes | None = None,
        filename: str = "",
        save_path: str = "",
    ) -> tuple[bool, str]:
        ...

    @abstractmethod
    async def pause(self, item_id: str) -> bool:
        ...

    @abstractmethod
    async def resume(self, item_id: str) -> bool:
        ...

    @abstractmethod
    async def remove(self, item_id: str, *, delete_files: bool = False) -> bool:
        ...

    async def find_by_name(self, name: str) -> DownloadItem | None:
        if not self.enabled:
            return None
        for item in await self.list_items():
            if item.name == name:
                return item
        return None

    async def is_active_download(self, name: str) -> bool:
        item = await self.find_by_name(name)
        return bool(item and item.is_in_progress)

    async def is_completed_download(self, name: str) -> bool:
        item = await self.find_by_name(name)
        return bool(item and item.is_finished)

    async def pause_by_name(self, name: str) -> bool:
        item = await self.find_by_name(name)
        if not item or item.status in ("paused", "completed"):
            return False
        return await self.pause(item.id)

    async def remove_from_list(self, name: str) -> bool:
        item = await self.find_by_name(name)
        if not item:
            return False
        return await self.remove(item.id, delete_files=False)
