"""Standalone media filename title parser, TV pattern detector, adult guard, and similarity scorer.

Zero external dependencies (Python standard library only) so this file can be reused or tested directly:
    python3 movarr/core/title_parser.py "Whiplash.2014.1080p.BluRay.x264.mkv"
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

DEFAULT_VIDEO_EXTENSIONS: frozenset[str] = frozenset({
    ".mkv", ".mp4", ".avi", ".wmv", ".m4v", ".mov", ".ts", ".m2ts", ".webm",
    ".mpg", ".mpeg", ".vob", ".flv", ".f4v", ".ogm", ".ogv", ".mts", ".asf", ".rm", ".rmvb",
})

DEFAULT_SUBTITLE_EXTENSIONS: frozenset[str] = frozenset({
    ".srt", ".ass", ".ssa", ".smi", ".vtt", ".sub", ".idx", ".sup",
})

# Alphanumeric & script-specific word-boundary helpers (also match across underscores like _RJ123456_ or _S01E01_)
# Includes Latin-1 Supplement (À-Ö, Ø-ö, ø-ÿ) and Latin Extended-A/B (Ā-ɏ) for European titles
_LATIN_ALNUM = r"a-zA-Z0-9\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F"
_WB_L = rf"(?<![{_LATIN_ALNUM}])"
_WB_R = rf"(?![{_LATIN_ALNUM}])"
_KO_WB_L = r"(?<![가-힣0-9])"
_KO_WB_R = r"(?![가-힣0-9])"
_RU_WB_L = r"(?<![а-яА-ЯёЁ0-9])"
_RU_WB_R = r"(?![а-яА-ЯёЁ0-9])"

# Single source of truth for default Adult Keyword Guard rules (also used by WebUI Reset to Defaults)
DEFAULT_ADULT_KEYWORDS: list[str] = [
    r"/\brj\d{5,8}\b/",
    r"/[\(\[\{【（]\s*(?:同人|成年)/",
    r"/\bfc2[- ]?ppv\b/",
    "hentai",
    "jav",
    "eroge",
    "porn",
    "xxx",
    "nsfw",
    "r18",
    "r-18",
    "18+",
    "nhentai",
    "doujinshi",
    "エロ",
    "18禁",
]

# Named connector / pack building blocks for season & episode parsing
_DASH_CHARS = r"[-–—]"
_SEASON_JOIN_CHARS = r"[+&~-]"
_RANGE_JOIN_CHARS = r"[-~–—]"
_PACK_TOKEN = r"(?:TV|OVA|OAD|SP|Specials?|Movies?|Bonus|Extras?)"

_YEAR_RANGE_PATTERN = rf"(?<!\d)(19\d{{2}}|20\d{{2}})\s*{_RANGE_JOIN_CHARS}\s*(19\d{{2}}|20\d{{2}})(?!\d)"

# Single source of truth for numbered season templates (shared by TV detection, tail-stripping, and Season 2+ year omission)
_NUMBERED_SEASON_TEMPLATES: tuple[str, ...] = (
    rf"{_WB_L}(?:Seasons?|Saison|Temporada|Staffel|Stagione)\s*{{num}}{_WB_R}",
    rf"{_WB_L}S{{num}}(?:E\d{{1,3}})?{_WB_R}",
    r"시즌\s*{num}(?![0-9])",
    rf"{_KO_WB_L}{{num}}\s*기{_KO_WB_R}",
    r"シーズン\s*{num}(?![0-9])",
    r"(?<![0-9]){num}\s*期(?![0-9])",
    rf"{_RU_WB_L}(?:Сезон\s*{{num}}|{{num}}\s*сезон){_RU_WB_R}",
)
_CJK_SEASON_TEMPLATE = r"第\s*{num_cjk}\s*[季期部]"

_ANY_SEASON_NUM = r"\d{1,2}"
_LATER_SEASON_NUM = r"0*(?:[2-9]|[1-9]\d)"
_ANY_CJK_SEASON_NUM = r"(?:\d{1,2}|[一二三四五六七八九十]+)"
_LATER_CJK_SEASON_NUM = r"(?:0*(?:[2-9]|[1-9]\d)|[二三四五六七八九十][一二三四五六七八九十]*)"

# Season / multi-episode patterns shared by both has_tv_pattern() and tail-stripping
_SEASON_PATTERNS = [
    rf"{_WB_L}S\d{{1,2}}\s*(?:{_SEASON_JOIN_CHARS}\s*S?\d{{1,2}})+{_WB_R}",
    rf"{_WB_L}(?:Complete\s+(?:Series|Seasons?)|Mini[- ]?Series|TV\s+Series){_WB_R}",
    rf"{_WB_L}TV[- ]?\d{{1,2}}{_WB_R}",
    rf"{_WB_L}\d{{1,3}}\s+of\s+\d{{1,3}}{_WB_R}",
    _YEAR_RANGE_PATTERN,
    rf"{_WB_L}EP?\.?\s*\d{{1,3}}\s*(?:{_RANGE_JOIN_CHARS}|to)\s*E?P?\.?\s*\d{{1,3}}{_WB_R}",
    rf"(?:\s{_DASH_CHARS}\s|\s)\d{{1,3}}\s*(?:{_RANGE_JOIN_CHARS}|to)\s*\d{{1,3}}(?![a-zA-Z0-9])",
    *(tpl.replace("{num}", _ANY_SEASON_NUM) for tpl in _NUMBERED_SEASON_TEMPLATES),
    _CJK_SEASON_TEMPLATE.replace("{num_cjk}", _ANY_CJK_SEASON_NUM),
    r"全\s*\d{1,3}\s*[話话集]",
]

_EPISODE_PATTERNS = [
    rf"{_WB_L}E\d{{2,3}}{_WB_R}",
    rf"{_WB_L}\d{{1,2}}x\d{{2}}{_WB_R}",
    rf"{_WB_L}EP?\s*\d{{2,3}}{_WB_R}",
    rf"{_WB_L}(?:[EÉ]pisode|Episodio|Folge|Cap[ií]tulo)\s*\d{{1,3}}{_WB_R}",
    # Japanese & Chinese (Simplified / Traditional)
    r"第\s*\d{1,3}\s*[話话集回]",
    # Korean
    rf"{_KO_WB_L}(?:제\s*)?\d{{1,3}}\s*[화회]{_KO_WB_R}",
    # Cyrillic (Russian)
    rf"{_RU_WB_L}(?:Серия\s*\d{{1,3}}|\d{{1,3}}\s*серия){_RU_WB_R}",
    # Anime OVA / OAD / SP numbered episodes (e.g. "OAD 02", "OVA 01", "SP 03")
    rf"{_WB_L}(?:OVA|OAD|SP)\s*\d{{1,3}}(?:v\d)?{_WB_R}",
    # Bracketed 2-3 digit anime episode number (e.g. "[12]", "[01v2]"), excluding years & resolutions
    r"\[(?!(?:480|720)\])\d{2,3}(?:v\d)?\]",
]

_TV_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in (*_SEASON_PATTERNS, *_EPISODE_PATTERNS)
]

_TITLE_TAIL_ONLY_PATTERNS = [
    rf"\s+{_DASH_CHARS}\s+\d{{1,3}}(?:v\d)?\b",
    rf"\s*{_DASH_CHARS}?\s*\bSpecial\s*\d{{1,3}}(?:v\d)?\b",
    rf"\s*(?:{_DASH_CHARS}?\s*\b{_PACK_TOKEN}\s*)?\+\s*{_PACK_TOKEN}\b",
]

_TITLE_TAIL_RE = re.compile(
    "(?:"
    + "|".join(
        [
            *(rf"\s*{_DASH_CHARS}?\s*{p}" for p in (*_SEASON_PATTERNS, *_EPISODE_PATTERNS)),
            *_TITLE_TAIL_ONLY_PATTERNS,
        ]
    )
    + ").*$",
    re.IGNORECASE,
)

_RELEASE_NOISE_GROUPS: tuple[tuple[str, ...], ...] = (
    # Resolution / quality
    ("2160p", "1080p", "720p", "480p", "4k", "uhd", "fhd", "hd", "sd"),
    # Source / rip type
    ("bluray", "blu-ray", "bdrip", "bdremux", "brrip", "bd", "box", "web-dl", "webrip", "dvdrip", "dvd", "hdtv", "remux", "raw", "nondrm", "drm", "series"),
    # Video codec / color
    ("x264", "x265", r"h\.?264", r"h\.?265", "hevc", "avc", "xvid", "divx", "av1", r"(?:8|10|12)bits?", "hdr10?", "dv"),
    # Audio codec / channels
    ("aac", "ac3", "eac3", r"dts(?:-hd)?", "flac", "opus", "mp3", "truehd", "atmos", r"ddp?\d\.\d", r"5\.1", r"2\.0"),
    # Language / edition / pack tags
    (r"dual\s*audio", "multi", r"multi-?subs?", "vostfr", "vost", "vff", "vfq", "truefrench", "eng", "jpn", "kor", "sub", "subs", "dub", "dubbed", "repack", "proper", "extended", "unrated", r"directors?\.?cut", "complete", "batch", "pack", "ova", "oad", "specials?"),
)

_RELEASE_NOISE_RE = re.compile(
    r"\b(" + "|".join(tok for grp in _RELEASE_NOISE_GROUPS for tok in grp) + r")\b",
    re.IGNORECASE,
)

_RESOLUTION_DIM_RE = re.compile(r"\b\d{3,4}[xX]\d{3,4}\b")
_YEAR_RANGE_RE = re.compile(_YEAR_RANGE_PATTERN)
_YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)(?![xX]\d)")
_SQUARE_BRACKET_PATTERN = r"\[[^\]]*\]|【[^】]*】"
_SQUARE_BRACKET_CONTENT_RE = re.compile(r"\[([^\]]+)\]|【([^】]+)】")
_PAREN_PATTERN = r"[\(（]([^\)）]+)[\)）]"
_BRACKET_TAG_RE = re.compile(rf"{_SQUARE_BRACKET_PATTERN}|{_PAREN_PATTERN}")
_PAREN_CONTENT_RE = re.compile(_PAREN_PATTERN)
_PAREN_EXTRA_NOISE_RE = re.compile(
    r"\b(?:seasons?|episodes?|movies?|batch|audio|sub|subs|subbed|subtitles?|dub|dubbed|multi|dual|ongoing|audiobook|pilot|romaji|lrc)\b",
    re.IGNORECASE,
)
_PAREN_SEARCH_HINT_PREFIX_RE = re.compile(r"^(?:检索用|檢索用|검색용)\s*[:：]\s*")
_PAREN_NON_TITLE_ONLY_RE = re.compile(
    r"^(?:english|japanese|korean|chinese|french|german|spanish|italian|russian|multi|dual|movie|movies|ova|ovas|specials?|ongoing|audiobook|sub|subs|subbed|subtitles?|dub|dubbed|raw|bd|dvd|version|of|tv|drama|fixed|season|seasons|s\d+e\d+|소장|자막판?|더빙판?|우리말|무삭제|확장판|본편|완결|\d+|[+&,\s:-])+$",
    re.IGNORECASE,
)

# Detect explicit Season >= 2 markers (derived from the same templates) whose year is the season's air year, not series first_air_date
_LATER_SEASON_RE = re.compile(
    "(?:"
    + "|".join(
        [
            *(tpl.replace("{num}", _LATER_SEASON_NUM) for tpl in _NUMBERED_SEASON_TEMPLATES),
            _CJK_SEASON_TEMPLATE.replace("{num_cjk}", _LATER_CJK_SEASON_NUM),
        ]
    )
    + ")",
    re.IGNORECASE,
)
_SEASON_ONE_RANGE_RE = re.compile(
    rf"(?:{_WB_L}S0?1\s*[-~+&]\s*S?\d{{1,2}}{_WB_R}|{_WB_L}Seasons?\s*0?1\s*[-~+&]\s*\d{{1,2}}{_WB_R})",
    re.IGNORECASE,
)

# Cross-script & compound multi-language title helpers
_CJK_RANGE = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
_NON_CJK_LATIN_CYR = r"a-zA-Z\u00C0-\u024F\u0400-\u04FF"
_MULTI_TITLE_SPLIT_RE = re.compile(
    rf"\s*(?:\||｜|／)\s*"
    rf"|\s+/\s+"
    rf"|(?<=[{_CJK_RANGE}])/(?=[{_NON_CJK_LATIN_CYR}])"
    rf"|(?<=[{_NON_CJK_LATIN_CYR}])/(?=[{_CJK_RANGE}])"
    rf"|(?<=[{_CJK_RANGE}])_(?=[{_NON_CJK_LATIN_CYR}])"
    rf"|(?<=[{_NON_CJK_LATIN_CYR}])_(?=[{_CJK_RANGE}])"
)
_CORNER_QUOTE_RE = re.compile(r"[「『]([^」』]+)[」』]")
_SCRIPT_BOUNDARY_SPACE_RE = re.compile(
    rf"(?<=[{_CJK_RANGE}])\s+(?=[{_NON_CJK_LATIN_CYR}])"
    rf"|(?<=[{_NON_CJK_LATIN_CYR}0-9])\s+(?=[{_CJK_RANGE}])"
)

# Bracket block filters for bracket-structured releases like [Group][国漫][Title1][Title2][Movie][2026][HEVC]
_BRACKET_TECH_OR_LANG_RE = re.compile(
    r"^(?:"
    r"[0-9a-fA-F]{8}"  # CRC32 hash
    r"|v\d+(?:\.\d+)?"
    r"|\d{4}(?:[-~]\d{4})?"
    r"|\d{6}"  # YYMMDD date tag
    r"|gb|big5|chs|cht|jpn|eng|kor|rus|fre|ger|spa|ita|pt-br|multi(?:-language|-subs?)?|dual[- ]?audio|audio\s+only"
    r"|movie|movies|ova|oad|sp|bdmv|bdiso|bdrip|bdremux|webrip|web-dl|hevc|avc|flac(?:x\d+)?|aac(?:x\d+)?|opus|thd\+pcm|mkv|mp4|4k|2160p|1080p|720p|480p|fin|raw|batch|complete"
    r"|国漫|國漫|日漫|新番|剧场版|劇場版|正片|特典|合集|完结|完結|简繁|簡繁|简日|簡日|繁日|双语|雙語|内封|內封|内嵌|內嵌|外挂|外掛|简体|簡體|繁体|繁體"
    r")$",
    re.IGNORECASE,
)
_BRACKET_NOISE_SUBSTR_RE = re.compile(
    r"(?:简繁|簡繁|简日|簡日|繁日|双语|雙語|内封|內封|内嵌|內嵌|外挂|外掛|简体|簡體|繁体|繁體|特典|正片|下载地址|下載地址|字幕组|字幕組|pgs\b|10bit|8bit|hevc|x265|x264|bdrip|webrip|web-dl|bdremux|flac|opus|truehd|multi-?subs?|eng[- ]?subs?|dual[- ]?audio|complete|audio\s+only)",
    re.IGNORECASE,
)
_BRACKET_GROUP_SUFFIX_RE = re.compile(
    r"(?:-raws|-team|-subs?|-studio|subs?|字幕组|字幕組|压制|壓製)$",
    re.IGNORECASE,
)

# Reusable Unicode character-class building blocks (all scripts: Latin/accented, CJK, Hangul, Hindi, Arabic, etc.)
_UNICODE_WORD_CHARS = r"\w\u0300-\u036f\u0900-\u097f\u064b-\u065f\u30fc"
_TITLE_PUNCT_CHARS = r"'’&!?:.,·・！？：¡¿–— -"
_NON_TITLE_CHARS_RE = re.compile(rf"[^{_UNICODE_WORD_CHARS}{_TITLE_PUNCT_CHARS}]+|_")


def _count_unicode_letters(text: str) -> int:
    """Count Unicode letters (category L*) across all writing systems."""
    return sum(1 for ch in text if unicodedata.category(ch).startswith("L"))


def has_unicode_letters(text: str) -> bool:
    """Return True if text contains at least one Unicode letter (filters out pure-number names like '01')."""
    return _count_unicode_letters(str(text or "")) >= 1


def is_plausible_title(text: str) -> bool:
    """Return True if a cleaned fragment looks like a real title rather than a short tag/number."""
    s = str(text or "").strip()
    if not s:
        return False
    letters = _count_unicode_letters(s)
    # Case 1: Contains non-ASCII script letters (Korean, Japanese, Chinese, Hindi, Arabic, etc.) -> >= 2 letters
    if any(ord(ch) > 127 and unicodedata.category(ch).startswith("L") for ch in s):
        return letters >= 2
    # Case 2: Pure ASCII -> require >= 4 chars and >= 3 letters to filter out tags like DVD/BD/OVA/01
    return len(s) >= 4 and letters >= 3


def _clean_title_fragment(
    raw: str,
    *,
    strip_brackets: bool = False,
    cut_year: int | None = None,
    strip_year: bool = False,
    strip_paren_noise: bool = False,
) -> str:
    """Normalize a raw filename or parenthesized title fragment into a clean searchable title."""
    s = _RESOLUTION_DIM_RE.sub(" ", raw)
    if strip_brackets:
        s = _BRACKET_TAG_RE.sub(" ", s)
    # Case 1: Title already uses spaces -> keep dots as real punctuation (e.g. "Mr. Robot", "3.0+1.0")
    if " " in s.strip():
        s = re.sub(r"_+", " ", s)
    # Case 2: Dot-separated release name -> replace dots except decimal numbers (e.g. "2.5")
    else:
        s = re.sub(r"_+|(?<!\d)\.|(?<=\d)\.(?!\d)", " ", s)
    s = _TITLE_TAIL_RE.sub(" ", s)
    if cut_year is not None:
        s = re.sub(rf"(?<!\d){cut_year}(?!\d).*$", " ", s)
    elif strip_year:
        s = _YEAR_RANGE_RE.sub(" ", s)
        s = _YEAR_RE.sub(" ", s)
    s = _RELEASE_NOISE_RE.sub(" ", s)
    if strip_paren_noise:
        s = _PAREN_EXTRA_NOISE_RE.sub(" ", s)
        s = _NON_TITLE_CHARS_RE.sub(" ", s)
    s = re.sub(rf"\s*{_DASH_CHARS}+\s*$", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -_+")


def _glob_to_regex(pattern: str) -> str:
    """Convert a safe glob supporting only '*' and '?' wildcards (literal '[' / ']') to a regex string."""
    parts: list[str] = []
    for ch in pattern:
        if ch == "*":
            parts.append(".*")
        elif ch == "?":
            parts.append(".")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def compile_adult_patterns(keywords: list[str]) -> list[re.Pattern[str]]:
    """Compile user-editable adult keywords (plain text, '*'/'?' globs, or '/regex/') into regex patterns."""
    compiled: list[re.Pattern[str]] = []
    for raw in keywords:
        token = str(raw).strip()
        if not token:
            continue
        try:
            # Case 1: Regex literal wrapped in '/.../'
            if len(token) >= 2 and token.startswith("/") and token.endswith("/"):
                expr = token[1:-1].strip()
                if expr:
                    compiled.append(re.compile(expr, re.IGNORECASE))
            # Case 2: Safe glob wildcard ('*' / '?'; brackets treated literally)
            elif "*" in token or "?" in token:
                compiled.append(re.compile(_glob_to_regex(token), re.IGNORECASE))
            # Case 3: ASCII alphanumeric keyword -> apply word boundaries to avoid substring false positives
            elif re.fullmatch(r"[a-zA-Z0-9 _-]+", token):
                compiled.append(re.compile(rf"{_WB_L}{re.escape(token)}{_WB_R}", re.IGNORECASE))
            # Case 4: Non-ASCII / symbol keyword -> literal case-insensitive match
            else:
                compiled.append(re.compile(re.escape(token), re.IGNORECASE))
        except re.error:
            continue
    return compiled


@lru_cache(maxsize=1)
def _compile_adult_patterns_cached(keywords: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    """Cached regex compilation for user-editable adult keyword lists."""
    return tuple(compile_adult_patterns(list(keywords)))


_ADULT_PATTERNS = _compile_adult_patterns_cached(tuple(DEFAULT_ADULT_KEYWORDS))


def adult_patterns_for(keywords: list[str] | None = None) -> tuple[re.Pattern[str], ...]:
    """Return compiled adult-guard patterns. None uses built-in defaults; a list (even empty) replaces them."""
    if keywords is None:
        return _ADULT_PATTERNS
    return _compile_adult_patterns_cached(tuple(keywords))


def name_matches_adult_patterns(name: str, patterns: tuple[re.Pattern[str], ...] | list[re.Pattern[str]]) -> bool:
    """Return True if `name` matches any compiled adult pattern, including an underscore-to-space copy."""
    normalized = name.replace("_", " ") if "_" in name else ""
    return any(p.search(name) or (normalized and p.search(normalized)) for p in patterns)


def is_adult_suspect(name: str, keywords: list[str] | None = None) -> bool:
    """Return True if the filename matches built-in or custom adult guard patterns.

    Also tests an underscore-to-space copy so concise \\b regexes match tokens like _RJ123456_ or fc2_ppv.
    Kept as a module-level helper for standalone use, unit tests, and the CLI; parser instances compile
    patterns once at construction and match through name_matches_adult_patterns.
    """
    return name_matches_adult_patterns(name, adult_patterns_for(keywords))


_SPLIT_MOVIE_PART_RE = re.compile(
    rf"{_WB_L}(?:cd|disc|disk|part|pt)[-_. ]?[1-9](?![0-9a-zA-Z])",
    re.IGNORECASE,
)


def is_split_movie_files(filenames: list[str]) -> bool:
    """Return True when 2+ video files look like a multi-part movie (CD1/CD2, Disc1/Disc2, Part1/Part2) rather than TV episodes."""
    if len(filenames) < 2:
        return False
    return all(_SPLIT_MOVIE_PART_RE.search(fn) and not has_tv_pattern(fn) for fn in filenames)


def has_tv_pattern(name: str) -> bool:
    """Return True if the filename contains an episodic / TV series marker."""
    return any(p.search(name) for p in _TV_PATTERNS)


_SUBTITLE_LANG_TAG_RE = re.compile(
    r"\.(?:scjp|tcjp|jpsc|jptc|sc|tc|chs|cht|jpn?|ja|kor?|kr|eng?|en|fre?|fr|ger?|de|spa?|es|ita?|it|rus?|ru|zh(?:-cn|-tw|-hans|-hant)?|cn|tw|default|forced|sdh|hi|cc)$",
    re.IGNORECASE,
)


def _strip_video_ext(name: str, video_exts: set[str] | frozenset[str] | None = None) -> str:
    exts = video_exts if video_exts is not None else DEFAULT_VIDEO_EXTENSIONS
    suf = Path(name).suffix.lower()
    if suf in exts:
        return Path(name).stem
    if suf in DEFAULT_SUBTITLE_EXTENSIONS:
        stem = Path(name).stem
        while True:
            stripped = _SUBTITLE_LANG_TAG_RE.sub("", stem)
            if stripped == stem:
                break
            stem = stripped
        return stem
    return name


def parse_year(name: str, video_exts: set[str] | frozenset[str] | None = None) -> int | None:
    """Extract the most likely release year (1900-2099) from a media filename, ignoring resolutions.

    For year ranges like '1994–2004' (complete TV series), prefer the start year (first air date).
    For single later seasons (e.g. 'Season 3 (2013)'), omit the year since it reflects Season N rather than series first_air_date.
    """
    stem = _strip_video_ext(name, video_exts)
    no_dims = _RESOLUTION_DIM_RE.sub(" ", stem)
    range_match = _YEAR_RANGE_RE.search(no_dims)
    if range_match:
        return int(range_match.group(1))
    if _LATER_SEASON_RE.search(no_dims) and not _SEASON_ONE_RANGE_RE.search(no_dims):
        return None
    years = _YEAR_RE.findall(no_dims)
    return int(years[-1]) if years else None


def _extract_paren_titles(name: str) -> list[str]:
    """Extract plausible alternate titles from () / （） groups, filtering out release/year/season tags."""
    candidates: list[str] = []
    for raw in _PAREN_CONTENT_RE.findall(name):
        # Case 1: Strip CJK search-hint prefix (e.g. "检索用：偏要喜欢你")
        frag = _PAREN_SEARCH_HINT_PREFIX_RE.sub("", raw).strip()
        # Case 2: If followed by comma/semicolon release metadata (e.g. "Title, Dual-Audio, Multi-Subs"), keep leading title clause
        if "," in frag or ";" in frag:
            head, tail = re.split(r"[,;]", frag, maxsplit=1)
            if _PAREN_EXTRA_NOISE_RE.search(tail) or _RELEASE_NOISE_RE.search(tail):
                frag = head.strip()
        if not frag or _PAREN_NON_TITLE_ONLY_RE.fullmatch(frag):
            continue
        s = _clean_title_fragment(frag, strip_year=True, strip_paren_noise=True)
        if is_plausible_title(s):
            candidates.append(s)
    return candidates


def _is_bracket_noise_tag(raw: str) -> bool:
    """Return True if a [...] block is a technical, language, hash, or subtitle tag rather than a title."""
    s = raw.strip()
    if not s:
        return True
    if _BRACKET_TECH_OR_LANG_RE.fullmatch(s):
        return True
    if _BRACKET_NOISE_SUBSTR_RE.search(s):
        return True
    cleaned = _clean_title_fragment(s, strip_year=True)
    return not is_plausible_title(cleaned)


def _extract_bracket_titles(stem: str, year: int | None) -> list[str]:
    """Extract title candidates from bracket-structured releases like [Group][国漫][Title1][Title2][Movie][2026]."""
    non_noise: list[str] = []
    for m in _SQUARE_BRACKET_CONTENT_RE.finditer(stem):
        content = (m.group(1) or m.group(2) or "").strip()
        if not content or _is_bracket_noise_tag(content):
            continue
        non_noise.append(content)
    if not non_noise:
        return []
    # Skip leading release group block when followed by one or more title blocks
    if len(non_noise) >= 2 and (
        _BRACKET_GROUP_SUFFIX_RE.search(non_noise[0])
        or not _MULTI_TITLE_SPLIT_RE.search(non_noise[0])
    ):
        # Heuristic: in bracket-only releases ([Group][Title]...), the first non-tech bracket is the fansub/ripper group
        # unless it already contains a multi-title delimiter or has 3+ spaces (sentence-length title)
        if "   " not in non_noise[0] and len(non_noise[0].split()) <= 3:
            non_noise = non_noise[1:]
    out: list[str] = []
    for block in non_noise:
        parts = [p.strip() for p in _MULTI_TITLE_SPLIT_RE.split(block) if p.strip()]
        for part in parts:
            cleaned = _clean_title_fragment(part, strip_brackets=True, cut_year=year)
            if is_plausible_title(cleaned):
                out.append(cleaned)
    return out


def _extract_corner_quote_titles(text: str, year: int | None) -> list[str]:
    """Extract titles enclosed in Japanese/Chinese corner brackets 「...」 or 『...』."""
    out: list[str] = []
    for raw in _CORNER_QUOTE_RE.findall(text):
        cleaned = _clean_title_fragment(raw, strip_brackets=True, cut_year=year)
        if is_plausible_title(cleaned):
            out.append(cleaned)
    return out


def _extract_script_split_titles(text: str, year: int | None) -> list[str]:
    """Split space-separated Latin and CJK title runs into additional individual candidates."""
    parts = [p.strip() for p in _SCRIPT_BOUNDARY_SPACE_RE.split(text) if p.strip()]
    if len(parts) < 2:
        return []
    out: list[str] = []
    for part in parts:
        cleaned = _clean_title_fragment(part, strip_brackets=True, cut_year=year)
        if is_plausible_title(cleaned) and not _BRACKET_TECH_OR_LANG_RE.fullmatch(cleaned):
            out.append(cleaned)
    return out


def parse_titles(
    name: str,
    video_exts: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Extract ordered, deduplicated title candidates from release filenames.

    Supports pipe/slash/cross-script-underscore multi-titles, bracket-structured releases,
    corner-quoted titles (「...」/『...』), space-separated Latin+CJK runs, and parenthesized alternates.
    """
    stem = _strip_video_ext(name, video_exts)
    year = parse_year(name, video_exts)

    titles: list[str] = []
    seen: set[str] = set()

    def _add(cand: str) -> None:
        key = cand.lower()
        if cand and key not in seen:
            seen.add(key)
            titles.append(cand)

    stem_no_brackets = _BRACKET_TAG_RE.sub(" ", stem)

    # Case 1: Pipe, slash, or cross-script ('/' or '_') delimited multi-language release titles
    parts = [p.strip() for p in _MULTI_TITLE_SPLIT_RE.split(stem_no_brackets) if p.strip()]
    if len(parts) >= 2:
        for part in parts:
            cleaned = _clean_title_fragment(part, strip_brackets=True, cut_year=year)
            if is_plausible_title(cleaned):
                _add(cleaned)

    # Case 2: Corner-quoted titles (e.g. 剧场版「BanG Dream! ...」 or 『最終楽章 響け! ユーフォニアム』)
    for quoted in _extract_corner_quote_titles(stem_no_brackets, year):
        _add(quoted)

    # Case 3: Standard single-title cleaning on text outside brackets
    outside_primary = _clean_title_fragment(stem, strip_brackets=True, cut_year=year)
    if not titles and is_plausible_title(outside_primary):
        _add(outside_primary)

    # Case 4: Space-separated Latin + CJK duplicate titles (e.g. "Seitokai Yakuindomo Movie 2 劇場版 生徒会役員共")
    if outside_primary and is_plausible_title(outside_primary):
        for chunk in _extract_script_split_titles(outside_primary, year):
            _add(chunk)

    # Case 5: Bracket-structured releases where titles live inside [...] blocks (e.g. [GM-Team][国漫][Title1][Title2])
    if not titles:
        for btitle in _extract_bracket_titles(stem, year):
            _add(btitle)

    # Case 6: Last-resort fallback if everything was stripped
    if not titles:
        _add(outside_primary or stem)

    # Case 7: Parenthesized alternate titles (e.g. "(Spice and Wolf)", "(新劇場版 銀魂, Multi-Subs)")
    for alt in _extract_paren_titles(name):
        _add(alt)
    return titles


