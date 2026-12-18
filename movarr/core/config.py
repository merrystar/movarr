"""Infrastructure config (.env) and runtime settings (settings.json) for Movarr."""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from .i18n import SUPPORTED_UI_LANGUAGES, normalize_ui_language
from typing import Any, Literal

log = logging.getLogger("movarr")

DEFAULT_IGNORE_NAMES_ORDER: tuple[str, ...] = (
    "Thumbs.db",
    ".DS_Store",
    "@eaDir",
    "#recycle",
    "@Recycle",
    "$RECYCLE.BIN",
    "System Volume Information",
    "lost+found",
    ".AppleDouble",
    "@Recently-Snapshot",
    "*_UNPACK_*",
    "*_FAILED_*",
)
DEFAULT_IGNORE_NAMES = set(DEFAULT_IGNORE_NAMES_ORDER)


def glob_to_regex(pattern: str) -> str:
    """Convert a safe glob pattern supporting only '*' and '?' wildcards (literal '[' / ']') to a regex string."""
    parts: list[str] = []
    for ch in pattern:
        if ch == "*":
            parts.append(".*")
        elif ch == "?":
            parts.append(".")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def normalize_ignore_names(raw: Any) -> list[str]:
    """Normalize ignore_names from either a list of strings or a legacy comma-separated string."""
    items: list[str] = []
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",") if x.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw if str(x).strip()]
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def matches_ignore_pattern(name: str, patterns: Iterable[str]) -> bool:
    """Match a filename/folder against ignore entries supporting exact names, '*'/'?' globs, and /regex/."""
    low = (name or "").lower()
    if not low:
        return False
    for raw in patterns:
        pat = str(raw or "").strip()
        if not pat:
            continue
        if len(pat) >= 2 and pat.startswith("/") and pat.endswith("/"):
            try:
                if re.search(pat[1:-1], name, re.IGNORECASE):
                    return True
            except re.error:
                continue
        elif "*" in pat or "?" in pat:
            if re.fullmatch(glob_to_regex(pat), name, re.IGNORECASE):
                return True
        elif low == pat.lower():
            return True
    return False


def format_ignore_names(names: set[str]) -> str:
    """Format ignore names keeping default items in canonical order followed by sorted custom items."""
    ordered = [n for n in DEFAULT_IGNORE_NAMES_ORDER if n in names]
    extras = sorted(n for n in names if n not in DEFAULT_IGNORE_NAMES)
    return ", ".join(ordered + extras)

DEFAULT_VIDEO_EXTENSIONS = [
    ".mkv", ".mp4", ".avi", ".wmv", ".m4v", ".mov", ".ts", ".m2ts", ".webm",
    ".mpg", ".mpeg", ".vob", ".flv", ".f4v", ".ogm", ".ogv", ".mts", ".asf", ".rm", ".rmvb",
]
DEFAULT_SUBTITLE_EXTENSIONS = [".srt", ".smi", ".ass", ".ssa", ".sub", ".idx", ".vtt"]

# Numeric setting bounds (shared by _merge_defaults and property getters)
SCAN_INTERVAL_MIN = 10
SCAN_INTERVAL_MAX = 86400
SCAN_INTERVAL_DEFAULT = 60

STABLE_SCANS_MIN = 0
STABLE_SCANS_MAX = 60
STABLE_SCANS_DEFAULT = 2

CONFIDENCE_MIN = 0.0
CONFIDENCE_MAX = 1.0
CONFIDENCE_DEFAULT = 0.80

AI_REQUEST_DELAY_MIN = 0.0
AI_REQUEST_DELAY_MAX = 60.0
AI_REQUEST_DELAY_DEFAULT = 0.5

AI_RETRY_DELAY_MIN = 0.0
AI_RETRY_DELAY_MAX = 300.0
AI_RETRY_DELAY_DEFAULT = 3.0

AI_MAX_RETRIES_MIN = 0
AI_MAX_RETRIES_MAX = 10
AI_MAX_RETRIES_DEFAULT = 2


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    """Safely parse and clamp an integer setting; fall back to default for non-finite/invalid values."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, int):
        return max(lo, min(hi, val))
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(f):
        return default
    if f >= hi:
        return hi
    if f <= lo:
        return lo
    return int(f)


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    """Safely parse and clamp a float setting; fall back to default for non-finite/invalid values."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, int):
        if val >= hi:
            return float(hi)
        if val <= lo:
            return float(lo)
        return float(val)
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(f):
        return default
    return max(lo, min(hi, f))


def generate_category_id() -> str:
    """Generate a short immutable GUID for internal category references."""
    return uuid.uuid4().hex[:8]


def normalize_country_codes(raw: Any) -> list[str]:
    """Normalize country names or ISO alpha-2 codes into unique uppercase ISO codes (e.g. ['US', 'GB'])."""
    if not raw:
        return []
    items = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, (list, tuple, set)) else []
    from .parser import resolve_folder_to_country

    out: list[str] = []
    seen: set[str] = set()
    for entry in items:
        s = str(entry or "").strip()
        if not s:
            continue
        code = s.upper() if (len(s) == 2 and s.isalpha()) else (resolve_folder_to_country(s, "iso_code") or s.upper())
        if code and code not in seen:
            seen.add(code)
            out.append(code)
    return out


@dataclass
class TmdbRule:
    enabled: bool = False
    media_type: str = "any"  # "any" | "movie" | "tv"
    include_genres: list[str] = field(default_factory=list)
    exclude_genres: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    adult: str = "exclude"  # "exclude" | "any" | "only"

    @classmethod
    def from_preset(cls, preset: str) -> "TmdbRule":
        p = preset.strip().lower()
        if p == "movie":
            return cls(enabled=True, media_type="movie", adult="exclude")
        if p == "tv_live":
            return cls(enabled=True, media_type="tv", exclude_genres=["Animation"], adult="exclude")
        if p == "tv_anime":
            return cls(enabled=True, media_type="tv", include_genres=["Animation"], adult="exclude")
        if p == "adult":
            return cls(enabled=True, media_type="any", adult="only")
        return cls(enabled=False)

    @classmethod
    def from_any(cls, raw: Any) -> "TmdbRule":
        from ..classifiers.base import normalize_genre_list

        if isinstance(raw, cls):
            return raw
        if isinstance(raw, str):
            return cls.from_preset(raw)
        if not isinstance(raw, dict):
            return cls(enabled=False)
        mtype = str(raw.get("media_type", "any")).strip().lower()
        if mtype not in ("any", "movie", "tv"):
            mtype = "any"
        adult_mode = str(raw.get("adult", "exclude")).strip().lower()
        if adult_mode not in ("exclude", "any", "only"):
            adult_mode = "exclude"

        return cls(
            enabled=bool(raw.get("enabled", False)),
            media_type=mtype,
            include_genres=normalize_genre_list(raw.get("include_genres")),
            exclude_genres=normalize_genre_list(raw.get("exclude_genres")),
            countries=normalize_country_codes(raw.get("countries")),
            adult=adult_mode,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "media_type": self.media_type,
            "include_genres": list(self.include_genres),
            "exclude_genres": list(self.exclude_genres),
            "countries": list(self.countries),
            "adult": self.adult,
        }

    def specificity(self) -> int:
        score = 0
        if self.media_type != "any":
            score += 1
        if self.adult == "only":
            score += 2
        score += len(self.include_genres) * 2
        score += len(self.exclude_genres)
        score += len(self.countries) * 2
        return score

    def matches(
        self,
        media_type: str,
        genres: list[str] | list[int],
        country_english: str | list[str] | None,
        is_adult: bool,
    ) -> bool:
        from ..classifiers.base import expand_genre_tokens, normalize_genre_name

        if not self.enabled:
            return False
        if self.adult == "exclude" and is_adult:
            return False
        if self.adult == "only" and not is_adult:
            return False
        if self.media_type != "any" and self.media_type != media_type:
            return False
        # Expand compound item genres (e.g. "Sci-Fi & Fantasy" -> {"sci-fi & fantasy", "science fiction", "fantasy"})
        gset = expand_genre_tokens(genres)
        if self.include_genres:
            inc = [normalize_genre_name(g).lower() for g in self.include_genres if normalize_genre_name(g)]
            if inc and not any(g in gset for g in inc):
                return False
        if self.exclude_genres:
            exc = [normalize_genre_name(g).lower() for g in self.exclude_genres if normalize_genre_name(g)]
            if exc and any(g in gset for g in exc):
                return False
        if self.countries:
            allowed = set(normalize_country_codes(self.countries))
            item_codes = set(normalize_country_codes(country_english))
            if not item_codes or not (item_codes & allowed):
                return False
        return True


