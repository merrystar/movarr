"""External integrations: Plex (.plexmatch & TV locations sync), Radarr/Sonarr v3 API."""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Literal

import aiohttp

from ..core.config import CategoryRule, Config, SettingsStore
from ..core.mover import OS_JUNK_FILES
from ..core.parser import is_country_or_locale_folder
from .downloaders import (
    BaseDownloadClient,
    DownloadClientRouter,
    DownloadItem,
    QBittorrentClient,
    TransmissionClient,
)

log = logging.getLogger("movarr")


# ---------------------------------------------------------------------------
# Plex Integration (supports both local and Docker/remote Plex via PLEX_URL + PLEX_MEDIA_ROOT)
# ---------------------------------------------------------------------------

def write_plexmatch_if_needed(
    target_dir: Path,
    title: str,
    tmdb_id: int | None,
    dry_run: bool = False,
    imdb_id: str | None = None,
    overwrite: bool = False,
    include_episodes: bool = False,
    video_exts: set[str] | frozenset[str] | None = None,
) -> bool:
    """Create (or safely merge when overwrite=True) a .plexmatch file inside a media folder."""
    from ..core.media_meta import read_meta
    from ..core.plexmatch import (
        build_episode_mapping_entries,
        build_plexmatch_content,
        sync_plexignore_file,
        sync_plexmatch_bridges,
    )

    clean_imdb = str(imdb_id or "").strip()
    if (not tmdb_id and not clean_imdb) or not title or not target_dir.is_dir():
        return False
    meta_dict = read_meta(target_dir) or {}
    raw_ignored = meta_dict.get("plexignore_files")
    if isinstance(raw_ignored, list) and (raw_ignored or (target_dir / ".plexignore").is_file()):
        sync_plexignore_file(target_dir, [str(p) for p in raw_ignored], dry_run=dry_run)
    pm_path = target_dir / ".plexmatch"
    existing_content = ""
    if pm_path.exists():
        if not overwrite:
            return False
        try:
            existing_content = pm_path.read_text(encoding="utf-8")
        except OSError:
            existing_content = ""

    episode_entries = (
        build_episode_mapping_entries(target_dir, video_exts=video_exts)
        if include_episodes
        else []
    )
    sync_plexmatch_bridges(target_dir, episode_entries, dry_run=dry_run)
    content = build_plexmatch_content(
        title=title,
        tmdb_id=tmdb_id,
        imdb_id=clean_imdb,
        episode_entries=episode_entries,
        existing_content=existing_content,
    )
    if pm_path.exists() and existing_content == content:
        return False
    id_desc = f"tmdbid={tmdb_id}" if tmdb_id else f"imdbid={clean_imdb}"
    if dry_run:
        log.info("[PLEXMATCH-PLAN] %s (%s)", pm_path, id_desc)
        return True
    try:
        pm_path.write_text(content, encoding="utf-8")
        try:
            os.chmod(pm_path, 0o666)
        except OSError:
            pass
        log.info("[PLEXMATCH-CREATED] %s (%s)", pm_path, id_desc)
        return True
    except OSError as exc:
        log.warning("Failed to write %s: %s", pm_path, exc)
        return False


def resolve_plex_token(cfg: Config) -> str:
    return cfg.plex_token


def map_to_service_path(local_media_dir: Path, service_media_root: str, rel_path: str) -> str:
    """Map a relative media path (e.g. 'Movies/United States/Top Gun') to a remote/Docker service's mount root."""
    root = (service_media_root or str(local_media_dir)).rstrip("/")
    rel = rel_path.strip("/")
    return f"{root}/{rel}" if rel else root


def _dir_has_real_files(path: Path) -> bool:
    """Return True if path contains at least one non-junk, non-hidden file or symlink recursively."""
    for _, _, files in os.walk(path):
        for fn in files:
            if not fn.startswith(".") and fn not in OS_JUNK_FILES:
                return True
    return False


