"""Ordered primary metadata provider router (TMDB -> IMDb/OMDb fallback chain)."""

from __future__ import annotations

from typing import Any

from ..core.config import SettingsStore
from .base import BaseMetadataProvider


class MetadataRouter(BaseMetadataProvider):
    """Routes primary metadata lookups across ordered providers (e.g. TMDB -> IMDb) until confidence is met."""

    def __init__(self, settings: SettingsStore, providers: list[BaseMetadataProvider]) -> None:
        self.settings = settings
        self.providers = providers

    @property
    def ordered_providers(self) -> list[BaseMetadataProvider]:
        order = self.settings.metadata_provider_order
        if order == "imdb_first":
            rank = {"imdb": 0, "tmdb": 1}
        else:
            rank = {"tmdb": 0, "imdb": 1}
        return sorted(
            self.providers,
            key=lambda p: rank.get(getattr(p, "provider_id", p.provider_name.lower()), 99),
        )

    @property
    def enabled_providers(self) -> list[BaseMetadataProvider]:
        return [p for p in self.ordered_providers if p.enabled]

    @property
    def enabled(self) -> bool:
        return bool(self.enabled_providers)

    @property
    def provider_name(self) -> str:
        active = self.enabled_providers
        if len(active) == 1:
            return active[0].provider_name
        if len(active) > 1:
            return "/".join(p.provider_name for p in active)
        return "Metadata"

    async def lookup(
        self, queries: list[str], year: int | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        m_hit: dict[str, Any] | None = None
        t_hit: dict[str, Any] | None = None
        for prov in self.enabled_providers:
            am, at = await prov.lookup(queries, year)
            if am and (not m_hit or am["score"] > m_hit["score"]):
                m_hit = am
            if at and (not t_hit or at["score"] > t_hit["score"]):
                t_hit = at
            best_prov_score = max(
                am["score"] if am else 0.0,
                at["score"] if at else 0.0,
            )
            if best_prov_score >= prov.auto_confidence:
                break
        return m_hit, t_hit

    async def fetch_tvdb_id(self, tmdb_tv_id: int) -> int | None:
        for prov in self.providers:
            fn = getattr(prov, "fetch_tvdb_id", None)
            if callable(fn):
                return await fn(tmdb_tv_id)
        return None

    async def fetch_localized_title(self, media_type: str, tmdb_id: int, language: str) -> str:
        for prov in self.providers:
            fn = getattr(prov, "fetch_localized_title", None)
            if callable(fn):
                title = await fn(media_type, tmdb_id, language)
                if title:
                    return title
        return ""