@dataclass
class JobScheduleRule:
    enabled: bool = False
    cron: str = "0 3 * * *"
    notify_policy: Literal["on_changes_or_error", "always", "on_error", "never"] = "on_changes_or_error"
    options: dict[str, bool] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Any) -> "JobScheduleRule":
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, dict):
            return cls()
        cron_str = str(raw.get("cron") or "0 3 * * *").strip() or "0 3 * * *"
        policy_raw = str(raw.get("notify_policy") or "on_changes_or_error").strip().lower()
        policy: Literal["on_changes_or_error", "always", "on_error", "never"] = (
            policy_raw if policy_raw in ("on_changes_or_error", "always", "on_error", "never") else "on_changes_or_error"  # type: ignore[assignment]
        )
        raw_opts = raw.get("options") if isinstance(raw.get("options"), dict) else {}
        opts = {str(k): bool(v) for k, v in raw_opts.items() if str(k).strip()}
        return cls(
            enabled=bool(raw.get("enabled", False)),
            cron=cron_str,
            notify_policy=policy,
            options=opts,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "cron": self.cron,
            "notify_policy": self.notify_policy,
            "options": dict(self.options),
        }


COUNTRY_FORMAT_TO_TOKEN: dict[str, str] = {
    "english_name": "{country}",
    "localized_name": "{country_local}",
    "iso_code": "{country_code}",
    "locale_code": "{locale}",
    "domestic_foreign": "{region}",
}


def has_dot_path_segments(path_str: str) -> bool:
    """Return True if a folder template contains '.' or '..' traversal segments."""
    for seg in str(path_str or "").replace("\\", "/").split("/"):
        if seg.strip() in (".", ".."):
            return True
    return False


def sanitize_folder_template(path_str: str) -> str:
    """Strip '.' and '..' path traversal segments from a destination folder template."""
    raw = str(path_str or "").strip().replace("\\", "/")
    leading_slash = raw.startswith("/")
    parts = [p.strip() for p in raw.split("/") if p.strip() and p.strip() not in (".", "..")]
    joined = "/".join(parts)
    return f"/{joined}" if leading_slash and joined else joined


