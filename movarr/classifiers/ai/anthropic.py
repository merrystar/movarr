"""Anthropic Claude Messages API classifier provider."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from .base import (
    BaseDecisionProvider,
    _build_json_classification_prompt,
    _extract_json_object,
    _normalize_json_decision,
)

log = logging.getLogger("movarr")


class AnthropicProvider(BaseDecisionProvider):
    """Secondary classifier via Anthropic Claude Messages API."""

    provider_name = "Anthropic"
    MESSAGES_URL = "https://api.anthropic.com/v1/messages"

    @property
    def model(self) -> str:
        return self._entry_model or self.cfg.anthropic_model or "claude-3-5-haiku-latest"

    @property
    def enabled(self) -> bool:
        return (not self.cfg.no_gemini) and bool(self.cfg.anthropic_api_key and self.model)

    async def classify(self, name: str, video_count: int, tmdb_hint: str = "") -> dict[str, Any] | None:
        if not self.enabled:
            return None
        log.info(
            "[classifier:anthropic] [Query] model=%s name=%r videos=%d hint=%r",
            self.model, name, video_count, tmdb_hint or "none",
        )
        system_prompt, user_prompt, key_to_id = _build_json_classification_prompt(
            self.settings, name, video_count, tmdb_hint, prompt_override=self._entry_prompt
        )
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.cfg.anthropic_api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": self.model,
            "max_tokens": 256,
            "temperature": 0.0,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        try:
            async with self.session.post(
                self.MESSAGES_URL, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=30)
            ) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    log.warning("Anthropic API failed: HTTP %s (%s)", resp.status, body[:200])
                    return None
                data = await resp.json()
            text_parts = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]
            parsed = _extract_json_object("\n".join(text_parts))
            if not parsed:
                log.warning("Anthropic response was not valid JSON")
                return None
            return _normalize_json_decision(parsed, key_to_id, self.settings.country_format)
        except Exception as exc:
            log.warning("Anthropic error for %s: %s", name, exc)
            return None

    async def list_models(self, base_url_override: str = "") -> list[str]:
        if not self.cfg.anthropic_api_key:
            return []
        headers = {
            "x-api-key": self.cfg.anthropic_api_key,
            "anthropic-version": "2023-06-01",
        }
        async with self.session.get(
            "https://api.anthropic.com/v1/models",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Anthropic models HTTP {resp.status}")
            data = await resp.json()
        items = data.get("data") or []
        return sorted({str(m.get("id", "")) for m in items if m.get("id")})
