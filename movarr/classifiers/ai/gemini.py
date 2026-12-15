"""Google Gemini Decisions API classifier provider."""

from __future__ import annotations

import logging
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


class GeminiDecisionsProvider(BaseDecisionProvider):
    """Secondary classifier via Gemini Decisions API (gemini-decision-1) with dynamic category criteria."""

    provider_name = "Gemini"
    DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"

    @property
    def model(self) -> str:
        return self._entry_model or self.cfg.gemini_model

    @property
    def enabled(self) -> bool:
        return (not self.cfg.no_gemini) and bool(self.cfg.gemini_api_key and self.model)

    @staticmethod
    def build_decisions_payload(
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
    def parse_decisions_response(
        data: dict[str, Any],
        country_format: str = "english_name",
        key_to_id: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        answers = data.get("answers")
        if not isinstance(answers, dict):
            return None
        cat_ans = answers.get("category", {})
        country_ans = answers.get("country", {})
        raw_choice = str(cat_ans.get("choice", "Unknown"))
        cat_id = _resolve_choice_to_category_id(raw_choice, key_to_id)
        confidence = float(cat_ans.get("confidence", 0.0))
        country_choice = str(country_ans.get("choice", "")).strip() or None
        country_conf = float(country_ans.get("confidence", 0.0))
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

    async def classify(
        self, name: str, video_count: int, tmdb_hint: str = ""
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        log.info(
            "[classifier:gemini_decisions] [Query] model=%s name=%r videos=%d hint=%r",
            self.model, name, video_count, tmdb_hint or "none",
        )
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.cfg.gemini_api_key,
        }
        _, key_to_id = build_category_choice_map(self.settings)
        payload = self.build_decisions_payload(
            self.model, self.settings, name, video_count, tmdb_hint
        )
        try:
            async with self.session.post(
                self.DECISIONS_URL,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    log.warning("Gemini Decisions API failed: HTTP %s (%s)", resp.status, body[:200])
                    return None
                data = await resp.json()
            return self.parse_decisions_response(data, self.settings.country_format, key_to_id=key_to_id)
        except Exception as exc:
            log.warning("Gemini Decisions error for %s: %s", name, exc)
            return None

    async def list_models(self, base_url_override: str = "") -> list[str]:
        if not self.cfg.gemini_api_key:
            return []
        headers = {"x-goog-api-key": self.cfg.gemini_api_key}
        decision_models: list[str] = []
        all_models: list[str] = []
        page_token = ""
        for _ in range(10):
            params: dict[str, str] = {"pageSize": "1000"}
            if page_token:
                params["pageToken"] = page_token
            async with self.session.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Gemini models HTTP {resp.status}")
                data = await resp.json()
            for m in data.get("models") or []:
                raw_name = str(m.get("name", "")).removeprefix("models/")
                if not raw_name:
                    continue
                all_models.append(raw_name)
                methods = [str(x).lower() for x in (m.get("supportedGenerationMethods") or [])]
                if "createdecision" in methods or "decision" in raw_name.lower():
                    decision_models.append(raw_name)
            page_token = str(data.get("nextPageToken") or "")
            if not page_token:
                break
        return sorted(set(decision_models or all_models))


# Backward-compatible alias
GeminiClassifier = GeminiDecisionsProvider