@dataclass
class CategoryRule:
    id: str
    name: str
    emoji: str
    folder: str
    tmdb_rule: TmdbRule = field(default_factory=TmdbRule)
    country_folder_format: str = "none"  # "none" | "english_name" | "locale_code"
    write_plexmatch: bool = False
    wrap_single_files: bool = False
    folder_mode: str = "keep"  # "keep" | "rename" | "wrap"
    title_folder_template: str = "{title} ({year})"
    plex_sync_subfolders: bool = False
    arr_type: str = "none"  # "radarr" | "sonarr" | "none"
    arr_countries: list[str] = field(default_factory=list)
    auto_move: bool = True
    ai_criteria: str = ""

    @property
    def label(self) -> str:
        """Backward-compatible alias for name."""
        return self.name

    @property
    def rename_title_folder(self) -> bool:
        """Backward-compatible alias: True when either single-file wrapping or folder rename/wrap is enabled."""
        return self.wrap_single_files or self.folder_mode != "keep"

    @rename_title_folder.setter
    def rename_title_folder(self, value: bool) -> None:
        enabled = bool(value)
        self.wrap_single_files = enabled
        self.folder_mode = "rename" if enabled else "keep"

    @property
    def uses_title_folder(self) -> bool:
        """True when title_folder_template is active for single files or folders."""
        return self.wrap_single_files or self.folder_mode in ("rename", "wrap")

    @property
    def has_path_tokens(self) -> bool:
        """True when folder template contains dynamic tokens such as {country} or {year}."""
        return "{" in self.folder and "}" in self.folder

    @property
    def base_folder(self) -> str:
        """Static folder prefix before the first dynamic token segment (e.g. 'Movies/{country}' -> 'Movies')."""
        parts = [p for p in self.folder.replace("\\", "/").strip("/").split("/") if p]
        static_parts: list[str] = []
        for part in parts:
            if "{" in part and "}" in part:
                break
            static_parts.append(part)
        return "/".join(static_parts)

    @property
    def subfolder_depth(self) -> int:
        """Number of dynamic path segments below base_folder."""
        parts = [p for p in self.folder.replace("\\", "/").strip("/").split("/") if p]
        base_parts = [p for p in self.base_folder.split("/") if p]
        return max(0, len(parts) - len(base_parts))

    @property
    def use_country_folder(self) -> bool:
        """True when this category uses dynamic subfolder tokens (or legacy country_folder_format)."""
        return self.has_path_tokens or self.country_folder_format in COUNTRY_FORMAT_TO_TOKEN

    @property
    def is_adult_category(self) -> bool:
        return self.tmdb_rule.enabled and self.tmdb_rule.adult == "only"

    def resolve_rel_folder(self, media_dir: Path) -> str:
        """Resolve an absolute or relative target folder into a relative path under media_dir when possible."""
        raw = sanitize_folder_template(self.folder)
        if raw.startswith("/"):
            try:
                return Path(raw).relative_to(media_dir).as_posix().strip("/")
            except ValueError:
                return raw.strip("/")
        return raw.strip("/\\")

    @classmethod
    def from_dict(cls, d: dict[str, Any], default_country_format: str = "english_name") -> "CategoryRule":
        cid = str(d.get("id", "")).strip() or generate_category_id()
        cname = str(d.get("name") or d.get("label") or cid).strip()
        valid_fmts = tuple(COUNTRY_FORMAT_TO_TOKEN.keys())
        raw_fmt = str(d.get("country_folder_format", "")).strip().lower()
        if raw_fmt in ("none",) + valid_fmts:
            country_fmt = raw_fmt
        elif bool(d.get("use_country_folder", False)):
            country_fmt = default_country_format if default_country_format in valid_fmts else "english_name"
        else:
            country_fmt = "none"

        raw_folder = sanitize_folder_template(str(d.get("folder") or cname).strip()) or cname
        # Auto-migrate legacy folder + country_folder_format into unified Destination Path template
        if "{" not in raw_folder and country_fmt in COUNTRY_FORMAT_TO_TOKEN:
            tok = COUNTRY_FORMAT_TO_TOKEN[country_fmt]
            raw_folder = f"{raw_folder.rstrip('/')}/{tok}"
            country_fmt = "none"

        # Migrate legacy single boolean `rename_title_folder` into `wrap_single_files` + `folder_mode`
        legacy_rename = bool(d.get("rename_title_folder", False))
        if "wrap_single_files" in d:
            wrap_single = bool(d.get("wrap_single_files", False))
        else:
            wrap_single = legacy_rename
        raw_folder_mode = str(d.get("folder_mode") or "").strip().lower()
        if raw_folder_mode in ("keep", "rename", "wrap"):
            folder_mode = raw_folder_mode
        else:
            folder_mode = "rename" if legacy_rename else "keep"

        return cls(
            id=cid,
            name=cname,
            emoji=str(d.get("emoji") or "📁").strip(),
            folder=raw_folder,
            tmdb_rule=TmdbRule.from_any(d.get("tmdb_rule")),
            country_folder_format=country_fmt,
            write_plexmatch=bool(d.get("write_plexmatch", False)),
            wrap_single_files=wrap_single,
            folder_mode=folder_mode,
            title_folder_template=str(d.get("title_folder_template") or "{title} ({year})").strip() or "{title} ({year})",
            plex_sync_subfolders=bool(d.get("plex_sync_subfolders", False)),
            arr_type=str(d.get("arr_type", "none")).strip().lower(),
            arr_countries=normalize_country_codes(d.get("arr_countries")),
            auto_move=bool(d.get("auto_move", True)),
            ai_criteria=str(d.get("ai_criteria", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "emoji": self.emoji,
            "folder": self.folder,
            "tmdb_rule": self.tmdb_rule.to_dict(),
            "country_folder_format": self.country_folder_format,
            "use_country_folder": self.use_country_folder,
            "write_plexmatch": self.write_plexmatch,
            "wrap_single_files": self.wrap_single_files,
            "folder_mode": self.folder_mode,
            "rename_title_folder": self.rename_title_folder,
            "title_folder_template": self.title_folder_template,
            "plex_sync_subfolders": self.plex_sync_subfolders,
            "arr_type": self.arr_type,
            "arr_countries": list(self.arr_countries),
            "auto_move": self.auto_move,
            "ai_criteria": self.ai_criteria,
        }


from .title_parser import DEFAULT_ADULT_KEYWORDS
from .title_parsers import list_title_parser_options

DEFAULT_ADULT_AI_CRITERIA = (
    "Explicit adult pornography, hentai, JAV, eroge, or 3D adult animation. "
    "Do NOT mark regular TV anime or R-rated movies as adult merely because of tags like 'Uncensored'."
)

DEFAULT_AI_PROMPT_TEMPLATE = (
    "You are a media library classifier. Classify the media item into one of the configured categories.\n"
    "Respond ONLY with a single JSON object with keys:\n"
    '{"category": "<exact category name or Unknown>", "confidence": 0.0-1.0, '
    '"country": "<exact country choice>", "reason": "<short reason>"}\n\n'
    "Categories:\n{categories}\n\n"
    "Countries:\n{countries}"
)


NOTIFICATION_TYPES = (
    "bark",
    "discord_webhook",
    "telegram",
    "ntfy",
    "gotify",
    "pushover",
    "slack",
)


@dataclass
class NotificationProviderRule:
    id: str
    type: str
    name: str
    enabled: bool = True
    notify_on_auto_move: bool = True
    notify_on_pending: bool = True
    notify_on_error: bool = True
    config: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "NotificationProviderRule":
        pid = str(d.get("id", "")).strip() or generate_category_id()
        ptype = str(d.get("type", "bark")).strip().lower()
        if ptype not in NOTIFICATION_TYPES:
            ptype = "bark"
        raw_cfg = d.get("config") if isinstance(d.get("config"), dict) else {}
        clean_cfg = {str(k): (v if isinstance(v, (int, bool)) else str(v or "").strip()) for k, v in raw_cfg.items()}
        return cls(
            id=pid,
            type=ptype,
            name=str(d.get("name") or ptype).strip(),
            enabled=bool(d.get("enabled", True)),
            notify_on_auto_move=bool(d.get("notify_on_auto_move", True)),
            notify_on_pending=bool(d.get("notify_on_pending", True)),
            notify_on_error=bool(d.get("notify_on_error", True)),
            config=clean_cfg,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "enabled": self.enabled,
            "notify_on_auto_move": self.notify_on_auto_move,
            "notify_on_pending": self.notify_on_pending,
            "notify_on_error": self.notify_on_error,
            "config": dict(self.config),
        }


@dataclass
class AIProviderEntry:
    id: str
    provider: str = "jev"  # "jev" | "openai_decisions" | "gemini_decisions" | "openai_compatible" | "anthropic"
    enabled: bool = True
    model: str = ""
    base_url: str = ""
    prompt_template: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AIProviderEntry":
        pid = str(d.get("id", "")).strip() or generate_category_id()
        prov = str(d.get("provider", "jev")).strip().lower()
        allowed = ("jev", "openai_decisions", "gemini_decisions", "openai_compatible", "anthropic")
        if prov not in allowed:
            prov = "jev"
        tpl = str(d.get("prompt_template", "")).strip() or DEFAULT_AI_PROMPT_TEMPLATE
        return cls(
            id=pid,
            provider=prov,
            enabled=bool(d.get("enabled", True)),
            model=str(d.get("model", "")).strip(),
            base_url=str(d.get("base_url", "")).strip(),
            prompt_template=tpl,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "enabled": self.enabled,
            "model": self.model,
            "base_url": self.base_url,
            "prompt_template": self.prompt_template,
        }


def default_settings_dict() -> dict[str, Any]:
    return {
        "version": 2,
        "configured": False,
        "general": {
            "torrent_dir": "",
            "media_dir": "",
            "web_ui_public_url": "",
            "move_backend": "",
            "ignore_names": [],
            "ui_language": "en",
            "home_country": "United States",
            "tmdb_enabled": True,
            "imdb_enabled": False,
            "metadata_provider_order": "tmdb_first",  # "tmdb_first" | "imdb_first"
            "primary_downloader": "transmission",  # "transmission" | "qbittorrent"
            "tmdb_language": "",
            "country_format": "english_name",  # "english_name" | "localized_name" | "iso_code" | "locale_code" | "domestic_foreign"
            "tmdb_auto_confidence": 0.80,
            "imdb_auto_confidence": 0.80,
            "scan_interval_sec": 60,
            "stable_scans_required": 2,
            "allow_unknown_token_fallback": True,
            "title_parser": "builtin",
            "title_parsers": ["builtin"],
            "custom_title_parser": "",
        },
        "integrations": {
            "plex": {"enabled": True, "url": "", "tv_sync_enabled": False, "tv_sync_mappings": []},
            "radarr": {"enabled": True, "url": "", "auto_register_enabled": True, "rules": []},
            "sonarr": {"enabled": True, "url": "", "auto_register_enabled": True, "rules": []},
            "transmission": {"enabled": True, "url": "", "restrict_to_inbox": False, "inbox_root": ""},
            "qbittorrent": {"enabled": False, "url": "", "restrict_to_inbox": False, "inbox_root": ""},
        },
        "ai": {
            "enabled": True,
            "auto_confidence": 0.80,
            "request_delay_sec": 0.5,
            "retry_delay_sec": 3.0,
            "max_retries": 2,
            "providers": [
                {
                    "id": "ai000001",
                    "provider": "jev",
                    "enabled": True,
                    "model": "",
                    "base_url": "",
                    "prompt_template": DEFAULT_AI_PROMPT_TEMPLATE,
                }
            ],
        },
        "adult_guard": {
            "enabled": True,
            "skip_external_apis": True,
            "auto_move": False,
            "target_category": "c0000004",
            "keywords": list(DEFAULT_ADULT_KEYWORDS),
        },
        "interactive_bots": {
            "discord": {
                "enabled": True,
                "channel_id": "",
            },
            "telegram": {
                "enabled": False,
                "chat_id": "",
            },
            "slack": {
                "enabled": False,
                "channel_id": "",
            },
            "ntfy": {
                "enabled": False,
                "server_url": "https://ntfy.sh",
                "topic": "",
            },
        },
        "notifications": {
            "providers": [],
        },
        "job_schedules": {},
        "extensions": {
            "video": list(DEFAULT_VIDEO_EXTENSIONS),
            "subtitle": list(DEFAULT_SUBTITLE_EXTENSIONS),
        },
        "categories": [
            {
                "id": "c0000001",
                "name": "Movies",
                "emoji": "🎬",
                "folder": "Movies",
                "tmdb_rule": TmdbRule.from_preset("movie").to_dict(),
                "country_folder_format": "english_name",
                "use_country_folder": True,
                "write_plexmatch": True,
                "plex_sync_subfolders": False,
                "arr_type": "none",
                "arr_countries": [],
                "auto_move": True,
                "ai_criteria": "Live-action films OR standalone animated feature films (theatrical anime movies).",
            },
            {
                "id": "c0000002",
                "name": "TV Shows",
                "emoji": "📺",
                "folder": "TV Shows",
                "tmdb_rule": TmdbRule.from_preset("tv_live").to_dict(),
                "country_folder_format": "english_name",
                "use_country_folder": True,
                "write_plexmatch": True,
                "plex_sync_subfolders": True,
                "arr_type": "none",
                "arr_countries": [],
                "auto_move": True,
                "ai_criteria": "Live-action TV series, dramas, reality/variety shows, or documentaries.",
            },
            {
                "id": "c0000003",
                "name": "Animations",
                "emoji": "✨",
                "folder": "Animations",
                "tmdb_rule": TmdbRule.from_preset("tv_anime").to_dict(),
                "country_folder_format": "english_name",
                "use_country_folder": True,
                "write_plexmatch": True,
                "plex_sync_subfolders": True,
                "arr_type": "none",
                "arr_countries": [],
                "auto_move": True,
                "ai_criteria": "Regular TV anime series, multi-episode anime, or anime OVAs (NOT standalone theatrical movies, NOT explicit hentai).",
            },
            {
                "id": "c0000004",
                "name": "Others",
                "emoji": "📦",
                "folder": "Others",
                "tmdb_rule": TmdbRule.from_preset("none").to_dict(),
                "country_folder_format": "none",
                "use_country_folder": False,
                "write_plexmatch": False,
                "plex_sync_subfolders": False,
                "arr_type": "none",
                "arr_countries": [],
                "auto_move": False,
                "ai_criteria": "Concerts, music specials, live performances, sports, or miscellaneous videos.",
            },
        ],
    }


class SettingsStore:
    """Loads, validates, hot-reloads, and persists settings.json."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = default_settings_dict()
        self._mtime_ns: int | None = None
        self.load_or_init()

    def load_or_init(self) -> None:
        if not self.path.is_file():
            self.data = default_settings_dict()
            try:
                self.save()
            except OSError as exc:
                log.warning("Could not write initial settings file %s: %s", self.path, exc)
            return
        try:
            st = self.path.stat()
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.data = self._merge_defaults(raw)
                self._mtime_ns = st.st_mtime_ns
        except Exception as exc:
            log.warning("Failed to load settings %s: %s", self.path, exc)

    @staticmethod
    def _merge_defaults(raw: dict[str, Any]) -> dict[str, Any]:
        base = default_settings_dict()
        merged = dict(base)
        merged["version"] = int(raw.get("version", base["version"]))
        merged["configured"] = bool(raw.get("configured", False))
        for sec in ("general", "ai", "adult_guard", "notifications", "extensions"):
            if isinstance(raw.get(sec), dict):
                merged[sec] = {**base[sec], **raw[sec]}
        raw_int = raw.get("integrations") if isinstance(raw.get("integrations"), dict) else {}
        int_merged: dict[str, dict[str, Any]] = {}
        for ikey, idef in base["integrations"].items():
            raw_i = raw_int.get(ikey)
            int_merged[ikey] = {**idef, **raw_i} if isinstance(raw_i, dict) else dict(idef)
        # Migrate legacy flat integrations.transmission_url
        if raw_int.get("transmission_url") and not int_merged["transmission"].get("url"):
            int_merged["transmission"]["url"] = str(raw_int["transmission_url"]).strip()
        merged["integrations"] = int_merged
        if isinstance(raw.get("interactive_bots"), dict):
            ib_base = base["interactive_bots"]
            ib_merged: dict[str, Any] = {}
            for bkey, bdef in ib_base.items():
                raw_b = raw["interactive_bots"].get(bkey)
                ib_merged[bkey] = {**bdef, **raw_b} if isinstance(raw_b, dict) else dict(bdef)
            merged["interactive_bots"] = ib_merged
        raw_provs = merged["notifications"].get("providers")
        if isinstance(raw_provs, list):
            seen_pids: set[str] = set()
            norm_provs: list[dict[str, Any]] = []
            for p in raw_provs:
                if not isinstance(p, dict):
                    continue
                rule = NotificationProviderRule.from_dict(p)
                while rule.id in seen_pids:
                    rule.id = generate_category_id()
                seen_pids.add(rule.id)
                norm_provs.append(rule.to_dict())
            merged["notifications"] = {"providers": norm_provs}
        else:
            merged["notifications"] = {"providers": []}
        # Migrate legacy general.gemini_auto_confidence -> ai.auto_confidence
        if (
            isinstance(raw.get("general"), dict)
            and "gemini_auto_confidence" in raw["general"]
            and not (isinstance(raw.get("ai"), dict) and "auto_confidence" in raw["ai"])
        ):
            merged["ai"]["auto_confidence"] = _clamp_float(
                raw["general"]["gemini_auto_confidence"],
                CONFIDENCE_DEFAULT,
                CONFIDENCE_MIN,
                CONFIDENCE_MAX,
            )
        merged["general"].pop("gemini_auto_confidence", None)

        # Normalize and clamp numeric settings on load/save
        gen = merged["general"]
        gen["ignore_names"] = normalize_ignore_names(gen.get("ignore_names"))
        gen["scan_interval_sec"] = _clamp_int(
            gen.get("scan_interval_sec"), SCAN_INTERVAL_DEFAULT, SCAN_INTERVAL_MIN, SCAN_INTERVAL_MAX
        )
        gen["stable_scans_required"] = _clamp_int(
            gen.get("stable_scans_required"), STABLE_SCANS_DEFAULT, STABLE_SCANS_MIN, STABLE_SCANS_MAX
        )
        gen["tmdb_auto_confidence"] = _clamp_float(
            gen.get("tmdb_auto_confidence"), CONFIDENCE_DEFAULT, CONFIDENCE_MIN, CONFIDENCE_MAX
        )
        gen["imdb_auto_confidence"] = _clamp_float(
            gen.get("imdb_auto_confidence"), CONFIDENCE_DEFAULT, CONFIDENCE_MIN, CONFIDENCE_MAX
        )
        ai_sec = merged["ai"]
        ai_sec["auto_confidence"] = _clamp_float(
            ai_sec.get("auto_confidence"), CONFIDENCE_DEFAULT, CONFIDENCE_MIN, CONFIDENCE_MAX
        )
        ai_sec["request_delay_sec"] = _clamp_float(
            ai_sec.get("request_delay_sec"), AI_REQUEST_DELAY_DEFAULT, AI_REQUEST_DELAY_MIN, AI_REQUEST_DELAY_MAX
        )
        ai_sec["retry_delay_sec"] = _clamp_float(
            ai_sec.get("retry_delay_sec"), AI_RETRY_DELAY_DEFAULT, AI_RETRY_DELAY_MIN, AI_RETRY_DELAY_MAX
        )
        ai_sec["max_retries"] = _clamp_int(
            ai_sec.get("max_retries"), AI_MAX_RETRIES_DEFAULT, AI_MAX_RETRIES_MIN, AI_MAX_RETRIES_MAX
        )

        # Migrate legacy single ai.provider -> ai.providers list
        raw_ai = raw.get("ai") if isinstance(raw.get("ai"), dict) else {}
        if str(raw_ai.get("provider", "")).strip().lower() == "none":
            merged["ai"]["enabled"] = False
        if isinstance(raw_ai.get("providers"), list) and raw_ai["providers"]:
            seen_aids: set[str] = set()
            norm_provs: list[dict[str, Any]] = []
            for p in raw_ai["providers"]:
                if not isinstance(p, dict):
                    continue
                entry = AIProviderEntry.from_dict(p)
                while entry.id in seen_aids:
                    entry.id = generate_category_id()
                seen_aids.add(entry.id)
                norm_provs.append(entry.to_dict())
            if norm_provs:
                merged["ai"]["providers"] = norm_provs
        elif raw_ai.get("provider"):
            legacy_prov = str(raw_ai.get("provider", "jev")).strip().lower()
            entry = AIProviderEntry.from_dict({
                "id": "ai000001",
                "provider": "jev" if legacy_prov == "none" else legacy_prov,
                "enabled": True,
                "model": raw_ai.get("model", ""),
                "base_url": raw_ai.get("base_url", ""),
                "prompt_template": raw_ai.get("prompt_template", DEFAULT_AI_PROMPT_TEMPLATE),
            })
            merged["ai"]["providers"] = [entry.to_dict()]
        for legacy_k in ("provider", "model", "base_url", "prompt_template"):
            merged["ai"].pop(legacy_k, None)

        legacy_country_fmt = str(merged["general"].get("country_format", "english_name")).strip().lower()
        if isinstance(raw.get("categories"), list) and raw["categories"]:
            cats: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for c in raw["categories"]:
                if not isinstance(c, dict):
                    continue
                if not (str(c.get("name", "")).strip() or str(c.get("label", "")).strip() or str(c.get("id", "")).strip()):
                    continue
                rule = CategoryRule.from_dict(c, default_country_format=legacy_country_fmt)
                while rule.id in seen_ids:
                    rule.id = generate_category_id()
                seen_ids.add(rule.id)
                cats.append(rule.to_dict())
            if cats:
                merged["categories"] = cats

        # Normalize job_schedules map
        raw_scheds = raw.get("job_schedules") if isinstance(raw.get("job_schedules"), dict) else {}
        norm_scheds: dict[str, dict[str, Any]] = {}
        for jid, jraw in raw_scheds.items():
            key = str(jid or "").strip()
            if key and isinstance(jraw, dict):
                norm_scheds[key] = JobScheduleRule.from_dict(jraw).to_dict()
        merged["job_schedules"] = norm_scheds

        # Normalize title_parsers ordered pipeline (auto-migrate from legacy single title_parser)
        valid_tp = {"builtin", "guessit", "aniparse", "anitopy", "ptt", "ptn", "custom"}
        raw_gen = raw.get("general") if isinstance(raw.get("general"), dict) else {}
        raw_tp_list = raw_gen.get("title_parsers")
        norm_tps: list[str] = []
        if isinstance(raw_tp_list, list):
            for entry in raw_tp_list:
                pid = str(entry or "").strip().lower()
                if pid in valid_tp and pid not in norm_tps:
                    norm_tps.append(pid)
        if not norm_tps:
            legacy_tp = str(merged["general"].get("title_parser", "builtin")).strip().lower()
            norm_tps = [legacy_tp if legacy_tp in valid_tp else "builtin"]
        merged["general"]["title_parsers"] = norm_tps
        merged["general"]["title_parser"] = norm_tps[0]

        # Normalize adult_guard.target_category if it points to a category name instead of id
        target = str(merged["adult_guard"].get("target_category", "")).strip()
        if target:
            by_id = {c["id"]: c["id"] for c in merged["categories"]}
            by_name = {c["name"].lower(): c["id"] for c in merged["categories"]}
            if target not in by_id and target.lower() in by_name:
                merged["adult_guard"]["target_category"] = by_name[target.lower()]

        # Migrate legacy 're:<expr>' adult keywords to standard '/<expr>/' regex literals
        raw_adult_kws = merged["adult_guard"].get("keywords")
        if isinstance(raw_adult_kws, list):
            migrated_kws: list[str] = []
            for item in raw_adult_kws:
                s = str(item).strip()
                if not s:
                    continue
                if s.lower().startswith("re:") and len(s) > 3:
                    expr = s[3:].strip()
                    if expr:
                        migrated_kws.append(f"/{expr}/")
                else:
                    migrated_kws.append(s)
            merged["adult_guard"]["keywords"] = migrated_kws

        # Ensure Plex TV sync and Radarr/Sonarr rule containers exist
        plex_sec = merged["integrations"].setdefault("plex", {})
        if not isinstance(plex_sec.get("tv_sync_mappings"), list):
            plex_sec["tv_sync_mappings"] = []
        if "tv_sync_enabled" not in (raw_int.get("plex") or {}):
            plex_sec["tv_sync_enabled"] = bool(plex_sec["tv_sync_mappings"])

        for arr_key in ("radarr", "sonarr"):
            arr_sec = merged["integrations"].setdefault(arr_key, {})
            if "rules" not in (raw_int.get(arr_key) or {}):
                legacy_rules = [
                    {"category_id": c["id"], "countries": list(c.get("arr_countries") or [])}
                    for c in merged["categories"]
                    if str(c.get("arr_type", "")).lower() == arr_key
                ]
                arr_sec["rules"] = legacy_rules
            elif not isinstance(arr_sec.get("rules"), list):
                arr_sec["rules"] = []
            else:
                arr_sec["rules"] = [
                    {**r, "countries": normalize_country_codes(r.get("countries"))}
                    for r in arr_sec["rules"]
                    if isinstance(r, dict)
                ]
            if "auto_register_enabled" not in (raw_int.get(arr_key) or {}):
                arr_sec["auto_register_enabled"] = bool(arr_sec["rules"])
        return merged

    def reload_if_changed(self) -> None:
        if not self.path.is_file():
            return
        try:
            mt = self.path.stat().st_mtime_ns
        except OSError:
            return
        if mt != self._mtime_ns:
            self.load_or_init()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
        try:
            self._mtime_ns = self.path.stat().st_mtime_ns
        except OSError:
            self._mtime_ns = None

    def update(self, new_payload: dict[str, Any]) -> dict[str, Any]:
        merged = self._merge_defaults(new_payload)
        merged["configured"] = True
        self.data = merged
        self.save()
        return self.data

    def integration_enabled(self, name: str) -> bool:
        return bool(self.data.get("integrations", {}).get(name, {}).get("enabled", True))

    def apply_runtime_overrides(self, cfg: "Config") -> None:
        """Apply WebUI path and URL overrides and keep category folders relative to media_dir."""
        gen = self.data.get("general", {})
        tdir = str(gen.get("torrent_dir", "")).strip()
        if tdir:
            cfg.torrent_dir = Path(tdir)
        mdir = str(gen.get("media_dir", "")).strip()
        if mdir:
            cfg.media_dir = Path(mdir)
        pub_url = str(gen.get("web_ui_public_url", "")).strip().rstrip("/")
        if pub_url:
            cfg.web_ui_public_url = pub_url
        parsed_ign = set(normalize_ignore_names(gen.get("ignore_names")))
        env_extra_ign = {x.strip() for x in os.environ.get("IGNORE_NAMES", "").split(",") if x.strip()}
        if parsed_ign:
            cfg.ignore_names = DEFAULT_IGNORE_NAMES | parsed_ign
        else:
            cfg.ignore_names = DEFAULT_IGNORE_NAMES | env_extra_ign
        tlang = str(gen.get("tmdb_language", "")).strip()
        if tlang:
            cfg.tmdb_language = tlang
        mb = str(gen.get("move_backend", "")).strip().lower()
        if mb in ("local", "symlink", "ssh_linux", "ssh_windows"):
            cfg.move_backend = mb
        ints = self.data.get("integrations", {})
        env_defaults: dict[str, str] | None = getattr(cfg, "_env_integration_defaults", None)
        if env_defaults is None:
            env_defaults = {
                "plex_url": cfg.plex_url,
                "radarr_url": cfg.radarr_url,
                "sonarr_url": cfg.sonarr_url,
                "transmission_url": cfg.transmission_url,
                "qbittorrent_url": cfg.qbittorrent_url,
                "transmission_inbox_root": cfg.transmission_inbox_root,
                "qbittorrent_inbox_root": cfg.qbittorrent_inbox_root,
            }
            setattr(cfg, "_env_integration_defaults", env_defaults)
        for name, attr in (
            ("plex", "plex_url"),
            ("radarr", "radarr_url"),
            ("sonarr", "sonarr_url"),
            ("transmission", "transmission_url"),
            ("qbittorrent", "qbittorrent_url"),
        ):
            url_val = str(ints.get(name, {}).get("url", "")).strip()
            setattr(cfg, attr, url_val if url_val else env_defaults.get(attr, ""))
        for name, attr in (
            ("transmission", "transmission_inbox_root"),
            ("qbittorrent", "qbittorrent_inbox_root"),
        ):
            ir_val = str(ints.get(name, {}).get("inbox_root", "")).strip()
            setattr(cfg, attr, ir_val if ir_val else env_defaults.get(attr, ""))
        # Normalize absolute category folders under media_dir back to clean relative subfolders
        changed = False
        for c in self.data.get("categories", []):
            folder = str(c.get("folder", "")).strip()
            if folder.startswith("/"):
                try:
                    rel = Path(folder).relative_to(cfg.media_dir).as_posix().strip("/")
                    if rel:
                        c["folder"] = rel
                        changed = True
                except ValueError:
                    pass
        if changed and self.path.is_file():
            try:
                self.save()
            except OSError:
                pass

    def effective_settings_payload(self, cfg: "Config") -> dict[str, Any]:
        """Return settings populated with active env values for non-secret path/URL/ID fields."""
        payload = json.loads(json.dumps(self.data))
        if not str(payload["general"].get("torrent_dir", "")).strip():
            payload["general"]["torrent_dir"] = str(cfg.torrent_dir)
        if not str(payload["general"].get("media_dir", "")).strip():
            payload["general"]["media_dir"] = str(cfg.media_dir)
        if not str(payload["general"].get("web_ui_public_url", "")).strip():
            payload["general"]["web_ui_public_url"] = cfg.web_ui_public_url
        if not str(payload["general"].get("move_backend", "")).strip():
            payload["general"]["move_backend"] = cfg.move_backend
        if not payload["general"].get("ignore_names"):
            env_ign_list = sorted(x.strip() for x in os.environ.get("IGNORE_NAMES", "").split(",") if x.strip())
            if env_ign_list:
                payload["general"]["ignore_names"] = env_ign_list
        if not str(payload["general"].get("tmdb_language", "")).strip():
            payload["general"]["tmdb_language"] = cfg.tmdb_language
        dc = payload.setdefault("interactive_bots", {}).setdefault("discord", {"enabled": True, "channel_id": ""})
        if not str(dc.get("channel_id", "")).strip() and cfg.discord_channel_id:
            dc["channel_id"] = str(cfg.discord_channel_id)
        ints = payload.setdefault("integrations", {})
        for name, cfg_val in (
            ("plex", cfg.plex_url),
            ("radarr", cfg.radarr_url),
            ("sonarr", cfg.sonarr_url),
            ("transmission", cfg.transmission_url),
            ("qbittorrent", cfg.qbittorrent_url),
        ):
            sec = ints.setdefault(name, {"enabled": name != "qbittorrent", "url": ""})
            if not str(sec.get("url", "")).strip() and cfg_val:
                sec["url"] = cfg_val
        for name, cfg_val in (
            ("transmission", cfg.transmission_inbox_root),
            ("qbittorrent", cfg.qbittorrent_inbox_root),
        ):
            sec = ints.setdefault(name, {"enabled": name != "qbittorrent", "url": "", "restrict_to_inbox": False, "inbox_root": ""})
            if not str(sec.get("inbox_root", "")).strip() and cfg_val:
                sec["inbox_root"] = cfg_val
        env_values: dict[str, str] = {}
        for field_key, env_name in (
            ("general.torrent_dir", "INBOX_DIR"),
            ("general.media_dir", "MEDIA_DIR"),
            ("general.web_ui_public_url", "WEB_UI_PUBLIC_URL"),
            ("general.move_backend", "MOVE_BACKEND"),
            ("general.tmdb_language", "TMDB_LANGUAGE"),
            ("general.title_parser", "TITLE_PARSER"),
            ("general.custom_title_parser", "CUSTOM_TITLE_PARSER"),
            ("interactive_bots.discord.channel_id", "DISCORD_CHANNEL_ID"),
            ("integrations.plex.url", "PLEX_URL"),
            ("integrations.radarr.url", "RADARR_URL"),
            ("integrations.sonarr.url", "SONARR_URL"),
            ("integrations.transmission.url", "TRANSMISSION_URL"),
            ("integrations.transmission.inbox_root", "TRANSMISSION_INBOX_ROOT"),
            ("integrations.qbittorrent.url", "QBITTORRENT_URL"),
            ("integrations.qbittorrent.inbox_root", "QBITTORRENT_INBOX_ROOT"),
        ):
            ev = os.environ.get(env_name, "").strip()
            if ev:
                env_values[field_key] = ev
        if os.environ.get("IGNORE_NAMES", "").strip():
            extra_ign = sorted(x.strip() for x in os.environ.get("IGNORE_NAMES", "").split(",") if x.strip())
            env_values["general.ignore_names"] = ", ".join(extra_ign)
        payload["_runtime"] = {
            "torrent_dir": str(cfg.torrent_dir),
            "media_dir": str(cfg.media_dir),
            "transmission_url": cfg.transmission_url,
            "env_values": env_values,
            "default_adult_keywords": list(DEFAULT_ADULT_KEYWORDS),
            "ui_languages": list(SUPPORTED_UI_LANGUAGES),
            "title_parsers": list_title_parser_options(),
        }
        return payload

    @property
    def configured(self) -> bool:
        return bool(self.data.get("configured", False))

    @property
    def country_format(self) -> str:
        val = str(self.data["general"].get("country_format", "english_name")).lower()
        return val if val in ("english_name", "localized_name", "iso_code", "locale_code", "domestic_foreign") else "english_name"

    @property
    def ui_language(self) -> str:
        return normalize_ui_language(self.data["general"].get("ui_language", "en"))

    @property
    def home_country(self) -> str:
        return str(self.data["general"].get("home_country", "United States")).strip() or "United States"

    @property
    def tmdb_enabled(self) -> bool:
        return bool(self.data["general"].get("tmdb_enabled", True))

    @property
    def imdb_enabled(self) -> bool:
        return bool(self.data["general"].get("imdb_enabled", False))

    @property
    def tmdb_auto_confidence(self) -> float:
        return _clamp_float(
            self.data["general"].get("tmdb_auto_confidence"), CONFIDENCE_DEFAULT, CONFIDENCE_MIN, CONFIDENCE_MAX
        )

    @property
    def imdb_auto_confidence(self) -> float:
        return _clamp_float(
            self.data["general"].get("imdb_auto_confidence"), CONFIDENCE_DEFAULT, CONFIDENCE_MIN, CONFIDENCE_MAX
        )

    @property
    def metadata_provider_order(self) -> Literal["tmdb_first", "imdb_first"]:
        val = str(self.data["general"].get("metadata_provider_order", "tmdb_first")).strip().lower()
        return "imdb_first" if val == "imdb_first" else "tmdb_first"

    @property
    def primary_downloader(self) -> Literal["transmission", "qbittorrent"]:
        val = str(self.data["general"].get("primary_downloader", "transmission")).strip().lower()
        return "qbittorrent" if val == "qbittorrent" else "transmission"

    @property
    def ai_enabled(self) -> bool:
        return bool(self.data["ai"].get("enabled", True))

    @property
    def ai_providers(self) -> list[AIProviderEntry]:
        return [AIProviderEntry.from_dict(p) for p in self.data["ai"].get("providers", [])]

    @property
    def ai_provider(self) -> str:
        provs = [p for p in self.ai_providers if p.enabled] or self.ai_providers
        return provs[0].provider if provs else "jev"

    @property
    def ai_model(self) -> str:
        provs = [p for p in self.ai_providers if p.enabled] or self.ai_providers
        return provs[0].model if provs else ""

    @property
    def ai_base_url(self) -> str:
        provs = [p for p in self.ai_providers if p.enabled] or self.ai_providers
        return provs[0].base_url if provs else ""

    @property
    def ai_prompt_template(self) -> str:
        provs = [p for p in self.ai_providers if p.enabled] or self.ai_providers
        return (provs[0].prompt_template if provs else "") or DEFAULT_AI_PROMPT_TEMPLATE

    @property
    def ai_request_delay_sec(self) -> float:
        return _clamp_float(
            self.data["ai"].get("request_delay_sec"), AI_REQUEST_DELAY_DEFAULT, AI_REQUEST_DELAY_MIN, AI_REQUEST_DELAY_MAX
        )

    @property
    def ai_retry_delay_sec(self) -> float:
        return _clamp_float(
            self.data["ai"].get("retry_delay_sec"), AI_RETRY_DELAY_DEFAULT, AI_RETRY_DELAY_MIN, AI_RETRY_DELAY_MAX
        )

    @property
    def ai_max_retries(self) -> int:
        return _clamp_int(
            self.data["ai"].get("max_retries"), AI_MAX_RETRIES_DEFAULT, AI_MAX_RETRIES_MIN, AI_MAX_RETRIES_MAX
        )

    @property
    def ai_auto_confidence(self) -> float:
        return _clamp_float(
            self.data["ai"].get("auto_confidence"), CONFIDENCE_DEFAULT, CONFIDENCE_MIN, CONFIDENCE_MAX
        )

    @property
    def gemini_auto_confidence(self) -> float:
        """Backward-compatible alias for ai_auto_confidence."""
        return self.ai_auto_confidence

    @property
    def scan_interval_sec(self) -> int:
        return _clamp_int(
            self.data["general"].get("scan_interval_sec"), SCAN_INTERVAL_DEFAULT, SCAN_INTERVAL_MIN, SCAN_INTERVAL_MAX
        )

    @property
    def stable_scans_required(self) -> int:
        return _clamp_int(
            self.data["general"].get("stable_scans_required"), STABLE_SCANS_DEFAULT, STABLE_SCANS_MIN, STABLE_SCANS_MAX
        )

    @property
    def allow_unknown_token_fallback(self) -> bool:
        return bool(self.data["general"].get("allow_unknown_token_fallback", True))

    @property
    def title_parsers(self) -> list[str]:
        valid = {"builtin", "guessit", "aniparse", "anitopy", "ptt", "ptn", "custom"}
        raw = self.data["general"].get("title_parsers")
        out: list[str] = []
        if isinstance(raw, list):
            for entry in raw:
                pid = str(entry or "").strip().lower()
                if pid in valid and pid not in out:
                    out.append(pid)
        if out:
            return out
        return [self.title_parser]

    @property
    def title_parser(self) -> str:
        val = str(self.data["general"].get("title_parser", "builtin")).strip().lower()
        return val if val in ("builtin", "guessit", "aniparse", "anitopy", "ptt", "ptn", "custom") else "builtin"

    @property
    def custom_title_parser(self) -> str:
        return str(self.data["general"].get("custom_title_parser", "")).strip()

    @property
    def job_schedules(self) -> dict[str, JobScheduleRule]:
        raw = self.data.get("job_schedules") if isinstance(self.data.get("job_schedules"), dict) else {}
        return {str(k): JobScheduleRule.from_dict(v) for k, v in raw.items() if str(k).strip()}

    def get_job_schedule(self, job_id: str) -> JobScheduleRule:
        raw = self.data.get("job_schedules") if isinstance(self.data.get("job_schedules"), dict) else {}
        entry = raw.get(job_id)
        return JobScheduleRule.from_dict(entry) if isinstance(entry, dict) else JobScheduleRule()

    def set_job_schedule(self, job_id: str, schedule: JobScheduleRule | dict[str, Any]) -> JobScheduleRule:
        rule = JobScheduleRule.from_dict(schedule)
        if not isinstance(self.data.get("job_schedules"), dict):
            self.data["job_schedules"] = {}
        self.data["job_schedules"][job_id] = rule.to_dict()
        self.save()
        return rule

    def should_write_plexmatch(self, category_id: str) -> bool:
        cat = self.get_category(category_id)
        return bool(cat and cat.write_plexmatch)

    def plex_tv_sync_mappings(self) -> list[dict[str, str]]:
        plex_cfg = self.data.get("integrations", {}).get("plex", {})
        if not bool(plex_cfg.get("tv_sync_enabled", False)):
            return []
        raw = plex_cfg.get("tv_sync_mappings")
        if not isinstance(raw, list):
            return []
        out: list[dict[str, str]] = []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("category_id") and entry.get("section_key"):
                out.append({
                    "category_id": str(entry["category_id"]).strip(),
                    "section_key": str(entry["section_key"]).strip(),
                    "section_title": str(entry.get("section_title", "")).strip(),
                })
        return out

    def arr_rule_for_category(self, category_id: str) -> tuple[str, list[str]] | None:
        """Return ('radarr'|'sonarr', countries) if category_id has an active integration rule."""
        for arr_key in ("radarr", "sonarr"):
            sec = self.data.get("integrations", {}).get(arr_key, {})
            if not bool(sec.get("auto_register_enabled", True)):
                continue
            rules = sec.get("rules")
            if isinstance(rules, list):
                for r in rules:
                    if isinstance(r, dict) and str(r.get("category_id", "")) == category_id:
                        countries = [str(c).strip() for c in (r.get("countries") or []) if str(c).strip()]
                        return arr_key, countries
        return None

    @property
    def adult_guard_enabled(self) -> bool:
        return bool(self.data["adult_guard"].get("enabled", True))

    @property
    def adult_skip_external(self) -> bool:
        return bool(self.data["adult_guard"].get("skip_external_apis", True))

    @property
    def adult_auto_move(self) -> bool:
        return bool(self.data["adult_guard"].get("auto_move", False))

    @property
    def adult_target_category(self) -> str:
        return str(self.data["adult_guard"].get("target_category", "H"))

    @property
    def adult_keywords(self) -> list[str]:
        raw = self.data["adult_guard"].get("keywords")
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        return list(DEFAULT_ADULT_KEYWORDS)

    @property
    def interactive_bots(self) -> dict[str, dict[str, Any]]:
        return self.data.get("interactive_bots", default_settings_dict()["interactive_bots"])

    @property
    def notification_providers(self) -> list[NotificationProviderRule]:
        return [
            NotificationProviderRule.from_dict(p)
            for p in self.data.get("notifications", {}).get("providers", [])
        ]

    @property
    def video_extensions(self) -> set[str]:
        return {str(x).lower() for x in self.data["extensions"].get("video", DEFAULT_VIDEO_EXTENSIONS)}

    @property
    def subtitle_extensions(self) -> set[str]:
        return {str(x).lower() for x in self.data["extensions"].get("subtitle", DEFAULT_SUBTITLE_EXTENSIONS)}

    @property
    def categories(self) -> list[CategoryRule]:
        return [CategoryRule.from_dict(c) for c in self.data.get("categories", [])]

    def get_category(self, category_id_or_name: str | None) -> CategoryRule | None:
        if not category_id_or_name:
            return None
        for c in self.categories:
            if c.id == category_id_or_name:
                return c
        lower = category_id_or_name.strip().lower()
        for c in self.categories:
            if c.name.lower() == lower:
                return c
        return None

    def match_metadata_category(
        self,
        media_type: str,
        genres: list[str] | list[int],
        country_english: str | None,
        is_adult: bool,
    ) -> CategoryRule | None:
        """Return the highest-specificity matching category for a metadata lookup result (tie-break by order)."""
        best_cat: CategoryRule | None = None
        best_spec = -1
        for c in self.categories:
            if c.tmdb_rule.matches(media_type, genres, country_english, is_adult):
                spec = c.tmdb_rule.specificity()
                if spec > best_spec:
                    best_spec = spec
                    best_cat = c
        return best_cat

    def match_tmdb_category(
        self,
        media_type: str,
        genre_ids: list[str] | list[int],
        country_english: str | None,
        is_adult: bool,
    ) -> CategoryRule | None:
        """Backward-compatible alias for match_metadata_category."""
        return self.match_metadata_category(media_type, genre_ids, country_english, is_adult)

    def find_by_media_type(self, media_type: str) -> CategoryRule | None:
        for c in self.categories:
            if c.tmdb_rule.enabled and c.tmdb_rule.media_type == media_type and c.tmdb_rule.adult != "only":
                return c
        return None


SECRET_FIELDS: tuple[tuple[str, str], ...] = (
    ("jev_api_key", "Jev (TypeSafe AI) API Key"),
    ("gemini_api_key", "Gemini API Key"),
    ("ai_api_key", "OpenAI / OpenAI-Compatible API Key"),
    ("anthropic_api_key", "Anthropic Claude API Key"),
    ("tmdb_read_token", "TMDB Read Access Token (Bearer)"),
    ("tmdb_api_key", "TMDB API Key (v3)"),
    ("omdb_api_key", "OMDb API Key (IMDb)"),
    ("discord_bot_token", "Discord Bot Token"),
    ("telegram_bot_token", "Telegram Bot Token"),
    ("slack_app_token", "Slack App-Level Token (xapp-)"),
    ("slack_bot_token", "Slack Bot Token (xoxb-)"),
    ("ntfy_bot_token", "ntfy Access Token"),
    ("plex_token", "Plex Token"),
    ("radarr_api_key", "Radarr API Key"),
    ("sonarr_api_key", "Sonarr API Key"),
    ("transmission_user", "Transmission Username"),
    ("transmission_pass", "Transmission Password"),
    ("qbittorrent_user", "qBittorrent Username"),
    ("qbittorrent_pass", "qBittorrent Password"),
    ("qbittorrent_api_key", "qBittorrent API Key"),
)


def mask_secret(value: str) -> str:
    """Return a non-reversible masked preview of a secret for UI display."""
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return f"{value[:3]}****{value[-4:]}"


class SecretStore:
    """Persists WebUI-configured API keys in a 0600 secrets.json file and hot-applies them to Config."""

    def __init__(self, path: Path, cfg: "Config") -> None:
        self.path = path
        self.cfg = cfg
        self._env_defaults: dict[str, str] = {
            field: str(getattr(cfg, field, "") or "") for field, _ in SECRET_FIELDS
        }
        self._overrides: dict[str, str] = {}
        self.load()
        self.apply_to_config()

    def load(self) -> None:
        if not self.path.is_file():
            self._overrides = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                valid_keys = {f for f, _ in SECRET_FIELDS}
                self._overrides = {
                    k: str(v).strip()
                    for k, v in raw.items()
                    if k in valid_keys and str(v).strip()
                }
        except Exception as exc:
            log.warning("Failed to load secrets %s: %s", self.path, exc)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._overrides, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def apply_to_config(self) -> None:
        for field, _ in SECRET_FIELDS:
            effective = self._overrides.get(field) or self._env_defaults.get(field, "")
            setattr(self.cfg, field, effective)

    def update(self, values: dict[str, Any], clear_fields: list[str] | None = None) -> list[dict[str, Any]]:
        valid_keys = {f for f, _ in SECRET_FIELDS}
        for key in clear_fields or []:
            if key in valid_keys:
                self._overrides.pop(key, None)
        for key, val in (values or {}).items():
            if key not in valid_keys:
                continue
            sval = str(val or "").strip()
            if sval:
                self._overrides[key] = sval
        self.save()
        self.apply_to_config()
        return self.masked_summary()

    def masked_summary(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for field, label in SECRET_FIELDS:
            if field in self._overrides:
                val = self._overrides[field]
                source = "webui"
            elif self._env_defaults.get(field):
                val = self._env_defaults[field]
                source = "env"
            else:
                val = ""
                source = "none"
            out.append({
                "key": field,
                "label": label,
                "configured": bool(val),
                "source": source,
                "masked": "",
                "value": val,
            })
        return out


@dataclass
class Config:
    torrent_dir: Path
    media_dir: Path
    db_file: Path
    settings_file: Path

    move_backend: str  # "ssh_windows" | "ssh_linux" | "local"
    move_ssh_host: str
    move_ssh_user: str
    move_ssh_port: int
    move_ssh_key: str
    remote_torrent_root: str
    remote_media_root: str

    discord_bot_token: str
    discord_channel_id: int

    tmdb_api_key: str
    tmdb_read_token: str
    tmdb_language: str

    gemini_api_key: str
    gemini_model: str

    transmission_url: str
    transmission_user: str
    transmission_pass: str

    # Docker/remote-friendly media integrations
    plex_url: str
    plex_token: str
    plex_media_root: str

    radarr_url: str
    radarr_api_key: str
    radarr_media_root: str

    sonarr_url: str
    sonarr_api_key: str
    sonarr_media_root: str

    web_ui_enabled: bool
    web_ui_host: str
    web_ui_port: int
    web_ui_public_url: str

    omdb_api_key: str = ""
    jev_api_key: str = ""
    jev_base_url: str = "https://api.typesafe.ai/v1/systemone"
    jev_model: str = "jev-latest"
    openai_decisions_model: str = "gpt-6-luna"
    ai_api_key: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-5-haiku-latest"
    telegram_bot_token: str = ""
    slack_app_token: str = ""
    slack_bot_token: str = ""
    ntfy_bot_token: str = ""
    qbittorrent_url: str = ""
    qbittorrent_user: str = ""
    qbittorrent_pass: str = ""
    qbittorrent_api_key: str = ""
    transmission_inbox_root: str = ""
    qbittorrent_inbox_root: str = ""

    ignore_names: set[str] = field(default_factory=lambda: set(DEFAULT_IGNORE_NAMES))
    title_parser: str = "builtin"
    custom_title_parser: str = ""
    include_existing: bool = False
    reorganize_media: bool = False
    no_gemini: bool = False
    dry_run: bool = False
    once: bool = False

    @classmethod
    def from_env(cls, args: argparse.Namespace) -> "Config":
        def env(key: str, default: str = "") -> str:
            return os.environ.get(key, default).strip()

        def env_bool(key: str, default: bool) -> bool:
            val = env(key)
            if not val:
                return default
            return val.lower() in ("1", "true", "yes", "on")

        extra_ignore = {x.strip() for x in env("IGNORE_NAMES").split(",") if x.strip()}
        media_dir = Path(env("MEDIA_DIR", "./media"))
        web_port = int(env("WEB_UI_PORT", "8787"))

        return cls(
            torrent_dir=Path(env("INBOX_DIR", "./inbox")),
            media_dir=Path(env("MEDIA_DIR", "./media")),
            db_file=Path(env("DB_FILE", "./movarr.db")),
            settings_file=Path(env("SETTINGS_FILE", "./settings.json")),
            move_backend=env("MOVE_BACKEND", "local").lower(),
            move_ssh_host=env("MOVE_SSH_HOST", ""),
            move_ssh_user=env("MOVE_SSH_USER", ""),
            move_ssh_port=int(env("MOVE_SSH_PORT", "22")),
            move_ssh_key=env("MOVE_SSH_KEY", ""),
            remote_torrent_root=env("REMOTE_TORRENT_ROOT", ""),
            remote_media_root=env("REMOTE_MEDIA_ROOT", ""),
            discord_bot_token=env("DISCORD_BOT_TOKEN", ""),
            discord_channel_id=int(env("DISCORD_CHANNEL_ID", "0")),
            tmdb_api_key=env("TMDB_API_KEY", ""),
            tmdb_read_token=env("TMDB_READ_TOKEN", ""),
            tmdb_language=env("TMDB_LANGUAGE", "en-US"),
            omdb_api_key=env("OMDB_API_KEY", ""),
            gemini_api_key=env("GEMINI_API_KEY", ""),
            gemini_model=env("GEMINI_MODEL", "gemini-decision-1"),
            jev_api_key=env("JEV_API_KEY", "") or env("TYPESAFE_API_KEY", ""),
            jev_base_url=env("JEV_BASE_URL", "https://api.typesafe.ai/v1/systemone"),
            jev_model=env("JEV_MODEL", "jev-latest"),
            openai_decisions_model=env("OPENAI_DECISIONS_MODEL", "gpt-6-luna"),
            ai_api_key=env("AI_API_KEY", "") or env("OPENAI_API_KEY", ""),
            ai_base_url=env("AI_BASE_URL", "") or env("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            ai_model=env("AI_MODEL", "") or env("OPENAI_MODEL", "gpt-4o-mini"),
            anthropic_api_key=env("ANTHROPIC_API_KEY", ""),
            anthropic_model=env("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
            telegram_bot_token=env("TELEGRAM_BOT_TOKEN", ""),
            slack_app_token=env("SLACK_APP_TOKEN", ""),
            slack_bot_token=env("SLACK_BOT_TOKEN", ""),
            ntfy_bot_token=env("NTFY_BOT_TOKEN", ""),
            transmission_url=env("TRANSMISSION_URL", ""),
            transmission_user=env("TRANSMISSION_USER", ""),
            transmission_pass=env("TRANSMISSION_PASS", ""),
            transmission_inbox_root=env("TRANSMISSION_INBOX_ROOT", ""),
            qbittorrent_url=env("QBITTORRENT_URL", ""),
            qbittorrent_user=env("QBITTORRENT_USER", ""),
            qbittorrent_pass=env("QBITTORRENT_PASS", ""),
            qbittorrent_api_key=env("QBITTORRENT_API_KEY", ""),
            qbittorrent_inbox_root=env("QBITTORRENT_INBOX_ROOT", ""),
            plex_url=env("PLEX_URL", "http://127.0.0.1:32400"),
            plex_token=env("PLEX_TOKEN", ""),
            plex_media_root=env("PLEX_MEDIA_ROOT", str(media_dir)),
            radarr_url=env("RADARR_URL", "http://127.0.0.1:7878"),
            radarr_api_key=env("RADARR_API_KEY", ""),
            radarr_media_root=env("RADARR_MEDIA_ROOT", "/media"),
            sonarr_url=env("SONARR_URL", "http://127.0.0.1:8989"),
            sonarr_api_key=env("SONARR_API_KEY", ""),
            sonarr_media_root=env("SONARR_MEDIA_ROOT", "/media"),
            web_ui_enabled=env_bool("WEB_UI_ENABLED", True),
            web_ui_host=env("WEB_UI_HOST", "0.0.0.0"),
            web_ui_port=web_port,
            web_ui_public_url=env("WEB_UI_PUBLIC_URL", f"http://localhost:{web_port}"),
            ignore_names=DEFAULT_IGNORE_NAMES | extra_ignore,
            title_parser=env("TITLE_PARSER", "builtin").lower(),
            custom_title_parser=env("CUSTOM_TITLE_PARSER", ""),
            include_existing=bool(getattr(args, "include_existing", False)) or env_bool("INCLUDE_EXISTING", False),
            reorganize_media=bool(getattr(args, "reorganize_media", False)),
            no_gemini=bool(getattr(args, "no_gemini", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
            once=bool(getattr(args, "once", False)),
        )


def load_env_file(path: Path) -> None:
    """Minimal .env loader (does not overwrite already-set environment variables)."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)
