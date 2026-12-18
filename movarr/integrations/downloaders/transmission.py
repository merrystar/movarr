"""Transmission RPC download client implementation."""

from __future__ import annotations

import base64
import logging
from typing import Any

import aiohttp

from ...core.config import Config
from .base import BaseDownloadClient, DownloadItem

log = logging.getLogger("movarr")


def _map_transmission_status(code: int, percent_done: float, metadata_pct: float = 1.0) -> str:
    # Transmission status codes: 0=stopped, 1=check_wait, 2=check, 3=dl_wait, 4=dl, 5=seed_wait, 6=seed
    if code == 0:
        return "completed" if percent_done >= 1.0 else "paused"
    if code in (1, 2, 3):
        return "queued"
    if code == 4:
        return "retrieving_metadata" if metadata_pct < 1.0 else "downloading"
    if code in (5, 6):
        return "seeding"
    # Treat unrecognized status codes conservatively as active rather than completed
    return "checking"


class TransmissionClient(BaseDownloadClient):
    """Transmission RPC client supporting status listing, magnet/.torrent add, pause/resume, and removal."""

    backend_id = "transmission"
    label = "Transmission"

    def __init__(self, cfg: Config, session: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.session = session
        self._session_id = ""

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.transmission_url)

    @staticmethod
    def _basic_auth_header(user: str, password: str) -> str:
        raw = f"{user}:{password}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    async def _rpc(
        self,
        method: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_sec: float = 10,
    ) -> dict[str, Any]:
        payload = {"method": method, "arguments": arguments or {}}
        for _ in range(2):
            headers: dict[str, str] = {}
            if self.cfg.transmission_user:
                headers["Authorization"] = self._basic_auth_header(
                    self.cfg.transmission_user, self.cfg.transmission_pass
                )
            if self._session_id:
                headers["X-Transmission-Session-Id"] = self._session_id
            async with self.session.post(
                self.cfg.transmission_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout_sec),
            ) as resp:
                if resp.status == 409:
                    self._session_id = resp.headers.get("X-Transmission-Session-Id", "")
                    continue
                resp.raise_for_status()
                return await resp.json()
        raise RuntimeError("Transmission RPC session negotiation failed")

    async def ping(self) -> bool:
        if not self.enabled:
            return False
        try:
            await self._rpc("session-get", {"fields": ["version"]}, timeout_sec=3)
            return True
        except Exception:
            return False

    async def list_items(self) -> list[DownloadItem]:
        if not self.enabled:
            return []
        try:
            res = await self._rpc(
                "torrent-get",
                {
                    "fields": [
                        "id", "name", "status", "percentDone", "metadataPercentComplete", "totalSize",
                        "rateDownload", "rateUpload", "eta", "downloadDir", "error", "errorString",
                    ]
                },
            )
            items: list[DownloadItem] = []
            for t in res.get("arguments", {}).get("torrents", []):
                pct = float(t.get("percentDone") or 0.0)
                raw_meta = t.get("metadataPercentComplete")
                meta_pct = float(raw_meta) if raw_meta is not None else 1.0
                has_err = int(t.get("error") or 0) > 0
                st = (
                    "error"
                    if has_err
                    else _map_transmission_status(int(t.get("status") or 0), pct, meta_pct)
                )
                effective_pct = meta_pct if st == "retrieving_metadata" else pct
                items.append(
                    DownloadItem(
                        id=str(t.get("id", "")),
                        name=str(t.get("name") or ""),
                        backend=self.backend_id,
                        status=st,
                        progress=max(0.0, min(1.0, effective_pct)),
                        size_bytes=int(t.get("totalSize") or 0),
                        download_speed=int(t.get("rateDownload") or 0),
                        upload_speed=int(t.get("rateUpload") or 0),
                        eta_sec=int(t.get("eta") if t.get("eta") is not None else -1),
                        save_path=str(t.get("downloadDir") or ""),
                        error_detail=str(t.get("errorString") or "").strip() if has_err else "",
                    )
                )
            self.last_fetch_ok = True
            return items
        except Exception as exc:
            self.last_fetch_ok = False
            log.warning("Transmission torrent-get failed: %s: %s", type(exc).__name__, exc)
            return []

    async def add_torrent(
        self,
        *,
        magnet: str = "",
        torrent_bytes: bytes | None = None,
        filename: str = "",
        save_path: str = "",
    ) -> tuple[bool, str]:
        if not self.enabled:
            return False, "Transmission is not configured"
        args: dict[str, Any] = {}
        if magnet.strip():
            args["filename"] = magnet.strip()
        elif torrent_bytes:
            args["metainfo"] = base64.b64encode(torrent_bytes).decode("ascii")
        else:
            return False, "Magnet link or .torrent file is required"
        if save_path.strip():
            args["download-dir"] = save_path.strip()
        try:
            res = await self._rpc("torrent-add", args)
            if res.get("result") != "success":
                return False, f"Transmission rejected torrent: {res.get('result')}"
            arguments = res.get("arguments") or {}
            added = arguments.get("torrent-added") or arguments.get("torrent-duplicate") or {}
            tname = added.get("name") or filename or "torrent"
            if "torrent-duplicate" in arguments:
                return True, f"Already in Transmission: {tname}"
            return True, f"Added to Transmission: {tname}"
        except Exception as exc:
            return False, f"Transmission add failed: {exc}"

    async def pause(self, item_id: str) -> bool:
        if not self.enabled:
            return False
        try:
            tid = int(item_id) if item_id.isdigit() else item_id
            await self._rpc("torrent-stop", {"ids": [tid]})
            return True
        except Exception as exc:
            log.warning("Transmission pause failed for %s: %s", item_id, exc)
            return False

    async def resume(self, item_id: str) -> bool:
        if not self.enabled:
            return False
        try:
            tid = int(item_id) if item_id.isdigit() else item_id
            await self._rpc("torrent-start", {"ids": [tid]})
            return True
        except Exception as exc:
            log.warning("Transmission resume failed for %s: %s", item_id, exc)
            return False

    async def remove(self, item_id: str, *, delete_files: bool = False) -> bool:
        if not self.enabled:
            return False
        try:
            tid = int(item_id) if item_id.isdigit() else item_id
            await self._rpc("torrent-remove", {"ids": [tid], "delete-local-data": bool(delete_files)})
            log.info("Removed torrent #%s from Transmission list (delete_files=%s)", item_id, delete_files)
            return True
        except Exception as exc:
            log.warning("Transmission remove failed for %s: %s", item_id, exc)
            return False
