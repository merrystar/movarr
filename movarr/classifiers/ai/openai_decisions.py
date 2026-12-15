"""OpenAI Decisions API classifier provider."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from ...core.config import SettingsStore
from .base import (
    COUNTRY_CRITERIA,
    BaseDecisionProvider,
    _fetch_openai_models,
    _resolve_ai_country,
    _resolve_choice_to_category_id,
    build_category_choice_map,
)

log = logging.getLogger("movarr")


class OpenAIDecisionsProvider(BaseDecisionProvider):
    """Secondary classifier via OpenAI Decisions API (POST /v1/decisions)."""

    provider_name = "OpenAI Decisions"

    @property
    def base_url(self) -> str:
        return (self._entry_base_url or self.cfg.ai_base_url or "https://api.openai.com/v1").rstrip("/")

    @property
    def model(self) -> str:
        return self._entry_model or self.cfg.openai_decisions_model or "gpt-6-luna"

    @property
    def enabled(self) -> bool:
        return (not self.cfg.no_gemini) and bool(self.cfg.ai_api_key and self.base_url and self.model)

    @staticmethod
    def build_payload(
        model: str,
        settings: SettingsStore,
        name: str,
        video_count: int,
        tmdb_hint: str,
    ) -> dict[str, Any]:
        cat_criteria, _ = build_category_choice_map(settings)
        return {
            "model": model,
            "input": (
                f"Completed media item\n"
                f"Name: {name}\n"
                f"Video file count: {video_count}\n"
                f"TMDB hint: {tmdb_hint or 'none'}"
            ),
            "questions": [
                {
                    "id": "category",
                    "type": "choice",
                    "instructions": "Which media library category does this item belong to?",
                    "choices": [{"value": k, "description": desc} for k, desc in cat_criteria.items()],
                },
                {
                    "id": "country",
                    "type": "choice",
                    "instructions": "Which country originally produced this work? Use Other if unclear.",
                    "choices": [{"value": k, "description": desc} for k, desc in COUNTRY_CRITERIA.items()],
                },
            ],
        }

    @staticmethod
    def parse_response(
        data: dict[str, Any],
        country_format: str = "english_name",
        key_to_id: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        raw_answers = data.get("answers") or data.get("results")
        by_id: dict[str, dict[str, Any]] = {}
        if isinstance(raw_answers, dict):
            by_id = raw_answers
        elif isinstance(raw_answers, list):
            for entry in raw_answers:
                if isinstance(entry, dict) and entry.get("id"):
                    by_id[str(entry["id"])] = entry
        if not by_id:
            return None

        cat_ans = by_id.get("category", {})
        country_ans = by_id.get("country", {})

        raw_choice = str(cat_ans.get("choice") or cat_ans.get("value") or "Unknown")
        cat_id = _resolve_choice_to_category_id(raw_choice, key_to_id)
        confidence = float(cat_ans.get("confidence", cat_ans.get("probability", 0.0)))
        country_choice = str(country_ans.get("choice") or country_ans.get("value") or "").strip() or None
        country_conf = float(country_ans.get("confidence", country_ans.get("probability", 0.0)))
        resolved_country = (
            _resolve_ai_country(country_choice, country_format)
            if (country_choice and country_conf >= 0.70)
            else None
        )
        return {
            "category": cat_id,
            "confidence": confidence,
            "country": resolved_country,
            "reason": f"{raw_choice} (prob={confidence:.2f}, country={country_choice or '-'})",
        }

    async def classify(self, name: str, video_count: int, tmdb_hint: str = "") -> dict[str, Any] | None:
        if not self.enabled:
            return None
        log.info(
            "[classifier:openai_decisions] [Query] model=%s name=%r videos=%d hint=%r",
            self.model, name, video_count, tmdb_hint or "none",
        )
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.cfg.ai_api_key}",
        }
        _, key_to_id = build_category_choice_map(self.settings)
        payload = self.build_payload(self.model, self.settings, name, video_count, tmdb_hint)
        url = self.base_url if self.base_url.endswith("/decisions") else f"{self.base_url}/decisions"
        try:
            async with self.session.post(
                url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    log.warning("OpenAI Decisions API failed: HTTP %s (%s)", resp.status, body[:200])
                    return None
                data = await resp.json()
            return self.parse_response(data, self.settings.country_format, key_to_id=key_to_id)
        except Exception as exc:
            log.warning("OpenAI Decisions error for %s: %s", name, exc)
            return None

    async def list_models(self, base_url_override: str = "") -> list[str]:
        return await _fetch_openai_models(
            self.session, (base_url_override or self.base_url).rstrip("/"), self.cfg.ai_api_key
        )
