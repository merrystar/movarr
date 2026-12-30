"""DownloadClientRouter coordinating Transmission and qBittorrent backends."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from ...core.config import Config, SettingsStore
from ...core.i18n import t
from .base import BaseDownloadClient, DownloadItem, path_matches_inbox
from .qbittorrent import QBittorrentClient
from .transmission import TransmissionClient


class DownloadClientRouter:
    """Unified router across enabled torrent download clients (Transmission, qBittorrent)."""

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        session: aiohttp.ClientSession,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.transmission = TransmissionClient(cfg, session)
        self.qbittorrent = QBittorrentClient(cfg, session)
        self._clients: dict[str, BaseDownloadClient] = {
            "transmission": self.transmission,
            "qbittorrent": self.qbittorrent,
        }

    def _ordered_clients(self) -> list[tuple[str, BaseDownloadClient]]:
        primary = getattr(self.settings, "primary_downloader", "transmission")
        order = ["qbittorrent", "transmission"] if primary == "qbittorrent" else ["transmission", "qbittorrent"]
        return [(bid, self._clients[bid]) for bid in order if bid in self._clients]

    def active_clients(self) -> list[BaseDownloadClient]:
        out: list[BaseDownloadClient] = []
        for bid, client in self._ordered_clients():
            if self.settings.integration_enabled(bid) and client.enabled:
                out.append(client)
        return out

    def get_client(self, backend: str = "") -> BaseDownloadClient | None:
        key = backend.strip().lower()
        if key and key in self._clients:
            c = self._clients[key]
            return c if (self.settings.integration_enabled(key) and c.enabled) else None
        actives = self.active_clients()
        return actives[0] if actives else None

    @property
    def enabled(self) -> bool:
        return bool(self.active_clients())

    def _effective_inbox_root(self, bid: str) -> str:
        """Return target Inbox root for filtering & download-dir when restrict_to_inbox is enabled, else ''."""
        sec = self.settings.data.get("integrations", {}).get(bid, {})
        if not bool(sec.get("restrict_to_inbox", False)):
            return ""
        configured = str(sec.get("inbox_root", "")).strip()
        if configured:
            return configured
        env_attr = f"{bid}_inbox_root"
        env_val = str(getattr(self.cfg, env_attr, "") or "").strip()
        if env_val:
            return env_val
        return str(self.cfg.torrent_dir)

    async def list_all(self) -> list[DownloadItem]:
        clients = self.active_clients()
        if not clients:
            return []
        batches = await asyncio.gather(*(c.list_items() for c in clients), return_exceptions=True)
        out: list[DownloadItem] = []
        for client, b in zip(clients, batches):
            if not isinstance(b, list):
                continue
            inbox_root = self._effective_inbox_root(client.backend_id)
            if inbox_root:
                out.extend(it for it in b if path_matches_inbox(it.save_path, inbox_root))
            else:
                out.extend(b)
        return out

    async def fetch_states_safe(self) -> tuple[dict[str, str], bool]:
        """Fetch active downloaders once and return (name -> 'active'|'completed', any_client_failed)."""
        clients = self.active_clients()
        if not clients:
            return {}, False
        batches = await asyncio.gather(*(c.list_items() for c in clients), return_exceptions=True)
        states: dict[str, str] = {}
        any_failed = False
        for client, batch in zip(clients, batches):
            if isinstance(batch, Exception) or not getattr(client, "last_fetch_ok", True):
                any_failed = True
                continue
            inbox_root = self._effective_inbox_root(client.backend_id)
            for it in batch:
                if not it.name:
                    continue
                if inbox_root and not path_matches_inbox(it.save_path, inbox_root):
                    continue
                if it.is_in_progress or not it.is_finished:
                    states[it.name] = "active"
                elif it.name not in states:
                    states[it.name] = "completed"
        return states, any_failed

    async def state_map_by_name(self) -> dict[str, str]:
        """Fetch all active downloaders once and map torrent name -> 'active' | 'completed'."""
        states, _ = await self.fetch_states_safe()
        return states

    async def download_state_for_name(self, name: str) -> str:
        """Hybrid completion check: returns 'active', 'completed', or 'unknown' (not managed by downloader)."""
        states = await self.state_map_by_name()
        return states.get(name, "unknown")

    def backends_info(self) -> list[dict[str, Any]]:
        return [
            {
                "id": bid,
                "label": client.label,
                "enabled": self.settings.integration_enabled(bid) and client.enabled,
            }
            for bid, client in self._ordered_clients()
        ]

    async def add_torrent(
        self,
        *,
        magnet: str = "",
        torrent_bytes: bytes | None = None,
        filename: str = "",
        backend: str = "",
    ) -> tuple[bool, str]:
        client = self.get_client(backend)
        if not client:
            return False, "No active torrent download client is configured (enable Transmission or qBittorrent in Settings → Integrations)"
        save_path = self._effective_inbox_root(client.backend_id)
        ok, detail = await client.add_torrent(
            magnet=magnet,
            torrent_bytes=torrent_bytes,
            filename=filename,
            save_path=save_path,
        )
        if ok:
            lang = getattr(self.settings, "ui_language", "en") or "en"
            for prefix, key in (
                (f"Added to {client.label}: ", "bot_torrent_added"),
                (f"Already in {client.label}: ", "bot_torrent_already_added"),
            ):
                if detail.startswith(prefix):
                    tname = detail[len(prefix):]
                    detail = t(key, lang, client=client.label, name=tname)
                    break
        return ok, detail

    async def pause(self, backend: str, item_id: str) -> bool:
        client = self.get_client(backend)
        return await client.pause(item_id) if client else False

    async def resume(self, backend: str, item_id: str) -> bool:
        client = self.get_client(backend)
        return await client.resume(item_id) if client else False

    async def remove(self, backend: str, item_id: str, *, delete_files: bool = False) -> bool:
        client = self.get_client(backend)
        return await client.remove(item_id, delete_files=delete_files) if client else False

    async def pause_by_name(self, name: str) -> list[str]:
        """Pause a seeding/active item by name in any enabled download client to release file handles before moving."""
        paused_in: list[str] = []
        for client in self.active_clients():
            try:
                if await client.pause_by_name(name):
                    paused_in.append(client.label)
            except Exception:
                continue
        return paused_in

    async def remove_from_list(self, name: str) -> list[str]:
        """Remove a completed item by name from any enabled download client. Returns list of backend labels removed from."""
        removed_from: list[str] = []
        for client in self.active_clients():
            try:
                if await client.remove_from_list(name):
                    removed_from.append(client.label)
            except Exception:
                continue
        return removed_from
