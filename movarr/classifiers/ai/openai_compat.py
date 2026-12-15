"""OpenAI-compatible /chat/completions classifier provider (OpenAI, Ollama, OpenRouter, Groq, etc.)."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from .base import (
    BaseDecisionProvider,
    _build_json_classification_prompt,
    _extract_json_object,
    _fetch_openai_models,
    _is_local_endpoint,
    _normalize_json_decision,
)

log = logging.getLogger("movarr")


class OpenAICompatibleProvider(BaseDecisionProvider):
    """Secondary classifier via OpenAI-compatible /chat/completions."""

    provider_name = "OpenAI-Compatible"

    @property
    def base_url(self) -> str:
        return (self._entry_base_url or self.cfg.ai_base_url or "https://api.openai.com/v1").rstrip("/")

    @property
    def model(self) -> str:
        return self._entry_model or self.cfg.ai_model or "gpt-4o-mini"

    @property
    def enabled(self) -> bool:
        if self.cfg.no_gemini or not self.base_url or not self.model:
            return False
        return bool(self.cfg.ai_api_key or _is_local_endpoint(self.base_url))

    async def classify(self, name: str, video_count: int, tmdb_hint: str = "") -> dict[str, Any] | None:
        if not self.enabled:
            return None
        log.info(
            "[classifier:openai_compatible] [Query] model=%s name=%r videos=%d hint=%r",
            self.model, name, video_count, tmdb_hint or "none",
        )
        system_prompt, user_prompt, key_to_id = _build_json_classification_prompt(
            self.settings, name, video_count, tmdb_hint, prompt_override=self._entry_prompt
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.cfg.ai_api_key:
            headers["Authorization"] = f"Bearer {self.cfg.ai_api_key}"
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        url = f"{self.base_url}/chat/completions"
        try:
            async with self.session.post(
                url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=30)
            ) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    log.warning("OpenAI-compatible API failed: HTTP %s (%s)", resp.status, body[:200])
                    return None
                data = await resp.json()
            content = str(data["choices"][0]["message"]["content"])
            parsed = _extract_json_object(content)
            if not parsed:
                log.warning("OpenAI-compatible response was not valid JSON: %s", content[:160])
                return None
            return _normalize_json_decision(parsed, key_to_id, self.settings.country_format)
        except Exception as exc:
            log.warning("OpenAI-compatible error for %s: %s", name, exc)
            return None

    async def list_models(self, base_url_override: str = "") -> list[str]:
        url = (base_url_override or self.base_url).rstrip("/")
        if not url:
            return []
        return await _fetch_openai_models(self.session, url, self.cfg.ai_api_key)
