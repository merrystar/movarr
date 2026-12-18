"""qBittorrent WebUI API v2 download client implementation."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from ...core.config import Config
from .base import BaseDownloadClient, DownloadItem

log = logging.getLogger("movarr")


def _map_qbit_state(raw_state: str, progress: float) -> str:
    st = raw_state.strip().lower()
    if st in ("error", "missingfiles"):
        return "error"
    if st in ("pauseddl", "stoppeddl"):
        return "paused"
    if st in ("pausedup", "stoppedup"):
        return "completed"
    if st in ("uploading", "stalledup", "forcedup", "queuedup"):
        return "seeding"
    if st == "moving":
        return "moving"
    if st in ("checkingdl", "checkingup", "checkingresumedata"):
        return "checking"
    if st in ("queueddl", "allocating"):
        return "queued"
    if st in ("metadl", "forcedmetadl"):
        return "retrieving_metadata"
    if st in ("downloading", "stalleddl", "forceddl"):
        return "downloading"
    # Treat unknown or future unrecognized states conservatively as active rather than completed
    return "checking"


class QBittorrentClient(BaseDownloadClient):
    """qBittorrent WebUI API v2 client supporting API key (v5.2+) and cookie login auth."""

    backend_id = "qbittorrent"
    label = "qBittorrent"

    def __init__(self, cfg: Config, session: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.session = session
        self._sid_cookie: str = ""

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.qbittorrent_url)

    @property
    def _base(self) -> str:
        return self.cfg.qbittorrent_url.rstrip("/")

    def _cookies(self) -> dict[str, str]:
        return {"SID": self._sid_cookie} if self._sid_cookie else {}

    def _api_key(self) -> str:
        return (self.cfg.qbittorrent_api_key or "").strip()

    async def _login(self, *, timeout_sec: float = 10) -> bool:
        if not self.enabled:
            return False
        if self._api_key():
            return True
        if not self.cfg.qbittorrent_user and not self.cfg.qbittorrent_pass:
            return True
        try:
            async with self.session.post(
                f"{self._base}/api/v2/auth/login",
                data={
                    "username": self.cfg.qbittorrent_user,
                    "password": self.cfg.qbittorrent_pass,
                },
                timeout=aiohttp.ClientTimeout(total=timeout_sec),
            ) as resp:
                if resp.status != 200:
                    return False
                body = (await resp.text()).strip()
                if body.lower() != "ok.":
                    return False
                sid = resp.cookies.get("SID")
                if sid is not None:
                    self._sid_cookie = sid.value
                return True
        except Exception as exc:
            log.warning("qBittorrent login failed: %s", exc)
            return False

    async def _request(
        self,
        method: str,
        path: str,
        *,
        data: Any = None,
        params: dict[str, str] | None = None,
        timeout_sec: float = 12,
    ) -> tuple[int, str, Any]:
        req_fn = self.session.get if method == "GET" else self.session.post
        api_key = self._api_key()
        # Case 1: Stateless API key authentication (qBittorrent v5.2+ / Web API v2.14.1+)
        if api_key:
            async with req_fn(
                f"{self._base}{path}",
                data=data,
                params=params,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=aiohttp.ClientTimeout(total=timeout_sec),
            ) as resp:
                text = await resp.text()
                parsed_json = None
                if "application/json" in (resp.headers.get("Content-Type") or "").lower():
                    try:
                        parsed_json = await resp.json()
                    except Exception:
                        parsed_json = None
                return resp.status, text, parsed_json

        # Case 2: Traditional cookie-based login authentication (qBittorrent v4.x / v5.0-5.1)
        for attempt in range(2):
            if attempt == 1 or (not self._sid_cookie and (self.cfg.qbittorrent_user or self.cfg.qbittorrent_pass)):
                if not await self._login(timeout_sec=timeout_sec):
                    return 403, "Login failed", None
            async with req_fn(
                f"{self._base}{path}",
                data=data,
                params=params,
                cookies=self._cookies(),
                timeout=aiohttp.ClientTimeout(total=timeout_sec),
            ) as resp:
                if resp.status == 403 and attempt == 0:
                    self._sid_cookie = ""
                    continue
                text = await resp.text()
                parsed_json = None
                if "application/json" in (resp.headers.get("Content-Type") or "").lower():
                    try:
                        parsed_json = await resp.json()
                    except Exception:
                        parsed_json = None
                return resp.status, text, parsed_json
        return 403, "Auth failed", None

    async def ping(self) -> bool:
        if not self.enabled:
            return False
        try:
            status, text, _ = await self._request("GET", "/api/v2/app/version", timeout_sec=3)
            return status == 200 and bool(text.strip())
        except Exception:
            return False

    async def list_items(self) -> list[DownloadItem]:
        if not self.enabled:
            return []
        try:
            status, _, data = await self._request("GET", "/api/v2/torrents/info")
            if status != 200 or not isinstance(data, list):
                self.last_fetch_ok = False
                return []
            items: list[DownloadItem] = []
            for t in data:
                pct = float(t.get("progress") or 0.0)
                raw_st = str(t.get("state") or "")
                st = _map_qbit_state(raw_st, pct)
                err_detail = ""
                if raw_st.strip().lower() == "missingfiles":
                    err_detail = "Missing files"
                elif st == "error":
                    err_detail = raw_st.strip() or "Error"
                eta = int(t.get("eta") if t.get("eta") is not None else -1)
                if eta >= 8640000:  # qBittorrent infinity sentinel
                    eta = -1
                items.append(
                    DownloadItem(
                        id=str(t.get("hash") or ""),
                        name=str(t.get("name") or ""),
                        backend=self.backend_id,
                        status=st,
                        progress=max(0.0, min(1.0, pct)),
                        size_bytes=int(t.get("size") or t.get("total_size") or 0),
                        download_speed=int(t.get("dlspeed") or 0),
                        upload_speed=int(t.get("upspeed") or 0),
                        eta_sec=eta,
                        save_path=str(t.get("save_path") or ""),
                        error_detail=err_detail,
                    )
                )
            self.last_fetch_ok = True
            return items
        except Exception as exc:
            self.last_fetch_ok = False
            log.warning("qBittorrent torrents/info failed: %s: %s", type(exc).__name__, exc)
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
            return False, "qBittorrent is not configured"
        form = aiohttp.FormData()
        if magnet.strip():
            form.add_field("urls", magnet.strip())
        elif torrent_bytes:
            form.add_field(
                "torrents",
                torrent_bytes,
                filename=filename or "upload.torrent",
                content_type="application/x-bittorrent",
            )
        else:
            return False, "Magnet link or .torrent file is required"
        if save_path.strip():
            form.add_field("savepath", save_path.strip())
        try:
            status, text, parsed = await self._request("POST", "/api/v2/torrents/add", data=form)
            if status == 200:
                # Case 1: Legacy plain-text response (qBittorrent v4.x / v5.0-5.1)
                if text.strip().lower() in ("ok.", "ok", ""):
                    return True, f"Added to qBittorrent: {filename or 'torrent'}"
                # Case 2: Structured JSON response (qBittorrent v5.2+ Web API)
                if isinstance(parsed, dict):
                    succ = int(parsed.get("success_count") or 0)
                    pend = int(parsed.get("pending_count") or 0)
                    fail = int(parsed.get("failure_count") or 0)
                    added_ids = parsed.get("added_torrent_ids")
                    if succ > 0 or pend > 0 or (isinstance(added_ids, list) and len(added_ids) > 0 and fail == 0):
                        return True, f"Added to qBittorrent: {filename or 'torrent'}"
            return False, f"qBittorrent rejected torrent (HTTP {status}): {text.strip()}"
        except Exception as exc:
            return False, f"qBittorrent add failed: {exc}"

    async def pause(self, item_id: str) -> bool:
        if not self.enabled:
            return False
        # qBittorrent v5.0+ uses /stop, v4.x uses /pause
        for endpoint in ("/api/v2/torrents/stop", "/api/v2/torrents/pause"):
            try:
                status, _, _ = await self._request("POST", endpoint, data={"hashes": item_id})
                if status == 200:
                    return True
            except Exception:
                continue
        return False

    async def resume(self, item_id: str) -> bool:
        if not self.enabled:
            return False
        # qBittorrent v5.0+ uses /start, v4.x uses /resume
        for endpoint in ("/api/v2/torrents/start", "/api/v2/torrents/resume"):
            try:
                status, _, _ = await self._request("POST", endpoint, data={"hashes": item_id})
                if status == 200:
                    return True
            except Exception:
                continue
        return False

    async def remove(self, item_id: str, *, delete_files: bool = False) -> bool:
        if not self.enabled:
            return False
        try:
            status, _, _ = await self._request(
                "POST",
                "/api/v2/torrents/delete",
                data={"hashes": item_id, "deleteFiles": "true" if delete_files else "false"},
            )
            if status == 200:
                log.info("Removed torrent %s from qBittorrent (delete_files=%s)", item_id, delete_files)
                return True
        except Exception as exc:
            log.warning("qBittorrent delete failed for %s: %s", item_id, exc)
        return False
