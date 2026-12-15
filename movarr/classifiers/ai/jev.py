"""Jev (TypeSafe AI System One) decision classifier provider."""

from __future__ import annotations

import logging
import re
from typing import Any

import aiohttp

from ...core.config import SettingsStore
from .base import (
    COUNTRY_CRITERIA,
    BaseDecisionProvider,
    _resolve_ai_country,
    _resolve_choice_to_category_id,
    build_category_choice_map,
)

log = logging.getLogger("movarr")


class JevDecisionProvider(BaseDecisionProvider):
    """Secondary classifier via TypeSafe AI Jev System One API."""

    provider_name = "Jev"
    DEFAULT_URL = "https://api.typesafe.ai/v1/systemone"

    @property
    def base_url(self) -> str:
        return (self._entry_base_url or self.cfg.jev_base_url or self.DEFAULT_URL).rstrip("/")

    @property
    def model(self) -> str:
        return self._entry_model or self.cfg.jev_model or "jev-latest"

    @property
    def enabled(self) -> bool:
        return (not self.cfg.no_gemini) and bool(self.cfg.jev_api_key and self.base_url and self.model)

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
            "state": {
                "item": "Completed media item",
                "name": name,
                "video_file_count": video_count,
                "tmdb_hint": tmdb_hint or "none",
            },
            "questions": {
                "category": {
                    "type": "choice",
                    "instructions": "Which media library category does this item belong to?",
                    "criteria": cat_criteria,
                },
                "country": {
                    "type": "choice",
                    "instructions": "Which country originally produced this work? Use Other if it is from another country or unclear.",
                    "criteria": dict(COUNTRY_CRITERIA),
                },
            },
        }

    @staticmethod
    def parse_response(
        data: dict[str, Any],
        country_format: str = "english_name",
        key_to_id: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        answers = data.get("answers") or data.get("results") or data.get("decisions")
        if not isinstance(answers, dict):
            return None
        cat_ans = answers.get("category", {})
        country_ans = answers.get("country", {})

        raw_choice = str(cat_ans.get("choice") or cat_ans.get("selected") or "Unknown")
        cat_id = _resolve_choice_to_category_id(raw_choice, key_to_id)
        confidence = float(cat_ans.get("confidence", cat_ans.get("probability", 0.0)))
        country_choice = str(country_ans.get("choice") or country_ans.get("selected") or "").strip() or None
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
            "[classifier:jev] [Query] model=%s name=%r videos=%d hint=%r",
            self.model, name, video_count, tmdb_hint or "none",
        )
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.cfg.jev_api_key}",
        }
        _, key_to_id = build_category_choice_map(self.settings)
        payload = self.build_payload(self.model, self.settings, name, video_count, tmdb_hint)
        try:
            async with self.session.post(
                self.base_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    log.warning("Jev API failed: HTTP %s (%s)", resp.status, body[:200])
                    return None
                data = await resp.json()
            return self.parse_response(data, self.settings.country_format, key_to_id=key_to_id)
        except Exception as exc:
            log.warning("Jev error for %s: %s", name, exc)
            return None

    async def list_models(self, base_url_override: str = "") -> list[str]:
        if not self.cfg.jev_api_key:
            return []
        ep = (base_url_override or self.base_url).rstrip("/")
        models_url = re.sub(r"/systemone$", "/models", ep)
        if models_url == ep:
            models_url = "https://api.typesafe.ai/v1/models"
        headers = {"Authorization": f"Bearer {self.cfg.jev_api_key}"}
        async with self.session.get(
            models_url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Jev models HTTP {resp.status}")
            data = await resp.json()
        items = data.get("data") or data.get("models") or []
        return sorted({str(m.get("id") or m.get("name") or m) for m in items if m})
