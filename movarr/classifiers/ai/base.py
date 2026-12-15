"""Abstract base class and shared prompt/response helpers for secondary AI decision classifiers."""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any

import aiohttp

from ...core.config import AIProviderEntry, Config, SettingsStore

log = logging.getLogger("movarr")

COUNTRY_CRITERIA: dict[str, str] = {
    "China": "Originally produced in China (donghua, Chinese drama/film).",
    "Japan": "Originally produced in Japan (Japanese anime, J-drama, Japanese film).",
    "Other": "Produced in another country or origin country cannot be determined.",
    "South Korea": "Originally produced in South Korea (K-drama, Korean film/variety/animation).",
    "United Kingdom": "Originally produced in the United Kingdom.",
    "United States": "Originally produced in the United States (Hollywood/US TV/animation).",
}


def build_category_choice_map(settings: SettingsStore) -> tuple[dict[str, str], dict[str, str]]:
    """Map human-readable choice labels for AI prompts back to immutable internal category IDs."""
    criteria: dict[str, str] = {}
    key_to_id: dict[str, str] = {}
    name_counts: dict[str, int] = {}
    for cat in settings.categories:
        name_counts[cat.name] = name_counts.get(cat.name, 0) + 1
    for cat in settings.categories:
        choice_key = cat.name if name_counts.get(cat.name, 0) == 1 else f"{cat.name} ({cat.id})"
        criteria[choice_key] = cat.ai_criteria or f"Media belonging to the '{cat.name}' library."
        key_to_id[choice_key] = cat.id
    criteria["Unknown"] = "Cannot determine the media category confidently."
    return criteria, key_to_id


def _resolve_choice_to_category_id(choice: str, key_to_id: dict[str, str] | None) -> str:
    if not choice or choice == "Unknown":
        return "Unknown"
    if not key_to_id:
        return choice
    if choice in key_to_id:
        return key_to_id[choice]
    lower = choice.strip().lower()
    for k, cid in key_to_id.items():
        if k.lower() == lower or cid.lower() == lower:
            return cid
    return choice


def _resolve_ai_country(country_choice: str | None, country_format: str) -> str | None:
    if not country_choice or country_choice == "Other":
        return None
    if country_format == "locale_code":
        from ...core.parser import resolve_folder_to_country

        return resolve_folder_to_country(country_choice, "locale_code")
    return country_choice


def _extract_json_object(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            return None
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None


def _build_json_classification_prompt(
    settings: SettingsStore,
    name: str,
    video_count: int,
    tmdb_hint: str,
    prompt_override: str = "",
) -> tuple[str, str, dict[str, str]]:
    """Build system/user prompts for chat-based JSON decision providers (OpenAI-compatible & Anthropic)."""
    criteria, key_to_id = build_category_choice_map(settings)
    cat_lines = "\n".join(f"- {k}: {desc}" for k, desc in criteria.items())
    country_lines = "\n".join(f"- {k}: {desc}" for k, desc in COUNTRY_CRITERIA.items())
    template = prompt_override.strip() or settings.ai_prompt_template
    system_prompt = template.replace("{categories}", cat_lines).replace("{countries}", country_lines)
    if "{categories}" not in template:
        system_prompt += f"\n\nCategories:\n{cat_lines}"
    if "{countries}" not in template:
        system_prompt += f"\n\nCountries:\n{country_lines}"
    user_prompt = (
        f"Completed media item\n"
        f"Name: {name}\n"
        f"Video file count: {video_count}\n"
        f"TMDB hint: {tmdb_hint or 'none'}"
    )
    return system_prompt, user_prompt, key_to_id


def _normalize_json_decision(
    data: dict[str, Any], key_to_id: dict[str, str], country_format: str
) -> dict[str, Any]:
    raw_choice = str(data.get("category", "Unknown")).strip()
    cat_id = _resolve_choice_to_category_id(raw_choice, key_to_id)
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence", 0.0))))
    except (TypeError, ValueError):
        confidence = 0.0
    country_choice = str(data.get("country", "")).strip() or None
    resolved_country = _resolve_ai_country(country_choice, country_format)
    short_reason = str(data.get("reason", "")).strip()
    reason = short_reason or f"{raw_choice} (conf={confidence:.2f}, country={country_choice or '-'})"
    return {
        "category": cat_id,
        "confidence": confidence,
        "country": resolved_country,
        "reason": reason,
    }


def _is_local_endpoint(url: str) -> bool:
    return bool(re.match(r"^https?://(localhost|127\.|192\.168\.|10\.|172\.(?:1[6-9]|2\d|3[01])\.)", url, re.I))


async def _fetch_openai_models(
    session: aiohttp.ClientSession, base_url: str, api_key: str
) -> list[str]:
    root = re.sub(r"/(?:decisions|chat/completions)$", "", base_url.rstrip("/"))
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    async with session.get(
        f"{root}/models", headers=headers, timeout=aiohttp.ClientTimeout(total=15)
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Models endpoint HTTP {resp.status}")
        data = await resp.json()
    items = data.get("data") or data.get("models") or []
    return sorted({str(m.get("id") or m.get("name") or m) for m in items if m})


class BaseDecisionProvider(ABC):
    """Abstract base class (ABC) for secondary AI decision classifiers."""

    provider_name: str = "AI"

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        session: aiohttp.ClientSession,
        entry: AIProviderEntry | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session
        self.entry = entry

    @property
    def _entry_model(self) -> str:
        return self.entry.model if self.entry else self.settings.ai_model

    @property
    def _entry_base_url(self) -> str:
        return self.entry.base_url if self.entry else self.settings.ai_base_url

    @property
    def _entry_prompt(self) -> str:
        return self.entry.prompt_template if self.entry else self.settings.ai_prompt_template

    @property
    @abstractmethod
    def enabled(self) -> bool:
        """Whether this AI classifier provider is configured and enabled."""

    @abstractmethod
    async def classify(self, name: str, video_count: int, tmdb_hint: str = "") -> dict[str, Any] | None:
        """Classify a media item and return normalized category/confidence/country/reason."""

    @abstractmethod
    async def list_models(self, base_url_override: str = "") -> list[str]:
        """Return available model identifiers from the provider API."""


class NullDecisionProvider(BaseDecisionProvider):
    provider_name = "Disabled"

    @property
    def enabled(self) -> bool:
        return False

    async def classify(self, name: str, video_count: int, tmdb_hint: str = "") -> dict[str, Any] | None:
        return None

    async def list_models(self, base_url_override: str = "") -> list[str]:
        return []
