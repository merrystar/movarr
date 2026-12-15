"""Ordered AI decision provider fallback router with rate-limit delay and retries."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from ...core.config import AIProviderEntry, Config, SettingsStore
from .anthropic import AnthropicProvider
from .base import BaseDecisionProvider, NullDecisionProvider
from .gemini import GeminiDecisionsProvider
from .jev import JevDecisionProvider
from .openai_compat import OpenAICompatibleProvider
from .openai_decisions import OpenAIDecisionsProvider

log = logging.getLogger("movarr")

PROVIDER_CLASSES: dict[str, type[BaseDecisionProvider]] = {
    "jev": JevDecisionProvider,
    "openai_decisions": OpenAIDecisionsProvider,
    "gemini_decisions": GeminiDecisionsProvider,
    "openai_compatible": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "none": NullDecisionProvider,
}


class AIDecisionRouter:
    """Routes secondary AI classification across an ordered fallback chain with rate-limit delay and retries."""

    def __init__(self, cfg: Config, settings: SettingsStore, session: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session
        self._rate_lock = asyncio.Lock()
        self._last_request_ts = 0.0

    def _build_provider(self, entry: AIProviderEntry) -> BaseDecisionProvider:
        cls = PROVIDER_CLASSES.get(entry.provider, NullDecisionProvider)
        return cls(self.cfg, self.settings, self.session, entry=entry)

    def active_chain(self) -> list[BaseDecisionProvider]:
        if not self.settings.ai_enabled:
            return []
        chain: list[BaseDecisionProvider] = []
        for entry in self.settings.ai_providers:
            if not entry.enabled:
                continue
            prov = self._build_provider(entry)
            if prov.enabled:
                chain.append(prov)
        return chain

    def current_provider(self) -> BaseDecisionProvider:
        chain = self.active_chain()
        if chain:
            return chain[0]
        return NullDecisionProvider(self.cfg, self.settings, self.session)

    @property
    def provider_name(self) -> str:
        return self.current_provider().provider_name

    @property
    def enabled(self) -> bool:
        return bool(self.active_chain())

    async def _wait_request_delay(self) -> None:
        delay = self.settings.ai_request_delay_sec
        if delay <= 0:
            return
        async with self._rate_lock:
            now = time.monotonic()
            elapsed = now - self._last_request_ts
            if self._last_request_ts > 0 and elapsed < delay:
                await asyncio.sleep(delay - elapsed)
            self._last_request_ts = time.monotonic()

    async def classify(self, name: str, video_count: int, tmdb_hint: str = "") -> dict[str, Any] | None:
        chain = self.active_chain()
        if not chain:
            return None
        max_attempts = 1 + self.settings.ai_max_retries
        retry_delay = self.settings.ai_retry_delay_sec

        for p_idx, prov in enumerate(chain):
            for attempt in range(1, max_attempts + 1):
                await self._wait_request_delay()
                res = await prov.classify(name, video_count, tmdb_hint)
                if res is not None:
                    res = dict(res)
                    res["provider"] = prov.provider_name
                    return res
                if attempt < max_attempts:
                    log.warning(
                        "[AI-RETRY] %s failed for %s (attempt %d/%d); retrying in %.1fs",
                        prov.provider_name, name, attempt, max_attempts, retry_delay,
                    )
                    if retry_delay > 0:
                        await asyncio.sleep(retry_delay)
            if p_idx + 1 < len(chain):
                log.warning(
                    "[AI-FALLBACK] %s exhausted %d attempt(s) for %s -> falling back to %s",
                    prov.provider_name, max_attempts, name, chain[p_idx + 1].provider_name,
                )
        return None

    async def list_models(self, provider_key: str | None = None, base_url_override: str = "") -> list[str]:
        key = provider_key or self.settings.ai_provider
        cls = PROVIDER_CLASSES.get(key)
        if not cls:
            return []
        prov = cls(self.cfg, self.settings, self.session)
        return await prov.list_models(base_url_override=base_url_override)
