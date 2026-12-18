"""TMDB primary metadata lookup provider."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from ..core.config import Config, SettingsStore
from .base import BaseMetadataProvider, normalize_genre_list, normalize_genre_name, title_similarity

log = logging.getLogger("movarr")


class TMDBClient(BaseMetadataProvider):
    provider_id = "tmdb"
    provider_name = "TMDB"
    BASE_URL = "https://api.themoviedb.org/3"

    def __init__(self, cfg: Config, settings: SettingsStore, session: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session
        self._localized_title_cache: dict[tuple[str, int, str], str] = {}

    @property
    def enabled(self) -> bool:
        return self.settings.tmdb_enabled and bool(self.cfg.tmdb_read_token or self.cfg.tmdb_api_key)

    @property
    def auto_confidence(self) -> float:
        return self.settings.tmdb_auto_confidence

    def _auth_params_headers(self) -> tuple[dict[str, Any], dict[str, str]]:
        params: dict[str, Any] = {}
        headers: dict[str, str] = {}
        if self.cfg.tmdb_read_token:
            headers["Authorization"] = f"Bearer {self.cfg.tmdb_read_token}"
        else:
            params["api_key"] = self.cfg.tmdb_api_key
        return params, headers

    async def _search(
        self, kind: str, query: str, year: int | None, language: str
    ) -> list[dict[str, Any]]:
        if not self.enabled or not query:
            return []
        params, headers = self._auth_params_headers()
        params.update({
            "query": query,
            "include_adult": "true",
            "language": language,
        })
        if year:
            params["year" if kind == "movie" else "first_air_date_year"] = str(year)

        url = f"{self.BASE_URL}/search/{kind}"
        try:
            async with self.session.get(
                url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    log.warning("TMDB %s search failed: HTTP %s", kind, resp.status)
                    return []
                payload = await resp.json()
                return payload.get("results", [])[:5]
        except Exception as exc:
            log.warning("TMDB %s search error: %s", kind, exc)
            return []

    async def _fetch_alt_titles(self, kind: str, tmdb_id: int) -> list[str]:
        """Fetch alternative titles and all official translated titles in a single TMDB request."""
        params, headers = self._auth_params_headers()
        params["append_to_response"] = "alternative_titles,translations"
        url = f"{self.BASE_URL}/{kind}/{tmdb_id}"
        try:
            async with self.session.get(
                url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    return []
                payload = await resp.json()
                titles: list[str] = []
                seen: set[str] = set()

                def _add(val: Any) -> None:
                    s = str(val or "").strip()
                    k = s.lower()
                    if s and k not in seen:
                        seen.add(k)
                        titles.append(s)

                # Case 1: Default (en-US) title/name on the item itself
                _add(payload.get("name" if kind == "tv" else "title"))
                _add(payload.get("original_name" if kind == "tv" else "original_title"))

                # Case 2: Alternative titles (AKA / regional aliases)
                alt_block = payload.get("alternative_titles") or {}
                for e in alt_block.get("results" if kind == "tv" else "titles", []) or []:
                    if isinstance(e, dict):
                        _add(e.get("title"))

                # Case 3: Official localized translations across all languages (en, ja, zh, ko, ...)
                tr_block = payload.get("translations") or {}
                for tr in tr_block.get("translations", []) or []:
                    if not isinstance(tr, dict):
                        continue
                    data = tr.get("data")
                    if isinstance(data, dict):
                        _add(data.get("name" if kind == "tv" else "title"))

                return titles
        except Exception as exc:
            log.warning("TMDB %s/%s title lookup error: %s", kind, tmdb_id, exc)
            return []

    async def fetch_localized_title(self, media_type: str, tmdb_id: int, language: str) -> str:
        """Fetch the localized display title for a TMDB movie or TV show in a specific language."""
        kind = "tv" if media_type == "tv" else "movie"
        lang = (language or "").strip()
        if not self.enabled or not lang or not tmdb_id:
            return ""
        cache_key = (kind, int(tmdb_id), lang.lower())
        if cache_key in self._localized_title_cache:
            return self._localized_title_cache[cache_key]

        params, headers = self._auth_params_headers()
        params["language"] = lang
        url = f"{self.BASE_URL}/{kind}/{int(tmdb_id)}"
        try:
            async with self.session.get(
                url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    log.warning("TMDB localized title %s/%s (%s) failed: HTTP %s", kind, tmdb_id, lang, resp.status)
                    return ""
                payload = await resp.json()
                title = str(payload.get("name" if kind == "tv" else "title") or "").strip()
                self._localized_title_cache[cache_key] = title
                return title
        except Exception as exc:
            log.warning("TMDB localized title %s/%s (%s) error: %s", kind, tmdb_id, lang, exc)
            return ""

    async def fetch_genres(self, language: str = "en-US") -> list[dict[str, Any]]:
        """Fetch and merge official Movie + TV genres from TMDB API, sorted A-Z."""
        if not (self.cfg.tmdb_read_token or self.cfg.tmdb_api_key):
            return []
        params, headers = self._auth_params_headers()
        params["language"] = language
        merged: dict[int, str] = {}
        for kind in ("movie", "tv"):
            url = f"{self.BASE_URL}/genre/{kind}/list"
            try:
                async with self.session.get(
                    url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
                ) as resp:
                    if resp.status != 200:
                        continue
                    payload = await resp.json()
                    for g in payload.get("genres", []):
                        gid = int(g.get("id", 0))
                        gname = normalize_genre_name(str(g.get("name", "")).strip())
                        if gid and gname and gid not in merged:
                            merged[gid] = gname
            except Exception as exc:
                log.warning("TMDB %s genre list error: %s", kind, exc)
        return [{"id": gid, "name": name} for gid, name in sorted(merged.items(), key=lambda x: x[1].lower())]

    async def fetch_tvdb_id(self, tmdb_tv_id: int) -> int | None:
        """Resolve TVDB ID from TMDB external_ids (used for Sonarr registration)."""
        if not self.enabled:
            return None
        params, headers = self._auth_params_headers()
        url = f"{self.BASE_URL}/tv/{tmdb_tv_id}/external_ids"
        try:
            async with self.session.get(
                url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
                tvdb_id = payload.get("tvdb_id")
                return int(tvdb_id) if tvdb_id else None
        except Exception:
            return None

    async def _boost_with_alt_titles(
        self, kind: str, hit: dict[str, Any] | None, query: str, year: int | None
    ) -> dict[str, Any] | None:
        if not hit or not hit.get("id") or hit["score"] >= self.settings.tmdb_auto_confidence:
            return hit
        alts = await self._fetch_alt_titles(kind, int(hit["id"]))
        if not alts:
            return hit
        best_sim = max(title_similarity(query, t) for t in alts)
        cand_year = hit.get("year")
        bonus = 0.0
        if year and cand_year:
            if cand_year == year:
                bonus = 0.12
            elif abs(cand_year - year) == 1:
                bonus = 0.05
            else:
                bonus = -0.15
        alt_score = round(max(0.0, min(1.0, best_sim + bonus)), 3)
        if alt_score > hit["score"]:
            updated = dict(hit)
            updated["score"] = alt_score
            return updated
        return hit

    async def _boost_best_and_top_cross_script(
        self,
        kind: str,
        results: list[dict[str, Any]],
        hit: dict[str, Any] | None,
        query: str,
        year: int | None,
    ) -> dict[str, Any] | None:
        """Boost the best scored hit and any top-3 TMDB results that had 0.0 cross-script similarity."""
        boosted = await self._boost_with_alt_titles(kind, hit, query, year)
        if not results:
            return boosted
        is_tv = kind == "tv"
        best_id = boosted.get("id") if boosted else None
        extra_cands: list[dict[str, Any]] = []
        seen_ids: set[Any] = {best_id} if best_id else set()
        for raw in results[:3]:
            rid = raw.get("id")
            if not rid or rid in seen_ids:
                continue
            titles = [
                raw.get("name" if is_tv else "title") or "",
                raw.get("original_name" if is_tv else "original_title") or "",
            ]
            if max(title_similarity(query, t) for t in titles) >= 0.25:
                continue
            cand = self._best([raw], query, year, is_tv=is_tv)
            if cand:
                seen_ids.add(rid)
                extra_cands.append(cand)
        if not extra_cands:
            return boosted
        boosted_extras = await asyncio.gather(
            *(self._boost_with_alt_titles(kind, c, query, year) for c in extra_cands)
        )
        winner = boosted
        for cand in boosted_extras:
            if cand and (not winner or cand["score"] > winner["score"]):
                winner = cand
        return winner

    async def _lookup_single(
        self, query: str, year: int | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        lang = self.cfg.tmdb_language
        log.info("[classifier:TMDB] [Query] q=%r year=%s lang=%s", query, year, lang)
        movies, tvs = await asyncio.gather(
            self._search("movie", query, year, lang),
            self._search("tv", query, year, lang),
        )
        if year and not movies and not tvs:
            movies, tvs = await asyncio.gather(
                self._search("movie", query, None, lang),
                self._search("tv", query, None, lang),
            )
        m_hit = self._best(movies, query, year, is_tv=False)
        t_hit = self._best(tvs, query, year, is_tv=True)
        m_hit, t_hit = await asyncio.gather(
            self._boost_best_and_top_cross_script("movie", movies, m_hit, query, year),
            self._boost_best_and_top_cross_script("tv", tvs, t_hit, query, year),
        )
        return m_hit, t_hit

    async def lookup(
        self, queries: list[str], year: int | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        m_hit: dict[str, Any] | None = None
        t_hit: dict[str, Any] | None = None
        seen: set[str] = set()
        threshold = self.auto_confidence
        for q in queries:
            key = q.strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            am, at = await self._lookup_single(q, year)

            # Tie-breaker: when movie & TV were previously tied on an earlier query (e.g. "심야식당" 2015),
            # check if this secondary query (e.g. "Midnight Diner") uniquely confirms one of the tied candidates.
            if (
                m_hit
                and t_hit
                and m_hit["score"] >= threshold
                and t_hit["score"] >= threshold
                and abs(m_hit["score"] - t_hit["score"]) < 0.08
            ):
                m_confirm = am["score"] if (am and am.get("id") == m_hit.get("id")) else 0.0
                t_confirm = at["score"] if (at and at.get("id") == t_hit.get("id")) else 0.0
                if m_confirm - t_confirm >= 0.08:
                    t_hit = dict(t_hit)
                    t_hit["score"] = round(min(t_hit["score"], max(0.0, m_hit["score"] - 0.10)), 3)
                    break
                if t_confirm - m_confirm >= 0.08:
                    m_hit = dict(m_hit)
                    m_hit["score"] = round(min(m_hit["score"], max(0.0, t_hit["score"] - 0.10)), 3)
                    break

            if am and (not m_hit or am["score"] > m_hit["score"]):
                m_hit = am
            if at and (not t_hit or at["score"] > t_hit["score"]):
                t_hit = at

            m_score = m_hit["score"] if m_hit else 0.0
            t_score = t_hit["score"] if t_hit else 0.0
            is_tied = (
                m_score >= threshold
                and t_score >= threshold
                and abs(m_score - t_score) < 0.08
            )
            if max(m_score, t_score) >= threshold and not is_tied:
                break
        return m_hit, t_hit

    @staticmethod
    def _best(
        results: list[dict[str, Any]], query: str, year: int | None, is_tv: bool
    ) -> dict[str, Any] | None:
        best_item: dict[str, Any] | None = None
        best_score = -1.0
        for r in results:
            titles = [
                r.get("name" if is_tv else "title") or "",
                r.get("original_name" if is_tv else "original_title") or "",
            ]
            sim = max(title_similarity(query, t) for t in titles)
            date_str = r.get("first_air_date" if is_tv else "release_date") or ""
            cand_year = int(date_str[:4]) if len(date_str) >= 4 and date_str[:4].isdigit() else None
            bonus = 0.0
            if year and cand_year:
                if cand_year == year:
                    bonus = 0.12
                elif abs(cand_year - year) == 1:
                    bonus = 0.05
                else:
                    bonus = -0.15
            score = max(0.0, min(1.0, sim + bonus))
            if score > best_score:
                best_score = score
                raw_gids = r.get("genre_ids", [])
                best_item = {
                    "id": r.get("id"),
                    "tmdb_id": r.get("id"),
                    "imdb_id": "",
                    "provider": "TMDB",
                    "title": titles[0] or titles[1],
                    "original_title": titles[1],
                    "year": cand_year,
                    "genres": normalize_genre_list(raw_gids),
                    "genre_ids": raw_gids,
                    "adult": bool(r.get("adult", False)),
                    "original_language": r.get("original_language") or "",
                    "origin_country": r.get("origin_country") or [],
                    "score": round(score, 3),
                }
        return best_item
