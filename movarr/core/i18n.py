"""Lightweight JSON-based backend i18n helper for bot and notification messages."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger("movarr")

LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"
DEFAULT_LOCALE = "en"
SUPPORTED_UI_LANGUAGES: list[dict[str, str]] = [
    {"code": "en", "label": "English"},
    {"code": "ko", "label": "한국어 (Korean)"},
]
SUPPORTED_UI_LANGUAGE_CODES = {item["code"] for item in SUPPORTED_UI_LANGUAGES}


def normalize_ui_language(raw: str | None) -> str:
    code = str(raw or "").strip().lower().split("-")[0].split("_")[0]
    return code if code in SUPPORTED_UI_LANGUAGE_CODES else DEFAULT_LOCALE


@lru_cache(maxsize=16)
def _load_locale(lang: str) -> dict[str, str]:
    path = LOCALES_DIR / f"{lang}.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except Exception as exc:
        log.warning("Failed to load locale file %s: %s", path, exc)
    return {}


def t(key: str, lang: str | None = None, **kwargs: Any) -> str:
    """Translate key for the given UI language with automatic English fallback."""
    code = normalize_ui_language(lang)
    table = _load_locale(code)
    template = table.get(key)
    if template is None and code != DEFAULT_LOCALE:
        template = _load_locale(DEFAULT_LOCALE).get(key)
    if template is None:
        return key
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except Exception:
        return template