@dataclass
class TitleParseResult:
    """Common title-parser output: titles, year, TV flag, season/episode, special/OVA flag, and adult suspect."""

    titles: list[str]
    year: int | None = None
    is_tv: bool = False
    season: int | None = None
    episode: int | None = None
    episode_end: int | None = None
    is_special: bool = False
    episode_hint: str = ""
    adult_suspect: bool = False


# Explicit SxxEyy (optionally multi-episode S01E01-E02)
_RE_SXXEXX = re.compile(
    r"(?<![A-Za-z0-9])S(?P<s>\d{1,2})[\s._-]*E(?P<e1>\d{1,3})(?:[\s._-]*-?[\s._-]*E?(?P<e2>\d{1,3}))?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Alternate 1x02 notation
_RE_NXNN = re.compile(r"(?<![A-Za-z0-9])(?P<s>\d{1,2})x(?P<e>\d{1,3})(?![A-Za-z0-9])", re.IGNORECASE)
# Season hint in parent directory names
_RE_DIR_SEASON = re.compile(
    r"(?:^|[\s._\-\[\(])(?:Season[\s._-]*|S)(?P<s>\d{1,2})(?:$|[\s._\-\]\)])"
    r"|(?P<ord>\d)(?:st|nd|rd|th)\s*Season"
    r"|第(?P<cjk>[0-9一二三四五六七八九十]+)[季期]",
    re.IGNORECASE,
)
# Ambiguous / special / extra keywords that must NEVER be guessed as regular SxxEyy
_RE_SPECIAL_OR_EXTRA = re.compile(
    r"(?:^|[\s._\-\[\(\/])("
    r"SP\d*|OVA\d*|OAD\d*|OAV\d*|Specials?|Extras?|Bonus|Menus?|NCOP\d*|NCED\d*|"
    r"OP\d*|ED\d*|PV\d*|CM\d*|Trailers?|Teasers?|Featurettes?|Shorts?|Mini|Preview"
    r")(?:$|[\s._\-\]\)\/])",
    re.IGNORECASE,
)
# Standalone single-letter "S" directory (e.g. "S/Umaru-chan S - 01.mkv")
_RE_SINGLE_S_DIR = re.compile(r"(?:^|/)S(?:/|$)")
# Anime / standalone episode numbers when no explicit SxxEyy exists
_RE_STANDALONE_EP = re.compile(
    r"(?:[\s._\-]+(?:EP?|#)\s*(?P<ep1>\d{1,3})(?![0-9pPiI])"
    r"|(?:\s+-\s+|\[)(?P<ep2>\d{2,3})(?:v\d)?(?:\s*[\]\(\s._\-]|$)"
    r"|第\s*(?P<ep3>\d{1,3})\s*[話话集]"
    r"|제\s*(?P<ep4>\d{1,3})\s*화)",
    re.IGNORECASE,
)
# Space-separated 2-3 digit episode number before bracketed metadata or end of stem
# e.g. "[Beatrice-Raws] Kemono Friends 01 [BDRip 1920x1080 x264 FLAC]" or "Kemono Friends 01"
_RE_SPACE_NUM_EP = re.compile(
    r"\s+(?P<ep>\d{2,3})(?:v\d)?(?=\s*[\[\(]|$)",
    re.IGNORECASE,
)
# Tokenized space-delimited number candidate for folder-context episode detection
_RE_CONTEXT_NUM = re.compile(r"(?<=\s)(\d{1,3})(?:v\d)?(?=\s|$)", re.IGNORECASE)

_CJK_NUM_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_EXCLUDED_EP_NUMS = {480, 576, 720, 1080, 2160, 264, 265}


def _normalize_rel_path(name: str) -> str:
    return str(name or "").replace("\\", "/").strip("/")


def _basename_for_parse(name: str) -> str:
    """Use the filename segment so parent folders do not leak into title/year/TV parsing."""
    norm = _normalize_rel_path(name)
    return norm.rsplit("/", 1)[-1] if norm else str(name or "")


def is_special_or_extra_path(rel_posix: str) -> bool:
    """Return True when a relative path looks like a special, OVA, extra, or single-letter S folder."""
    norm = _normalize_rel_path(rel_posix)
    if not norm:
        return False
    return bool(_RE_SINGLE_S_DIR.search(norm) or _RE_SPECIAL_OR_EXTRA.search(norm))


def extract_dir_season(rel_posix: str) -> int | None:
    """Extract an unambiguous season number from parent directory segments."""
    parts = _normalize_rel_path(rel_posix).split("/")[:-1]
    for seg in reversed(parts):
        m = _RE_DIR_SEASON.search(seg)
        if not m:
            continue
        if m.group("s"):
            return int(m.group("s"))
        if m.group("ord"):
            return int(m.group("ord"))
        cjk = m.group("cjk")
        if cjk:
            if cjk.isdigit():
                return int(cjk)
            if cjk in _CJK_NUM_MAP:
                return _CJK_NUM_MAP[cjk]
    return None


def detect_episode_hint(rel_posix: str) -> str:
    """Detect an unambiguous Plex episode hint (e.g. 'S01E02') from a relative video path.

    Returns '' for specials, OVAs, extras, or ambiguous filenames (never guesses special numbering).
    Parent directory segments in rel_posix supply season context when the filename has only an episode number.
    """
    norm = _normalize_rel_path(rel_posix)
    if not norm:
        return ""

    # Never auto-guess specials, OVAs, OADs, extras, or single-letter 'S/' short folders
    if is_special_or_extra_path(norm):
        return ""

    fname = norm.rsplit("/", 1)[-1]
    stem = Path(fname).stem

    # Case 1: Explicit SxxEyy in filename
    m = _RE_SXXEXX.search(stem)
    if m:
        s_num = int(m.group("s"))
        e1 = int(m.group("e1"))
        e2 = m.group("e2")
        if s_num == 0:
            # S00Exx is Specials -> leave for explicit mapping unless already unambiguous S00E01
            return f"S00E{e1:02d}"
        if e2:
            return f"S{s_num:02d}E{e1:02d}-E{int(e2):02d}"
        return f"S{s_num:02d}E{e1:02d}"

    # Case 2: Alternate 1x02 in filename
    m_x = _RE_NXNN.search(stem)
    if m_x:
        s_num = int(m_x.group("s"))
        e_num = int(m_x.group("e"))
        if s_num > 0:
            return f"S{s_num:02d}E{e_num:02d}"

    # Case 3: Standalone episode number (e.g. '- 12', '[12]', 'EP05') combined with parent season or Season 1
    m_ep = _RE_STANDALONE_EP.search(stem)
    if m_ep:
        raw_ep = m_ep.group("ep1") or m_ep.group("ep2") or m_ep.group("ep3") or m_ep.group("ep4")
        if raw_ep:
            ep_num = int(raw_ep)
            if ep_num > 0 and ep_num not in _EXCLUDED_EP_NUMS and not (1900 <= ep_num <= 2099):
                season_num = extract_dir_season(norm) or 1
                return f"S{season_num:02d}E{ep_num:02d}"

    # Case 4: Space-separated 2-3 digit episode before bracketed tags or end of stem
    # e.g. "[Beatrice-Raws] Kemono Friends 01 [BDRip 1920x1080 x264 FLAC]" or "Show 01"
    space_matches = list(_RE_SPACE_NUM_EP.finditer(stem))
    for m_sp in reversed(space_matches):
        ep_num = int(m_sp.group("ep"))
        if ep_num > 0 and ep_num not in _EXCLUDED_EP_NUMS and not (1900 <= ep_num <= 2099):
            season_num = extract_dir_season(norm) or 1
            return f"S{season_num:02d}E{ep_num:02d}"

    return ""


def detect_contextual_episodes(rel_files: list[str], already_detected: dict[str, str]) -> dict[str, str]:
    """Detect space-delimited episode numbers with trailing subtitles using sibling filenames in the same folder.

    Example: "Show 01 Savanna.mkv" and "Show 02 Jungle.mkv" share the prefix "show" with varying numbers,
    so they are confidently detected as S01E01 and S01E02 without false-positiving fixed title numbers.
    """
    by_dir: dict[str, list[str]] = {}
    for rel in rel_files:
        if already_detected.get(rel):
            continue
        if is_special_or_extra_path(rel):
            continue
        dir_group = rel.rsplit("/", 1)[0] if "/" in rel else ""
        by_dir.setdefault(dir_group, []).append(rel)

    detected: dict[str, str] = {}
    for _dir_group, group_files in by_dir.items():
        if len(group_files) < 2:
            continue
        # Map normalized prefix -> list of (rel_path, ep_num)
        prefix_groups: dict[str, list[tuple[str, int]]] = {}
        for rel in group_files:
            stem = Path(rel.rsplit("/", 1)[-1]).stem
            for m in _RE_CONTEXT_NUM.finditer(stem):
                ep_num = int(m.group(1))
                if ep_num <= 0 or ep_num in _EXCLUDED_EP_NUMS or (1900 <= ep_num <= 2099):
                    continue
                prefix = stem[: m.start()].strip().lower()
                if len(prefix) < 2:
                    continue
                prefix_groups.setdefault(prefix, []).append((rel, ep_num))
                break  # First valid space-delimited number after prefix

        for _prefix, items in prefix_groups.items():
            distinct_nums = {num for _, num in items}
            if len(items) >= 2 and len(distinct_nums) >= 2:
                for rel, ep_num in items:
                    if rel not in detected:
                        season_num = extract_dir_season(rel) or 1
                        detected[rel] = f"S{season_num:02d}E{ep_num:02d}"
    return detected


def _season_episode_from_hint(hint: str) -> tuple[int | None, int | None, int | None]:
    """Split a Plex episode hint into (season, episode, episode_end)."""
    val = str(hint or "").strip().upper()
    if not val:
        return None, None, None
    m = _RE_SXXEXX.match(val)
    if not m:
        return None, None, None
    season = int(m.group("s"))
    episode = int(m.group("e1"))
    e2 = m.group("e2")
    return season, episode, int(e2) if e2 else None


def parse(
    name: str,
    video_exts: set[str] | frozenset[str] | None = None,
    inner_name: str | None = None,
) -> TitleParseResult:
    """Parse titles, year, TV flag, season/episode, special/OVA status, and adult suspect in one call.

    Folder context is carried on `name` itself: pass a relative POSIX path (e.g. 'Season 2/Show - 05.mkv')
    so parent directory segments can supply the season. Sibling-file detection is a separate folder pass
    (`parse_folder`) because one filename cannot see the other files in the same directory.
    `inner_name` is accepted for Title Parser interface compatibility and is unused by the built-in parser.
    Adult detection uses built-in default patterns only; parser instances inject user keywords at creation.
    """
    del inner_name  # Built-in parse_titles/parse_year/has_tv_pattern historically ignore inner_name.
    file_name = _basename_for_parse(name)
    titles = parse_titles(file_name, video_exts)
    year = parse_year(file_name, video_exts)
    is_tv = has_tv_pattern(file_name)
    hint = detect_episode_hint(name)
    season, episode, episode_end = _season_episode_from_hint(hint)
    if season is None:
        season = extract_dir_season(name)
    return TitleParseResult(
        titles=titles,
        year=year,
        is_tv=is_tv,
        season=season,
        episode=episode,
        episode_end=episode_end,
        is_special=is_special_or_extra_path(name),
        episode_hint=hint,
        adult_suspect=is_adult_suspect(name),
    )


def parse_folder(
    rel_files: list[str],
    *,
    skip: set[str] | frozenset[str] | None = None,
    video_exts: set[str] | frozenset[str] | None = None,
) -> dict[str, TitleParseResult]:
    """Parse each relative path, then fill sibling-context episode hints for files that still have none.

    `skip` marks files that must not be auto-detected (for example sample clips). Sibling context is
    applied only within the same parent directory, matching the previous plexmatch folder pass.
    """
    skipped = {str(p).replace("\\", "/").strip("/") for p in (skip or set()) if str(p).strip()}
    results: dict[str, TitleParseResult] = {}
    already: dict[str, str] = {}
    for rel in rel_files:
        key = str(rel).replace("\\", "/").strip("/")
        if key in skipped:
            parsed = parse(key, video_exts)
            results[rel] = replace(parsed, season=None, episode=None, episode_end=None, episode_hint="")
            already[key] = ""
            continue
        parsed = parse(key, video_exts)
        results[rel] = parsed
        already[key] = parsed.episode_hint

    ctx_hints = detect_contextual_episodes(
        [str(rel).replace("\\", "/").strip("/") for rel in rel_files if str(rel).replace("\\", "/").strip("/") not in skipped],
        already,
    )
    for rel, parsed in list(results.items()):
        key = str(rel).replace("\\", "/").strip("/")
        hint = ctx_hints.get(key, "")
        if not hint or parsed.episode_hint:
            continue
        season, episode, episode_end = _season_episode_from_hint(hint)
        results[rel] = replace(
            parsed,
            season=season,
            episode=episode,
            episode_end=episode_end,
            episode_hint=hint,
        )
    return results


_BONUS_VIDEO_RE = re.compile(
    rf"{_WB_L}(?:sample|trailer|teaser|ncop\d*|nced\d*|pv\d*|cm\d*|menu|bonus|extras?|featurettes?|creditless|preview|rarbg){_WB_R}",
    re.IGNORECASE,
)

_TINY_CLIP_MAX_BYTES = 50 * 1024 * 1024  # 50 MB
_TINY_CLIP_RATIO = 0.05  # < 5% of the largest main video file


def count_main_video_files(
    path: Path,
    video_exts: set[str] | frozenset[str] | None = None,
    *,
    exclude: frozenset[str] = frozenset(),
) -> int:
    """Count main feature/episode video files, excluding bonus/sample clips and tiny tracker bumpers (<5% & <50 MB)."""
    exts = video_exts if video_exts is not None else DEFAULT_VIDEO_EXTENSIONS
    if path.is_file():
        return 1 if path.suffix.lower() in exts else 0
    if not path.is_dir():
        return 0

    all_videos: list[tuple[int, str]] = []
    non_bonus: list[tuple[int, str]] = []
    for root, _, files in os.walk(path):
        rel_dir = "" if Path(root) == path else str(Path(root).relative_to(path))
        dir_is_bonus = bool(rel_dir and _BONUS_VIDEO_RE.search(rel_dir))
        for fn in files:
            if Path(fn).suffix.lower() not in exts:
                continue
            fp = Path(root) / fn
            if exclude and fp.relative_to(path).as_posix() in exclude:
                continue
            try:
                size = fp.stat().st_size
            except OSError:
                size = 0
            all_videos.append((size, fn))
            if not dir_is_bonus and not _BONUS_VIDEO_RE.search(fn):
                non_bonus.append((size, fn))

    if not all_videos:
        return 0
    candidates = non_bonus if non_bonus else all_videos
    if len(candidates) <= 1:
        return len(candidates)

    max_size = max(sz for sz, _ in candidates)
    if max_size <= 0:
        return len(candidates)

    # Filter out tiny promo/bumper clips (e.g. 1 MB RARBG.COM.mp4 next to a 2.8 GB movie)
    main = [
        (sz, fn)
        for sz, fn in candidates
        if not (sz < _TINY_CLIP_MAX_BYTES and sz < max_size * _TINY_CLIP_RATIO)
    ]
    return len(main) if main else len(candidates)


def collect_representative_video_names(
    path: Path,
    video_exts: set[str] | frozenset[str] | None = None,
    *,
    max_depth: int = 2,
    limit: int = 5,
    exclude: frozenset[str] = frozenset(),
) -> list[str]:
    """Return up to `limit` main video filenames inside a directory, excluding bonus/sample clips and sorted by size desc."""
    if not path.is_dir():
        return []
    exts = video_exts if video_exts is not None else DEFAULT_VIDEO_EXTENSIONS
    all_videos: list[tuple[int, str]] = []
    main_videos: list[tuple[int, str]] = []
    base_parts = len(path.parts)

    for root, dirs, files in os.walk(path):
        depth = len(Path(root).parts) - base_parts
        if depth >= max_depth:
            dirs[:] = []
        rel_dir = "" if depth == 0 else str(Path(root).relative_to(path))
        dir_is_bonus = bool(rel_dir and _BONUS_VIDEO_RE.search(rel_dir))
        for fn in files:
            if Path(fn).suffix.lower() not in exts:
                continue
            full = Path(root) / fn
            if exclude and full.relative_to(path).as_posix() in exclude:
                continue
            try:
                size = full.stat().st_size
            except OSError:
                size = 0
            all_videos.append((size, fn))
            if not dir_is_bonus and not _BONUS_VIDEO_RE.search(fn):
                main_videos.append((size, fn))

    chosen = main_videos if main_videos else all_videos
    chosen.sort(key=lambda item: (-item[0], item[1].lower()))
    return [fn for _, fn in chosen[:limit]]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 title_parser.py <filename> [filename ...]", file=sys.stderr)
        sys.exit(2)
    for arg in sys.argv[1:]:
        parsed = parse(arg)
        print(
            json.dumps(
                {
                    "input": arg,
                    "titles": parsed.titles,
                    "year": parsed.year,
                    "tv_pattern": parsed.is_tv,
                    "adult_suspect": parsed.adult_suspect,
                    "season": parsed.season,
                    "episode": parsed.episode,
                    "episode_end": parsed.episode_end,
                    "is_special": parsed.is_special,
                    "episode_hint": parsed.episode_hint,
                },
                ensure_ascii=False,
            )
        )
