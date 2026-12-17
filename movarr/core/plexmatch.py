"""Generalized .plexmatch episode hint detection, safe merge, and rendering helpers."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

from .media_meta import read_meta

log = logging.getLogger("movarr")

DEFAULT_VIDEO_EXTENSIONS = frozenset(
    {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".wmv", ".ts", ".m2ts", ".webm", ".flv", ".mpg", ".mpeg"}
)

MANAGED_EPISODES_START = "# --- movarr:episodes:start ---"
MANAGED_EPISODES_END = "# --- movarr:episodes:end ---"
MANAGED_EPISODES_NOTE_1 = "# Managed by Movarr — do not edit inside this block."
MANAGED_EPISODES_NOTE_2 = "# Edit episode mappings in Movarr WebUI (History -> .plexmatch)."
CUSTOM_RULES_HINT = "# Add custom rules below this line to override Movarr entries."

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
# Valid Plex episode hint code (e.g. S01E02, S01E01-E02, SP01, S00E01)
_RE_VALID_HINT = re.compile(
    r"^(?:S\d{1,2}E\d{1,3}(?:-E?\d{1,3})?|SP\d{1,3})$",
    re.IGNORECASE,
)

_CJK_NUM_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_EXCLUDED_EP_NUMS = {480, 576, 720, 1080, 2160, 264, 265}


def normalize_episode_hint(raw: str) -> str:
    """Normalize a Plex episode hint code (e.g. 's1e2' -> 'S01E02', 'sp1' -> 'SP01'). Returns '' if invalid."""
    val = str(raw or "").strip()
    if not val:
        return ""
    if not _RE_VALID_HINT.match(val):
        return ""
    upper = val.upper()
    if upper.startswith("SP"):
        num = int(upper[2:])
        return f"SP{num:02d}"
    m = _RE_SXXEXX.match(upper)
    if not m:
        return upper
    s_num = int(m.group("s"))
    e1 = int(m.group("e1"))
    e2 = m.group("e2")
    if e2:
        return f"S{s_num:02d}E{e1:02d}-E{int(e2):02d}"
    return f"S{s_num:02d}E{e1:02d}"


def _extract_dir_season(rel_posix: str) -> int | None:
    """Extract an unambiguous season number from parent directory segments."""
    parts = rel_posix.split("/")[:-1]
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
    """
    norm = rel_posix.replace("\\", "/").strip("/")
    if not norm:
        return ""

    # Never auto-guess specials, OVAs, OADs, extras, or single-letter 'S/' short folders
    if _RE_SINGLE_S_DIR.search(norm) or _RE_SPECIAL_OR_EXTRA.search(norm):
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
                season_num = _extract_dir_season(norm) or 1
                return f"S{season_num:02d}E{ep_num:02d}"

    return ""


def scan_folder_video_files(
    target_dir: Path,
    *,
    video_exts: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Return sorted relative POSIX paths of all video files inside target_dir."""
    if not target_dir.is_dir():
        return []
    exts = {e.lower() for e in (video_exts or DEFAULT_VIDEO_EXTENSIONS)}
    found: list[str] = []
    for root, dirs, files in os.walk(target_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        rpath = Path(root)
        for fn in sorted(files):
            if fn.startswith("."):
                continue
            fp = rpath / fn
            if fp.suffix.lower() not in exts:
                continue
            try:
                rel = fp.relative_to(target_dir).as_posix()
            except ValueError:
                continue
            found.append(rel)
    found.sort(key=lambda s: s.lower())
    return found


def build_episode_mapping_entries(
    target_dir: Path,
    *,
    manual_overrides: dict[str, str] | None = None,
    video_exts: set[str] | frozenset[str] | None = None,
) -> list[dict[str, str]]:
    """Build per-file episode mapping state combining auto-detection and .movarr.json overrides."""
    if manual_overrides is None:
        meta = read_meta(target_dir) or {}
        raw_map = meta.get("plexmatch_episodes")
        manual_overrides = raw_map if isinstance(raw_map, dict) else {}

    norm_manual: dict[str, str] = {}
    for k, v in manual_overrides.items():
        rk = str(k).replace("\\", "/").strip("/")
        if rk:
            norm_manual[rk] = str(v or "").strip()

    rel_files = scan_folder_video_files(target_dir, video_exts=video_exts)
    entries: list[dict[str, str]] = []
    for rel in rel_files:
        auto_hint = detect_episode_hint(rel)
        dir_group = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if rel in norm_manual:
            raw_override = norm_manual[rel]
            eff = normalize_episode_hint(raw_override) if raw_override else ""
            source = "manual" if eff else "unmapped"
            manual_val = eff
        else:
            eff = auto_hint
            source = "auto" if eff else "unmapped"
            manual_val = ""
        entries.append(
            {
                "rel_path": rel,
                "dir_group": dir_group,
                "auto_hint": auto_hint,
                "manual_hint": manual_val,
                "effective_hint": eff,
                "source": source,
            }
        )
    return entries


def extract_custom_plexmatch_lines(existing_content: str) -> list[str]:
    """Extract user-authored custom lines outside Movarr's header and managed episode block."""
    custom_lines: list[str] = []
    if not existing_content:
        return custom_lines
    in_managed_block = False
    for raw_line in existing_content.splitlines():
        stripped = raw_line.strip()
        if stripped == MANAGED_EPISODES_START:
            in_managed_block = True
            continue
        if stripped == MANAGED_EPISODES_END:
            in_managed_block = False
            continue
        if in_managed_block:
            continue
        if stripped == CUSTOM_RULES_HINT:
            continue
        lower = stripped.lower()
        if lower.startswith(("title:", "tmdbid:", "imdbid:")):
            continue
        if stripped:
            custom_lines.append(raw_line.rstrip())
    return custom_lines


def build_plexmatch_content(
    *,
    title: str,
    tmdb_id: int | None = None,
    imdb_id: str | None = None,
    episode_entries: list[dict[str, str]] | None = None,
    existing_content: str = "",
) -> str:
    """Render .plexmatch content placing Movarr's managed block BEFORE custom lines (Plex uses last-one-wins)."""
    clean_imdb = str(imdb_id or "").strip()
    header_lines = [f"title: {title}"]
    if tmdb_id:
        header_lines.append(f"tmdbid: {tmdb_id}")
    if clean_imdb:
        header_lines.append(f"imdbid: {clean_imdb}")

    custom_lines = extract_custom_plexmatch_lines(existing_content)

    mapped_ep_lines: list[str] = []
    for entry in episode_entries or []:
        eff = str(entry.get("effective_hint") or "").strip()
        rel = str(entry.get("rel_path") or "").strip()
        if eff and rel:
            mapped_ep_lines.append(f"ep: {eff}: {rel}")

    out_lines: list[str] = list(header_lines)
    if mapped_ep_lines:
        out_lines.append("")
        out_lines.append(MANAGED_EPISODES_START)
        out_lines.append(MANAGED_EPISODES_NOTE_1)
        out_lines.append(MANAGED_EPISODES_NOTE_2)
        out_lines.extend(mapped_ep_lines)
        out_lines.append(MANAGED_EPISODES_END)
        out_lines.append(CUSTOM_RULES_HINT)
    if custom_lines:
        out_lines.append("")
        out_lines.extend(custom_lines)

    return "\n".join(out_lines) + "\n"
