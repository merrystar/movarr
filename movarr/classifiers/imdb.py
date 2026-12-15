"""IMDb primary/fallback metadata provider backed by OMDb API (https://www.omdbapi.com/)."""

from __future__ import annotations

import asyncio
import logging
from functools import cache
from typing import Any

import aiohttp
from babel import Locale as BabelLocale

from ..core.config import Config, SettingsStore
from ..core.parser import country_name_to_code
from .base import BaseMetadataProvider, normalize_genre_name, title_similarity

log = logging.getLogger("movarr")


@cache
def _english_language_name_to_code() -> dict[str, str]:
    """Build English language name (lowercase) -> ISO 639-1 2-letter code map from Babel CLDR."""
    mapping: dict[str, str] = {
        "english": "en",
        "japanese": "ja",
        "korean": "ko",
        "chinese": "zh",
        "mandarin": "zh",
        "cantonese": "zh",
        "french": "fr",
        "german": "de",
        "spanish": "es",
        "italian": "it",
        "russian": "ru",
        "hindi": "hi",
        "arabic": "ar",
        "portuguese": "pt",
        "thai": "th",
    }
    langs = getattr(BabelLocale("en"), "languages", None) or {}
    for code, name in langs.items():
        if len(code) == 2 and code.isalpha() and name:
            mapping[str(name).lower()] = code.lower()
    return mapping


def _parse_omdb_countries(raw: str) -> list[str]:
    if not raw or raw.upper() == "N/A":
        return []
    codes: list[str] = []
    for part in raw.split(","):
        code = country_name_to_code(part.strip())
        if code and code not in codes:
            codes.append(code)
    return codes


def _parse_omdb_language(raw: str) -> str:
    if not raw or raw.upper() == "N/A":
        return ""
    first = raw.split(",")[0].strip().lower()
    return _english_language_name_to_code().get(first, "")


def _parse_omdb_genres(raw: str) -> tuple[list[str], bool]:
    if not raw or raw.upper() == "N/A":
        return [], False
    genres: list[str] = []
    seen: set[str] = set()
    is_adult = False
    for part in raw.split(","):
        key = part.strip().lower()
        if not key:
            continue
        if key == "adult":
            is_adult = True
            continue
        norm = normalize_genre_name(part)
        if norm and norm.lower() not in seen:
            seen.add(norm.lower())
            genres.append(norm)
    return genres, is_adult


def _parse_omdb_year(raw: str) -> int | None:
    s = str(raw or "").strip()
    if len(s) >= 4 and s[:4].isdigit():
        return int(s[:4])
    return None


class IMDbClient(BaseMetadataProvider):
    """Metadata lookup provider using IMDb data via OMDb REST API."""

    provider_id = "imdb"
    provider_name = "IMDb"
    BASE_URL = "https://www.omdbapi.com/"

    def __init__(self, cfg: Config, settings: SettingsStore, session: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session

    @property
    def enabled(self) -> bool:
        return self.settings.imdb_enabled and bool(self.cfg.omdb_api_key)

    @property
    def auto_confidence(self) -> float:
        return self.settings.imdb_auto_confidence

    async def _search(
        self, kind: str, query: str, year: int | None
    ) -> list[dict[str, Any]]:
        if not self.enabled or not query:
            return []
        omdb_type = "series" if kind == "tv" else "movie"
        params: dict[str, str] = {
            "apikey": self.cfg.omdb_api_key,
            "s": query,
            "type": omdb_type,
        }
        if year:
            params["y"] = str(year)
        try:
            async with self.session.get(
                self.BASE_URL, params=params, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    log.warning("OMDb %s search failed: HTTP %s", kind, resp.status)
                    return []
                payload = await resp.json()
                if payload.get("Response") != "True":
                    return []
                return list(payload.get("Search") or [])[:5]
        except Exception as exc:
            log.warning("OMDb %s search error: %s", kind, exc)
            return []

    async def _fetch_detail(self, imdb_id: str) -> dict[str, Any] | None:
        if not self.enabled or not imdb_id:
            return None
        params = {"apikey": self.cfg.omdb_api_key, "i": imdb_id}
        try:
            async with self.session.get(
                self.BASE_URL, params=params, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
                return payload if payload.get("Response") == "True" else None
        except Exception as exc:
            log.warning("OMDb detail error for %s: %s", imdb_id, exc)
            return None

    @staticmethod
    def _pick_best_search_item(
        results: list[dict[str, Any]], query: str, year: int | None
    ) -> tuple[dict[str, Any] | None, float]:
        best_raw: dict[str, Any] | None = None
        best_score = 0.0
        for r in results:
            title = str(r.get("Title") or "").strip()
            if not title:
                continue
            sim = title_similarity(query, title)
            cand_year = _parse_omdb_year(r.get("Year"))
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
                best_raw = r
        return best_raw, round(best_score, 3)

    async def _build_hit(self, raw_item: dict[str, Any] | None, score: float) -> dict[str, Any] | None:
        if not raw_item:
            return None
        imdb_id = str(raw_item.get("imdbID") or "").strip()
        detail = await self._fetch_detail(imdb_id) if imdb_id else None
        src = detail or raw_item
        title = str(src.get("Title") or raw_item.get("Title") or "").strip()
        cand_year = _parse_omdb_year(src.get("Year") or raw_item.get("Year"))
        genres, genre_adult = _parse_omdb_genres(str(src.get("Genre") or ""))
        rated = str(src.get("Rated") or "").strip().upper()
        is_adult = genre_adult or rated in ("X", "XXX")
        return {
            "tmdb_id": None,
            "imdb_id": imdb_id,
            "provider": "IMDb",
            "title": title,
            "original_title": title,
            "year": cand_year,
            "genres": genres,
            "adult": is_adult,
            "original_language": _parse_omdb_language(str(src.get("Language") or "")),
            "origin_country": _parse_omdb_countries(str(src.get("Country") or "")),
            "score": score,
        }

    async def _lookup_single(
        self, query: str, year: int | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        log.info("[classifier:IMDb] [Query] q=%r year=%s", query, year)
        movies, tvs = await asyncio.gather(
            self._search("movie", query, year),
            self._search("tv", query, year),
        )
        if year and not movies and not tvs:
            movies, tvs = await asyncio.gather(
                self._search("movie", query, None),
                self._search("tv", query, None),
            )
        m_raw, m_score = self._pick_best_search_item(movies, query, year)
        t_raw, t_score = self._pick_best_search_item(tvs, query, year)
        m_hit, t_hit = await asyncio.gather(
            self._build_hit(m_raw, m_score),
            self._build_hit(t_raw, t_score),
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

            # Tie-breaker: when movie & TV were previously tied, use secondary query to confirm the winner
            if (
                m_hit
                and t_hit
                and m_hit["score"] >= threshold
                and t_hit["score"] >= threshold
                and abs(m_hit["score"] - t_hit["score"]) < 0.08
            ):
                m_confirm = am["score"] if (am and am.get("imdb_id") and am.get("imdb_id") == m_hit.get("imdb_id")) else 0.0
                t_confirm = at["score"] if (at and at.get("imdb_id") and at.get("imdb_id") == t_hit.get("imdb_id")) else 0.0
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