def _desired_subfolder_locations(
    cfg: Config, cat: CategoryRule
) -> list[str]:
    """Collect non-empty leaf subfolder locations matching the category's dynamic token depth.

    Case 1: depth == 0 (no dynamic tokens) -> register the category root folder itself.
    Case 2: depth >= 1 -> walk exactly `depth` bucket directories down, skipping show/media
            folders (marked by .plexmatch) and trees with no real media files.
    """
    base = cat.base_folder.strip("/")
    depth = cat.subfolder_depth
    cat_dir = cfg.media_dir / base
    if not base or not cat_dir.is_dir():
        return []

    # Case 1: 0-level (no dynamic tokens) -> collapse back to the category root folder
    if depth <= 0:
        return [map_to_service_path(cfg.media_dir, cfg.plex_media_root, base)]

    # Case 2: 1+ dynamic levels -> walk to exact bucket depth
    result: list[str] = []

    def _walk(cur_dir: Path, cur_rel: str, remaining: int) -> None:
        for p in sorted(cur_dir.iterdir(), key=lambda x: x.name.lower()):
            if not p.is_dir() or p.name.startswith("."):
                continue
            # Skip individual show/media folders so leftover unmoved shows are never treated as bucket dirs
            if (p / ".plexmatch").exists():
                continue
            rel = f"{cur_rel}/{p.name}"
            if remaining <= 1:
                if _dir_has_real_files(p):
                    result.append(map_to_service_path(cfg.media_dir, cfg.plex_media_root, rel))
            else:
                _walk(p, rel, remaining - 1)

    _walk(cat_dir, base, depth)
    return result


