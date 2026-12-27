"""Video/subtitle scanning, Babel CLDR country/locale helpers, and destination path rendering."""

from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path

from babel import Locale as BabelLocale
from babel.core import get_global as babel_get_global
from babel.localedata import locale_identifiers as babel_locale_identifiers

from .config import DEFAULT_SUBTITLE_EXTENSIONS, DEFAULT_VIDEO_EXTENSIONS

_EN_TERRITORIES: dict[str, str] | None = None
_LOCALE_IDS: set[str] | None = None


def _get_en_territories() -> dict[str, str]:
    global _EN_TERRITORIES
    if _EN_TERRITORIES is None:
        _EN_TERRITORIES = dict(BabelLocale("en").territories)
    return _EN_TERRITORIES


def _get_locale_ids() -> set[str]:
    global _LOCALE_IDS
    if _LOCALE_IDS is None:
        _LOCALE_IDS = set(babel_locale_identifiers())
    return _LOCALE_IDS


_EXCLUDED_TERRITORY_CODES = {"ZZ", "QO", "EU", "EZ", "UN", "XA", "XB"}


@cache
def list_all_countries() -> list[dict[str, str]]:
    """Return all valid ISO 3166-1 alpha-2 countries from Babel CLDR, sorted A-Z by English name."""
    territories = _get_en_territories()
    items = [
        {"code": code, "name": name}
        for code, name in territories.items()
        if len(code) == 2 and code.isalpha() and code.isupper() and code not in _EXCLUDED_TERRITORY_CODES
    ]
    items.sort(key=lambda x: x["name"].lower())
    return items


@cache
def list_all_languages() -> list[dict[str, str]]:
    """Return all valid BCP-47 language-region locales (e.g. ko-KR, en-US) from Babel CLDR, sorted A-Z."""
    en_loc = BabelLocale("en")
    languages = en_loc.languages
    territories = en_loc.territories
    seen: set[str] = set()
    items: list[dict[str, str]] = []
    for ident in _get_locale_ids():
        parts = ident.split("_")
        if len(parts) != 2:
            continue
        lang, terr = parts[0].lower(), parts[1].upper()
        if (
            len(lang) != 2
            or not lang.isalpha()
            or len(terr) != 2
            or not terr.isalpha()
            or terr in _EXCLUDED_TERRITORY_CODES
        ):
            continue
        code = f"{lang}-{terr}"
        if code in seen:
            continue
        lang_name = languages.get(lang)
        terr_name = territories.get(terr)
        if not lang_name or not terr_name:
            continue
        seen.add(code)
        items.append({"code": code, "label": f"{lang_name} — {terr_name} ({code})"})
    items.sort(key=lambda x: x["label"].lower())
    return items


def country_name_to_code(name_or_code: str) -> str | None:
    """Resolve an English country name or 2-letter ISO code to an uppercase ISO 3166-1 alpha-2 code."""
    raw = (name_or_code or "").strip()
    if not raw:
        return None
    territories = _get_en_territories()
    upper = raw.upper()
    if len(upper) == 2 and upper in territories:
        return upper
    low = raw.lower()
    for code, cname in territories.items():
        if len(code) == 2 and code.isalpha() and cname.lower() == low:
            return code
    return None


def resolve_country_folder(
    original_language: str | None,
    origin_countries: list[str] | None = None,
    country_format: str = "english_name",
    tmdb_language: str = "en-US",
    home_country: str = "",
) -> str | None:
    """Resolve TMDB original_language / origin_country to the configured country folder format via Babel CLDR."""
    territories = _get_en_territories()
    lang = (original_language or "").strip().lower()
    territory: str | None = None

    if origin_countries:
        code = str(origin_countries[0]).strip().upper()
        if code in territories:
            territory = code

    if not territory and lang:
        try:
            territory = BabelLocale.parse(lang).territory
        except Exception:
            territory = None
        if not territory:
            subtags = babel_get_global("likely_subtags") or {}
            expanded = subtags.get(lang)
            if expanded:
                try:
                    territory = BabelLocale.parse(expanded).territory
                except Exception:
                    territory = None

    if not territory or territory not in territories:
        return None
    if country_format == "domestic_foreign":
        home_code = country_name_to_code(home_country)
        if not home_code and tmdb_language:
            try:
                home_code = BabelLocale.parse(tmdb_language.replace("-", "_")).territory
            except Exception:
                home_code = None
        return "Domestic" if (home_code and territory == home_code) else "Foreign"
    if country_format == "localized_name":
        home_code = country_name_to_code(home_country)
        loc = None
        if home_code:
            try:
                loc = BabelLocale.parse(f"und_{home_code}")
            except Exception:
                loc = None
        if loc is None and tmdb_language:
            try:
                loc = BabelLocale.parse(tmdb_language.replace("-", "_"))
            except Exception:
                loc = None
        if loc is not None:
            localized = loc.territories.get(territory)
            if localized:
                return localized
        return territories[territory]
    if country_format == "iso_code":
        return territory
    if country_format == "locale_code" and lang:
        return f"{lang}-{territory}"
    return territories[territory]


