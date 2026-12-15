#!/usr/bin/env python3
"""Comprehensive unit tests for Movarr v2 (runs with stdlib only)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

# Stub optional runtime dependencies so tests run cleanly without venv packages
if "discord" not in sys.modules:
    discord_stub = types.ModuleType("discord")
    discord_stub.ui = types.SimpleNamespace(View=object, Button=object)
    discord_stub.Client = object
    discord_stub.Interaction = object
    sys.modules["discord"] = discord_stub

if "aiohttp" not in sys.modules:
    aiohttp_stub = types.ModuleType("aiohttp")
    aiohttp_stub.ClientTimeout = lambda **kw: kw
    aiohttp_stub.web = types.SimpleNamespace(
        Application=object, Request=object, Response=object, AppRunner=object, TCPSite=object
    )
    sys.modules["aiohttp"] = aiohttp_stub
    sys.modules["aiohttp.web"] = aiohttp_stub.web

if "babel" not in sys.modules:
    _TERR = {
        "US": "United States",
        "GB": "United Kingdom",
        "JP": "Japan",
        "KR": "South Korea",
        "TW": "Taiwan",
        "FR": "France",
        "CN": "China",
    }
    _LIKELY = {"en": "en_Latn_US", "ja": "ja_Jpan_JP", "ko": "ko_Kore_KR", "fr": "fr_Latn_FR", "zh": "zh_Hans_CN"}

    class _FakeLocale:
        def __init__(self, lang: str, territory: str | None = None) -> None:
            self.language = lang
            self.territory = territory
            self.territories = _TERR

        @classmethod
        def parse(cls, identifier: str) -> "_FakeLocale":
            parts = identifier.replace("-", "_").split("_")
            if parts[0] == "und" and len(parts) == 2:
                rev = {"US": "en", "GB": "en", "JP": "ja", "KR": "ko", "FR": "fr", "CN": "zh"}
                return cls(rev.get(parts[1].upper(), "en"), parts[1].upper())
            terr = parts[-1].upper() if len(parts) >= 2 and len(parts[-1]) == 2 else None
            return cls(parts[0].lower(), terr)

    babel_mod = types.ModuleType("babel")
    babel_mod.Locale = _FakeLocale
    babel_core = types.ModuleType("babel.core")
    babel_core.get_global = lambda key: _LIKELY if key == "likely_subtags" else {}
    babel_ld = types.ModuleType("babel.localedata")
    babel_ld.locale_identifiers = lambda: [
        "en", "en_US", "en_GB", "ja", "ja_JP", "ko", "ko_KR", "fr", "fr_FR", "zh_Hant_TW"
    ]
    sys.modules["babel"] = babel_mod
    sys.modules["babel.core"] = babel_core
    sys.modules["babel.localedata"] = babel_ld

if "fastapi" not in sys.modules:
    fa_mod = types.ModuleType("fastapi")
    fa_mod.Body = lambda **kw: None
    fa_mod.FastAPI = object
    fa_mod.HTTPException = Exception
    fa_mod.Query = lambda **kw: None
    fa_mod.Request = object
    fa_mod.Response = object
    fa_resp = types.ModuleType("fastapi.responses")
    fa_resp.FileResponse = object
    fa_resp.JSONResponse = object
    fa_resp.StreamingResponse = object
    fa_static = types.ModuleType("fastapi.staticfiles")
    fa_static.StaticFiles = object
    pyd_mod = types.ModuleType("pydantic")
    pyd_mod.BaseModel = object
    pyd_mod.Field = lambda *a, **kw: None
    sys.modules["fastapi"] = fa_mod
    sys.modules["fastapi.responses"] = fa_resp
    sys.modules["fastapi.staticfiles"] = fa_static
    sys.modules["pydantic"] = pyd_mod

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from movarr.bots import InteractiveBotHub  # noqa: E402
from movarr.classifiers import (  # noqa: E402
    AIDecisionRouter,
    GeminiClassifier,
    JevDecisionProvider,
    OpenAIDecisionsProvider,
    TMDBClient,
    _build_json_classification_prompt,
    _extract_json_object,
    _normalize_json_decision,
    build_category_choice_map,
    classify_item,
)
from movarr.core import (  # noqa: E402
    CategoryRule,
    Config,
    NotificationProviderRule,
    SecretStore,
    SettingsStore,
    StateStore,
    TmdbRule,
    find_sidecar_subtitles,
    is_country_or_locale_folder,
    is_effectively_empty_dir,
    mask_secret,
    resolve_country_folder,
    resolve_folder_to_country,
)
from movarr.classifiers.pipeline import title_similarity  # noqa: E402
from movarr.core.title_parser import (  # noqa: E402
    has_tv_pattern,
    is_adult_suspect,
    parse_titles,
    parse_year,
)
from movarr.integrations import (  # noqa: E402
    ArrClient,
    NotificationManager,
    TransmissionClient,
    map_to_service_path,
    write_plexmatch_if_needed,
)
from movarr.web.server import LogBroadcaster  # noqa: E402


def _make_cfg(td: str) -> Config:
    base = Path(td)
    return Config(
        torrent_dir=base / "Torrent",
        media_dir=base / "Media",
        db_file=base / "movarr.db",
        settings_file=base / "settings.json",
        move_backend="local",
        move_ssh_host="",
        move_ssh_user="",
        move_ssh_port=22,
        move_ssh_key="",
        remote_torrent_root="",
        remote_media_root="",
        discord_bot_token="",
        discord_channel_id=0,
        tmdb_api_key="x",
        tmdb_read_token="",
        tmdb_language="ko-KR",
        gemini_api_key="y",
        gemini_model="gemini-decision-1",
        transmission_url="",
        transmission_user="",
        transmission_pass="",
        plex_url="",
        plex_token="",
        plex_media_root="/mnt/Media",
        radarr_url="",
        radarr_api_key="",
        radarr_media_root="/media",
        sonarr_url="",
        sonarr_api_key="",
        sonarr_media_root="/media",
        web_ui_enabled=False,
        web_ui_host="127.0.0.1",
        web_ui_port=8787,
        web_ui_public_url="http://127.0.0.1:8787",
    )