async def list_plex_libraries(
    cfg: Config, session: aiohttp.ClientSession
) -> list[dict[str, Any]]:
    """Fetch Plex library sections (key, title, type, locations) for explicit UI mapping."""
    token = resolve_plex_token(cfg)
    if not token or not cfg.plex_url:
        return []
    base = cfg.plex_url.rstrip("/")
    headers = {"X-Plex-Token": token}
    try:
        async with session.get(
            f"{base}/library/sections", headers=headers, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status != 200:
                return []
            root = ET.fromstring(await resp.text())
    except Exception as exc:
        log.warning("Plex sections list failed: %s", exc)
        return []

    libs: list[dict[str, Any]] = []
    for d in root.findall("Directory"):
        libs.append({
            "key": str(d.attrib.get("key", "")),
            "title": str(d.attrib.get("title", "")),
            "type": str(d.attrib.get("type", "")),
            "locations": [loc.attrib.get("path", "") for loc in d.findall("Location") if loc.attrib.get("path")],
        })
    return sorted(libs, key=lambda x: x["title"].lower())


async def ping_plex(cfg: Config, session: aiohttp.ClientSession) -> bool:
    token = resolve_plex_token(cfg)
    if not token or not cfg.plex_url:
        return False
    try:
        async with session.get(
            f"{cfg.plex_url.rstrip('/')}/identity",
            headers={"X-Plex-Token": token},
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            return resp.status == 200
    except Exception:
        return False


async def refresh_plex_path(
    cfg: Config,
    session: aiohttp.ClientSession,
    rel_dir: str,
) -> bool:
    """Trigger a targeted Plex partial library scan for any section covering rel_dir."""
    token = resolve_plex_token(cfg)
    if not token or not cfg.plex_url:
        return False
    base = cfg.plex_url.rstrip("/")
    headers = {"X-Plex-Token": token}
    target_path = map_to_service_path(cfg.media_dir, cfg.plex_media_root, rel_dir).rstrip("/")
    try:
        async with session.get(
            f"{base}/library/sections", headers=headers, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status != 200:
                return False
            root = ET.fromstring(await resp.text())
    except Exception as exc:
        log.warning("Plex sections fetch failed: %s", exc)
        return False

    refreshed = False
    for d in root.findall("Directory"):
        sec_key = d.attrib.get("key")
        cur_locs = [loc.attrib.get("path", "").rstrip("/") for loc in d.findall("Location")]
        if not any(target_path == loc or target_path.startswith(loc + "/") for loc in cur_locs if loc):
            continue
        qs = urllib.parse.urlencode({"path": target_path})
        try:
            async with session.get(
                f"{base}/library/sections/{sec_key}/refresh?{qs}",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status == 200:
                    refreshed = True
                    log.info("Triggered Plex partial scan on section %s (%s): %s", sec_key, d.attrib.get("title"), target_path)
        except Exception as exc:
            log.warning("Plex partial scan failed for section %s: %s", sec_key, exc)
    return refreshed


async def sync_plex_locations(
    cfg: Config,
    settings: SettingsStore,
    session: aiohttp.ClientSession,
    refresh_movies: bool = False,
) -> None:
    """Sync Plex library sections with category folders (TV country subfolders + generalized section refresh)."""
    token = resolve_plex_token(cfg)
    if not token or not cfg.plex_url:
        return
    base = cfg.plex_url.rstrip("/")
    headers = {"X-Plex-Token": token}

    try:
        async with session.get(
            f"{base}/library/sections", headers=headers, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status != 200:
                return
            root = ET.fromstring(await resp.text())
    except Exception as exc:
        log.warning("Plex sections fetch failed: %s", exc)
        return

    all_cats = settings.categories
    explicit_mappings = settings.plex_tv_sync_mappings()
    mapping_by_section: dict[str, CategoryRule] = {}
    for m_entry in explicit_mappings:
        cat_obj = settings.get_category(m_entry["category_id"])
        if cat_obj and cat_obj.base_folder:
            mapping_by_section[m_entry["section_key"]] = cat_obj

    for d in root.findall("Directory"):
        sec_key = str(d.attrib.get("key", ""))
        sec_type = d.attrib.get("type")
        cur_locs = [loc.attrib.get("path", "").rstrip("/") for loc in d.findall("Location")]

        # Case 1: Only overwrite locations for explicitly mapped Plex TV sections
        matched_sync_cat = mapping_by_section.get(sec_key) if sec_type == "show" else None

        updated_locations = False
        if matched_sync_cat is not None:
            desired = _desired_subfolder_locations(cfg, matched_sync_cat)
            if desired and sorted(cur_locs) != sorted(desired):
                params: list[tuple[str, str]] = [
                    ("name", d.attrib["title"]),
                    ("type", sec_type or "show"),
                    ("agent", d.attrib["agent"]),
                    ("scanner", d.attrib["scanner"]),
                    ("language", d.attrib["language"]),
                ]
                for loc in desired:
                    params.append(("location", loc))
                qs = urllib.parse.urlencode(params)
                try:
                    async with session.put(
                        f"{base}/library/sections/{sec_key}?{qs}",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as put_resp:
                        if put_resp.status == 200:
                            updated_locations = True
                            log.info("Synced Plex section %s (%s) -> %s", sec_key, d.attrib["title"], desired)
                        else:
                            log.warning("Plex section %s sync failed: HTTP %s", sec_key, put_resp.status)
                except Exception as exc:
                    log.warning("Plex section %s sync error: %s", sec_key, exc)

        # Case 2: Trigger refresh if locations changed OR full refresh was requested for any matching category
        should_refresh = updated_locations
        if not should_refresh and refresh_movies:
            for cat in all_cats:
                prefix = map_to_service_path(cfg.media_dir, cfg.plex_media_root, cat.base_folder or cat.folder).rstrip("/")
                if any(p == prefix or p.startswith(prefix + "/") for p in cur_locs if p):
                    should_refresh = True
                    break

        if should_refresh:
            try:
                async with session.get(
                    f"{base}/library/sections/{sec_key}/refresh",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10),
                ):
                    log.info("Triggered Plex library refresh on section %s (%s)", sec_key, d.attrib.get("title"))
            except Exception as exc:
                log.warning("Plex section %s refresh error: %s", sec_key, exc)


# ---------------------------------------------------------------------------
# Radarr / Sonarr v3 API Auto-Registration
# ---------------------------------------------------------------------------

ArrAddStatus = Literal["added", "exists", "error"]


def _parse_arr_error(body: str, exists_codes: set[str]) -> tuple[bool, str]:
    """Parse Radarr/Sonarr v3 HTTP error JSON; return (is_already_exists, concise_error_message)."""
    try:
        parsed = json.loads(body)
    except Exception:
        return False, body.strip()[:200]
    entries = parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
    messages: list[str] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        code = str(item.get("errorCode") or "").strip()
        if code in exists_codes:
            return True, ""
        msg = str(item.get("errorMessage") or item.get("message") or "").strip()
        if msg:
            messages.append(msg)
    if messages:
        return False, "; ".join(messages)[:240]
    return False, body.strip()[:200]


class ArrClient:
    """Auto-registers moved movies/series into Radarr or Sonarr (monitored=False) for subtitle automation."""

    def __init__(self, cfg: Config, session: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.session = session

    def radarr_api_key(self) -> str:
        return self.cfg.radarr_api_key

    def sonarr_api_key(self) -> str:
        return self.cfg.sonarr_api_key

    async def ping(self, kind: str) -> bool:
        url = self.cfg.radarr_url if kind == "radarr" else self.cfg.sonarr_url
        key = self.radarr_api_key() if kind == "radarr" else self.sonarr_api_key()
        if not url or not key:
            return False
        try:
            async with self.session.get(
                f"{url.rstrip('/')}/api/v3/system/status",
                headers={"X-Api-Key": key},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                return resp.status == 200
        except Exception:
            return False

    @staticmethod
    def should_register(cat: CategoryRule, locale: str | list[str] | None) -> bool:
        if cat.arr_type not in ("radarr", "sonarr"):
            return False
        if not cat.arr_countries:
            return True
        if not locale:
            return False
        from ..core.config import normalize_country_codes

        allowed = set(normalize_country_codes(cat.arr_countries))
        item_codes = set(normalize_country_codes(locale))
        return bool(item_codes and (item_codes & allowed))

    async def list_radarr_movies(self) -> dict[int, dict[str, Any]]:
        """Return mapping of tmdbId -> full Radarr movie payload."""
        key = self.radarr_api_key()
        if not self.cfg.radarr_url or not key:
            return {}
        base = self.cfg.radarr_url.rstrip("/")
        try:
            async with self.session.get(
                f"{base}/api/v3/movie",
                headers={"X-Api-Key": key},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    return {}
                items = await resp.json()
                return {
                    int(m["tmdbId"]): m
                    for m in (items or [])
                    if isinstance(m, dict) and m.get("tmdbId")
                }
        except Exception as exc:
            log.warning("Radarr movie list lookup error: %s", exc)
            return {}

    async def list_radarr_tmdb_ids(self) -> set[int]:
        """Return the set of TMDB IDs currently registered in Radarr."""
        return set((await self.list_radarr_movies()).keys())

    async def list_sonarr_series(self) -> dict[int, dict[str, Any]]:
        """Return mapping of tvdbId -> full Sonarr series payload."""
        key = self.sonarr_api_key()
        if not self.cfg.sonarr_url or not key:
            return {}
        base = self.cfg.sonarr_url.rstrip("/")
        try:
            async with self.session.get(
                f"{base}/api/v3/series",
                headers={"X-Api-Key": key},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    return {}
                items = await resp.json()
                return {
                    int(s["tvdbId"]): s
                    for s in (items or [])
                    if isinstance(s, dict) and s.get("tvdbId")
                }
        except Exception as exc:
            log.warning("Sonarr series list lookup error: %s", exc)
            return {}

    async def list_sonarr_tvdb_ids(self) -> set[int]:
        """Return the set of TVDB IDs currently registered in Sonarr."""
        return set((await self.list_sonarr_series()).keys())

    async def _trigger_command(self, kind: str, payload: dict[str, Any]) -> bool:
        """Fire a Radarr/Sonarr v3 command (e.g. RescanMovie / RescanSeries)."""
        url = self.cfg.radarr_url if kind == "radarr" else self.cfg.sonarr_url
        key = self.radarr_api_key() if kind == "radarr" else self.sonarr_api_key()
        if not url or not key:
            return False
        try:
            async with self.session.post(
                f"{url.rstrip('/')}/api/v3/command",
                json=payload,
                headers={"X-Api-Key": key},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                return resp.status in (200, 201)
        except Exception as exc:
            log.warning("%s command %s failed: %s", kind.capitalize(), payload.get("name"), exc)
            return False

    async def update_radarr_movie_path(self, movie: dict[str, Any], new_service_path: str) -> bool:
        """Update an existing Radarr movie's stored path (moveFiles=false) and trigger RescanMovie."""
        key = self.radarr_api_key()
        movie_id = movie.get("id")
        if not self.cfg.radarr_url or not key or not movie_id:
            return False
        base = self.cfg.radarr_url.rstrip("/")
        payload = dict(movie)
        payload["path"] = new_service_path
        try:
            async with self.session.put(
                f"{base}/api/v3/movie/{movie_id}",
                params={"moveFiles": "false"},
                json=payload,
                headers={"X-Api-Key": key},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status not in (200, 202):
                    body = await resp.text()
                    log.warning("Radarr path update failed for id=%s (HTTP %s): %s", movie_id, resp.status, body[:200])
                    return False
            await self._trigger_command("radarr", {"name": "RescanMovie", "movieId": int(movie_id)})
            log.info("Updated Radarr movie id=%s path -> %s", movie_id, new_service_path)
            return True
        except Exception as exc:
            log.warning("Radarr path update error for id=%s: %s", movie_id, exc)
            return False

    async def update_sonarr_series_path(self, series: dict[str, Any], new_service_path: str) -> bool:
        """Update an existing Sonarr series's stored path (moveFiles=false) and trigger RescanSeries."""
        key = self.sonarr_api_key()
        series_id = series.get("id")
        if not self.cfg.sonarr_url or not key or not series_id:
            return False
        base = self.cfg.sonarr_url.rstrip("/")
        headers = {"X-Api-Key": key}
        cur_path = str(series.get("path") or "").rstrip("/")
        target_path = new_service_path.rstrip("/")

        async def _put_path(path_val: str) -> tuple[int, str]:
            payload = dict(series)
            payload["path"] = path_val
            async with self.session.put(
                f"{base}/api/v3/series/{series_id}",
                params={"moveFiles": "false"},
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                return resp.status, (await resp.text() if resp.status not in (200, 202) else "")

        try:
            status, body = await _put_path(target_path)
            is_ancestor_err, err_msg = _parse_arr_error(body, {"SeriesAncestorValidator"}) if status == 400 else (False, "")
            # Sonarr's SeriesAncestorValidator rejects changing a series path directly to an ancestor
            # of its own current path (e.g. moving from a season folder up to the series root).
            # Work around this via a non-destructive 2-step moveFiles=false PUT through a sibling temp path.
            if (
                status == 400
                and is_ancestor_err
                and cur_path.startswith(target_path + "/")
            ):
                temp_path = f"{target_path}__movarr_repath"
                t_status, t_body = await _put_path(temp_path)
                if t_status in (200, 202):
                    status, body = await _put_path(target_path)
                    if status not in (200, 202):
                        await _put_path(cur_path)
                else:
                    status, body = t_status, t_body
            if status not in (200, 202):
                _, final_err = _parse_arr_error(body, set())
                log.warning("Sonarr path update failed for id=%s (HTTP %s): %s", series_id, status, final_err or err_msg)
                return False
            await self._trigger_command("sonarr", {"name": "RescanSeries", "seriesId": int(series_id)})
            log.info("Updated Sonarr series id=%s path -> %s", series_id, target_path)
            return True
        except Exception as exc:
            log.warning("Sonarr path update error for id=%s: %s", series_id, exc)
            return False

    async def ensure_radarr_movie(
        self,
        tmdb_id: int,
        service_path: str,
        *,
        existing: dict[str, Any] | None = None,
        rescan_if_unchanged: bool = False,
    ) -> tuple[Literal["added", "updated", "exists", "error"], str, dict[str, Any] | None]:
        """Ensure a movie exists in Radarr at service_path (add, update path if moved, or rescan)."""
        target_path = service_path.rstrip("/")

        async def _sync_existing(entry: dict[str, Any]) -> tuple[Literal["updated", "exists", "error"], str, dict[str, Any] | None]:
            cur_path = str(entry.get("path") or "").rstrip("/")
            if cur_path != target_path:
                ok = await self.update_radarr_movie_path(entry, target_path)
                if ok:
                    updated = dict(entry)
                    updated["path"] = target_path
                    return "updated", cur_path, updated
                return "error", f"Failed to update Radarr path to {target_path}", entry
            if rescan_if_unchanged and entry.get("id"):
                await self._trigger_command("radarr", {"name": "RescanMovie", "movieId": int(entry["id"])})
            return "exists", "", entry

        if existing is not None:
            return await _sync_existing(existing)

        status, err = await self.add_radarr_movie(tmdb_id, target_path)
        if status == "added":
            return "added", "", {"tmdbId": tmdb_id, "path": target_path}
        if status == "exists":
            found = (await self.list_radarr_movies()).get(tmdb_id)
            if found is not None:
                return await _sync_existing(found)
            return "exists", "", None
        return "error", err, None

    async def ensure_sonarr_series(
        self,
        tmdb_id: int | None,
        tvdb_id: int | None,
        service_path: str,
        *,
        existing: dict[str, Any] | None = None,
        rescan_if_unchanged: bool = False,
    ) -> tuple[Literal["added", "updated", "exists", "error"], str, dict[str, Any] | None]:
        """Ensure a series exists in Sonarr at service_path (add, update path if moved, or rescan)."""
        target_path = service_path.rstrip("/")

        async def _sync_existing(entry: dict[str, Any]) -> tuple[Literal["updated", "exists", "error"], str, dict[str, Any] | None]:
            cur_path = str(entry.get("path") or "").rstrip("/")
            if cur_path != target_path:
                ok = await self.update_sonarr_series_path(entry, target_path)
                if ok:
                    updated = dict(entry)
                    updated["path"] = target_path
                    return "updated", cur_path, updated
                return "error", f"Failed to update Sonarr path to {target_path}", entry
            if rescan_if_unchanged and entry.get("id"):
                await self._trigger_command("sonarr", {"name": "RescanSeries", "seriesId": int(entry["id"])})
            return "exists", "", entry

        if existing is not None:
            return await _sync_existing(existing)

        status, err = await self.add_sonarr_series(tmdb_id, tvdb_id, target_path)
        if status == "added":
            return "added", "", {"tvdbId": tvdb_id, "path": target_path}
        if status == "exists":
            all_series = await self.list_sonarr_series()
            found = all_series.get(int(tvdb_id)) if tvdb_id else None
            if found is None and tmdb_id:
                for s in all_series.values():
                    if s.get("tmdbId") == tmdb_id:
                        found = s
                        break
            if found is not None:
                return await _sync_existing(found)
            return "exists", "", None
        return "error", err, None

    async def register_if_applicable(
        self,
        cat: CategoryRule,
        rel_dir: str,
        item_name: str,
        locale: str | None,
        tmdb_id: int | None,
        tvdb_id: int | None = None,
    ) -> str:
        """Register or update moved item in Radarr or Sonarr when category rules match. Returns a short status note."""
        if not self.should_register(cat, locale):
            return ""
        if not tmdb_id and not tvdb_id:
            return ""

        rel_full = f"{rel_dir.strip('/')}/{item_name}"
        if cat.arr_type == "radarr" and tmdb_id:
            svc_path = map_to_service_path(self.cfg.media_dir, self.cfg.radarr_media_root, rel_full)
            status, _, _ = await self.ensure_radarr_movie(tmdb_id, svc_path, rescan_if_unchanged=True)
            if status == "added":
                return " (added to Radarr)"
            if status == "updated":
                return " (updated in Radarr)"
            return ""

        if cat.arr_type == "sonarr":
            svc_path = map_to_service_path(self.cfg.media_dir, self.cfg.sonarr_media_root, rel_full)
            status, _, _ = await self.ensure_sonarr_series(tmdb_id, tvdb_id, svc_path, rescan_if_unchanged=True)
            if status == "added":
                return " (added to Sonarr)"
            if status == "updated":
                return " (updated in Sonarr)"
            return ""

        return ""

    async def add_radarr_movie(self, tmdb_id: int, service_path: str) -> tuple[ArrAddStatus, str]:
        key = self.radarr_api_key()
        if not self.cfg.radarr_url or not key:
            return "error", "Radarr URL or API key not configured"
        base = self.cfg.radarr_url.rstrip("/")
        headers = {"X-Api-Key": key}
        try:
            async with self.session.get(
                f"{base}/api/v3/movie/lookup/tmdb",
                params={"tmdbId": str(tmdb_id)},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    return "error", f"Radarr lookup failed (HTTP {resp.status})"
                movie = await resp.json()
            if not isinstance(movie, dict) or not movie.get("tmdbId"):
                return "error", f"Movie tmdb:{tmdb_id} not found in Radarr lookup"

            movie["path"] = service_path
            movie["qualityProfileId"] = int(movie.get("qualityProfileId") or 1)
            movie["monitored"] = False
            movie["addOptions"] = {"searchForMovie": False}

            async with self.session.post(
                f"{base}/api/v3/movie",
                json=movie,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as post_resp:
                if post_resp.status in (200, 201):
                    created = None
                    try:
                        created = await post_resp.json()
                    except Exception:
                        created = None
                    if isinstance(created, dict) and created.get("id"):
                        await self._trigger_command("radarr", {"name": "RescanMovie", "movieId": int(created["id"])})
                    log.info("Registered movie tmdb=%s in Radarr at %s", tmdb_id, service_path)
                    return "added", ""
                body = await post_resp.text()
                is_exists, err_msg = _parse_arr_error(body, {"MovieExistsValidator"})
                if is_exists:
                    return "exists", ""
                log.warning("Radarr add movie failed (HTTP %s): %s", post_resp.status, err_msg)
                return "error", f"HTTP {post_resp.status}: {err_msg}"
        except Exception as exc:
            log.warning("Radarr register error for tmdb=%s: %s", tmdb_id, exc)
            return "error", str(exc)

    async def add_sonarr_series(
        self, tmdb_id: int | None, tvdb_id: int | None, service_path: str
    ) -> tuple[ArrAddStatus, str]:
        key = self.sonarr_api_key()
        if not self.cfg.sonarr_url or not key:
            return "error", "Sonarr URL or API key not configured"
        base = self.cfg.sonarr_url.rstrip("/")
        headers = {"X-Api-Key": key}
        term = f"tvdb:{tvdb_id}" if tvdb_id else (f"tmdb:{tmdb_id}" if tmdb_id else "")
        if not term:
            return "error", "Missing tvdb_id and tmdb_id"
        try:
            async with self.session.get(
                f"{base}/api/v3/series/lookup",
                params={"term": term},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    return "error", f"Sonarr lookup failed (HTTP {resp.status})"
                results = await resp.json()
            if not isinstance(results, list) or not results:
                return "error", f"Series {term} not found in Sonarr lookup"
            series = results[0]
            series["path"] = service_path
            series["qualityProfileId"] = int(series.get("qualityProfileId") or 1)
            series["monitored"] = False
            series["addOptions"] = {"searchForMissingEpisodes": False}

            async with self.session.post(
                f"{base}/api/v3/series",
                json=series,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as post_resp:
                if post_resp.status in (200, 201):
                    created = None
                    try:
                        created = await post_resp.json()
                    except Exception:
                        created = None
                    if isinstance(created, dict) and created.get("id"):
                        await self._trigger_command("sonarr", {"name": "RescanSeries", "seriesId": int(created["id"])})
                    log.info("Registered series %s in Sonarr at %s", term, service_path)
                    return "added", ""
                body = await post_resp.text()
                is_exists, err_msg = _parse_arr_error(body, {"SeriesExistsValidator"})
                if is_exists:
                    return "exists", ""
                log.warning("Sonarr add series failed (HTTP %s): %s", post_resp.status, err_msg)
                return "error", f"HTTP {post_resp.status}: {err_msg}"
        except Exception as exc:
            log.warning("Sonarr register error for %s: %s", term, exc)
            return "error", str(exc)