def is_country_or_locale_folder(folder_name: str, tmdb_language: str = "") -> bool:
    """Return True if folder_name is a locale ID, ISO code, English/localized country name, Domestic/Foreign, or Other."""
    if folder_name in ("Other", "Domestic", "Foreign"):
        return True
    if folder_name.replace("-", "_") in _get_locale_ids():
        return True
    territories = _get_en_territories()
    if len(folder_name) == 2 and folder_name.isupper() and folder_name in territories:
        return True
    if folder_name in territories.values():
        return True
    if tmdb_language:
        try:
            loc = BabelLocale.parse(tmdb_language.replace("-", "_"))
            if folder_name in loc.territories.values():
                return True
        except Exception:
            pass
    return False


def resolve_folder_to_country(
    folder_name: str, country_format: str = "english_name"
) -> str | None:
    """Convert an existing locale/country/ISO folder name to the configured target country_format."""
    territories = _get_en_territories()
    if folder_name == "Other":
        return "Other"
    if len(folder_name) == 2 and folder_name.isupper() and folder_name in territories:
        if country_format == "iso_code":
            return folder_name
        if country_format == "english_name":
            return territories[folder_name]
        try:
            loc = BabelLocale.parse(f"und_{folder_name}")
            return f"{loc.language}-{folder_name}"
        except Exception:
            return territories[folder_name]
    if folder_name in territories.values():
        if country_format == "english_name":
            return folder_name
        # Reverse-lookup territory code if switching to iso_code or locale_code
        for code, cname in territories.items():
            if cname == folder_name:
                if country_format == "iso_code":
                    return code
                try:
                    loc = BabelLocale.parse(f"und_{code}")
                    return f"{loc.language}-{code}"
                except Exception:
                    return folder_name
        return folder_name

    norm = folder_name.replace("-", "_")
    if norm not in _get_locale_ids():
        return None
    try:
        parsed = BabelLocale.parse(norm)
        terr = parsed.territory
        return resolve_country_folder(parsed.language, [terr] if terr else None, country_format)
    except Exception:
        return None


SAMPLE_MAX_BYTES = 300 * 1024 * 1024  # 300 MiB (matches Plex scanner threshold)
_SAMPLE_STEM_RE = re.compile(
    r"(?:^sample$|[-._\s]sample(?:\b|[-._\s])|(?:^|[-._\s])sample[-._\s])",
    re.IGNORECASE,
)


def is_valid_video_file(
    path: Path,
    video_exts: set[str] | frozenset[str] | None = None,
) -> bool:
    """Return True if path is a non-hidden, existing, non-empty video file (excludes broken symlinks & 0-byte files)."""
    if path.name.startswith("."):
        return False
    exts = video_exts if video_exts is not None else set(DEFAULT_VIDEO_EXTENSIONS)
    if path.suffix.lower() not in exts:
        return False
    try:
        # is_file() returns False for broken symlinks; st_size > 0 filters empty placeholders
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def is_sample_video(path: Path) -> bool:
    """Return True when a video file matches Plex-style sample naming and is smaller than 300 MiB."""
    if not _SAMPLE_STEM_RE.search(path.stem):
        return False
    try:
        return path.stat().st_size < SAMPLE_MAX_BYTES
    except OSError:
        return False


def count_video_files(
    path: Path, video_exts: set[str] | None = None, *, exclude: frozenset[str] = frozenset()
) -> int:
    """Count valid videos under path, ignoring relative POSIX paths listed in exclude."""
    exts = video_exts or set(DEFAULT_VIDEO_EXTENSIONS)
    if path.is_file() or path.is_symlink():
        return 1 if (is_valid_video_file(path, exts) and not is_sample_video(path)) else 0
    if not path.is_dir():
        return 0
    count = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "_MovarrLinks"]
        rpath = Path(root)
        for fn in files:
            fp = rpath / fn
            if exclude and fp.relative_to(path).as_posix() in exclude:
                continue
            if is_valid_video_file(fp, exts) and not is_sample_video(fp):
                count += 1
    return count


def find_sidecar_subtitles(
    video_path: Path, subtitle_exts: set[str] | None = None
) -> list[Path]:
    """Find subtitle files in the same folder sharing the video's filename stem."""
    if not video_path.is_file():
        return []
    exts = subtitle_exts or set(DEFAULT_SUBTITLE_EXTENSIONS)
    prefix = video_path.stem + "."
    matches: list[Path] = []
    for sib in sorted(video_path.parent.iterdir(), key=lambda p: p.name.lower()):
        if sib == video_path or not sib.is_file():
            continue
        if sib.suffix.lower() in exts and sib.name.startswith(prefix):
            matches.append(sib)
    return matches


def sanitize_path_segment(value: str) -> str:
    """Strip filesystem-unsafe characters and path traversal tokens from a single folder segment."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', " ", str(value or "")).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if cleaned in ("", ".", ".."):
        return ""
    return cleaned


_COUNTRY_TOKENS = {"{country}", "{country_local}", "{country_code}", "{locale}", "{region}"}


def render_destination_path_with_missing(
    template: str,
    *,
    original_language: str | None = None,
    origin_country: list[str] | None = None,
    year: int | None = None,
    primary_genre: str | None = None,
    tmdb_language: str = "en-US",
    home_country: str = "United States",
) -> tuple[str, list[str]]:
    """Render destination template keeping fixed depth via Other/Unknown placeholders, returning (path, missing_tokens)."""
    raw = str(template or "").strip().replace("\\", "/")
    if not raw:
        return "", []

    def _country_val(fmt: str) -> str:
        if origin_country or original_language:
            return resolve_country_folder(
                original_language,
                origin_country,
                country_format=fmt,
                tmdb_language=tmdb_language,
                home_country=home_country,
            )
        return ""

    def _lang_val() -> str:
        if original_language:
            return str(original_language).strip().lower().split("-")[0].split("_")[0]
        loc = _country_val("locale_code")
        if loc and "-" in loc:
            return loc.split("-", 1)[0].lower()
        return ""

    token_values: dict[str, str] = {
        "{country}": _country_val("english_name"),
        "{country_local}": _country_val("localized_name"),
        "{country_code}": _country_val("iso_code"),
        "{locale}": _country_val("locale_code"),
        "{lang}": _lang_val(),
        "{region}": _country_val("domestic_foreign"),
        "{year}": str(year) if year else "",
        "{decade}": f"{(year // 10) * 10}s" if year else "",
        "{genre}": sanitize_path_segment(primary_genre or ""),
    }

    missing: list[str] = []
    rendered_segments: list[str] = []
    for seg in raw.split("/"):
        seg = seg.strip()
        if not seg or seg in (".", ".."):
            continue
        out = seg
        for tok, val in token_values.items():
            if tok in out:
                safe_val = sanitize_path_segment(val)
                if not safe_val:
                    if tok not in missing:
                        missing.append(tok)
                    safe_val = "Other" if tok in _COUNTRY_TOKENS else "Unknown"
                out = out.replace(tok, safe_val)
        out = sanitize_path_segment(out)
        if out and out not in (".", ".."):
            rendered_segments.append(out)
    return "/".join(rendered_segments), missing


def render_destination_path(
    template: str,
    *,
    original_language: str | None = None,
    origin_country: list[str] | None = None,
    year: int | None = None,
    primary_genre: str | None = None,
    tmdb_language: str = "en-US",
    home_country: str = "United States",
) -> str:
    """Render destination path template with Other/Unknown fallback placeholders to preserve folder depth."""
    path, _ = render_destination_path_with_missing(
        template,
        original_language=original_language,
        origin_country=origin_country,
        year=year,
        primary_genre=primary_genre,
        tmdb_language=tmdb_language,
        home_country=home_country,
    )
    return path


_FORBIDDEN_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_title_folder_name(raw: str) -> str:
    """Sanitize a rendered title folder name for cross-platform (Windows/macOS/Linux/NFS) safety."""
    # Replace ': ' with ' - ' for readable subtitles like "Dune: Part Two" -> "Dune - Part Two"
    s = re.sub(r"\s*:\s+", " - ", str(raw or ""))
    s = _FORBIDDEN_FILENAME_CHARS_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-_")
    return s


def render_title_folder_name(
    template: str,
    *,
    title: str,
    original_title: str = "",
    year: int | None = None,
    tmdb_id: int | None = None,
    imdb_id: str = "",
    country: str = "",
    original_name: str = "",
) -> str:
    """Render a category's title folder name template and cleanly strip empty optional wrappers and orphan dashes."""
    raw = str(template or "").strip() or "{title} ({year})"
    clean_title = str(title or "").strip()
    if not clean_title and "{title}" in raw:
        return ""

    orig_stem = Path(original_name).stem if original_name else ""
    values: dict[str, str] = {
        "{title}": clean_title,
        "{original_title}": str(original_title or "").strip() or clean_title,
        "{year}": str(year) if year else "",
        "{tmdb_id}": str(tmdb_id) if tmdb_id else "",
        "{imdb_id}": str(imdb_id or "").strip(),
        "{country}": str(country or "").strip(),
        "{original_name}": orig_stem,
    }

    rendered = raw
    for tok, val in values.items():
        rendered = rendered.replace(tok, val)

    # Strip empty optional wrappers like "()", "[]", "{tmdb-}", "{imdb-}", "[tmdb-]", "[imdb-]"
    rendered = re.sub(r"[\(\[\{]\s*(?:tmdb|imdb)\s*[-:]?\s*[\)\]\}]", " ", rendered, flags=re.IGNORECASE)
    rendered = re.sub(r"\(\s*\)|\[\s*\]|\{\s*\}", " ", rendered)
    # Collapse orphan dashes left by missing tokens (e.g. "Title - (2024)", "Title - - 2024", "- Title -")
    rendered = re.sub(r"(?:\s+-\s+){2,}", " - ", rendered)
    rendered = re.sub(r"\s+-\s+(?=[\(\[\{]|$)", " ", rendered)
    rendered = re.sub(r"(?:^|(?<=[\)\]\}]|^\s))-\s+", " ", rendered)
    return sanitize_title_folder_name(rendered)
