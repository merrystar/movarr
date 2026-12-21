"""Generalized .plexmatch episode mapping, safe merge, and rendering helpers.

Season/episode detection lives in the Built-in title parser. This module consumes
TitleParseResult.episode_hint and keeps Plex-specific rendering, ignore, and bridge logic.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

from .media_meta import read_meta
from .parser import find_sidecar_subtitles, is_sample_video, is_valid_video_file
from .title_parser import parse_folder

log = logging.getLogger("movarr")

BRIDGE_DIR_NAME = "_MovarrLinks"

DEFAULT_VIDEO_EXTENSIONS = frozenset(
    {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".wmv", ".ts", ".m2ts", ".webm", ".flv", ".mpg", ".mpeg"}
)

MANAGED_EPISODES_START = "# --- movarr:episodes:start ---"
MANAGED_EPISODES_END = "# --- movarr:episodes:end ---"
MANAGED_EPISODES_NOTE_1 = "# Managed by Movarr — do not edit inside this block."
MANAGED_EPISODES_NOTE_2 = "# Edit episode mappings in Movarr WebUI (History -> .plexmatch)."
CUSTOM_RULES_HINT = "# Add custom rules below this line to override Movarr entries."

MANAGED_IGNORE_START = "# --- movarr:ignore:start ---"
MANAGED_IGNORE_END = "# --- movarr:ignore:end ---"
MANAGED_IGNORE_NOTE_1 = "# Managed by Movarr — do not edit inside this block."
MANAGED_IGNORE_NOTE_2 = "# Edit ignored files in Movarr WebUI (History -> .plexmatch)."

_RE_NATURAL_SPLIT = re.compile(r"(\d+)")


def _natural_sort_key(text: str) -> list[tuple[int, int | str]]:
    """Natural sort key so SP1 < SP2 < SP10 instead of SP1 < SP10 < SP2."""
    return [(0, int(tok)) if tok.isdigit() else (1, tok.lower()) for tok in _RE_NATURAL_SPLIT.split(text)]

# Explicit SxxEyy (optionally multi-episode S01E01-E02); used only to normalize stored hints
_RE_SXXEXX = re.compile(
    r"(?<![A-Za-z0-9])S(?P<s>\d{1,2})[\s._-]*E(?P<e1>\d{1,3})(?:[\s._-]*-?[\s._-]*E?(?P<e2>\d{1,3}))?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Valid Plex episode hint code (e.g. S01E02, S01E01-E02, SP01, S00E01)
_RE_VALID_HINT = re.compile(
    r"^(?:S\d{1,2}E\d{1,3}(?:-E?\d{1,3})?|SP\d{1,3})$",
    re.IGNORECASE,
)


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


# Directories ignored by Plex's TV/Movie scanners during directory discovery (from Plex VideoFiles.py)
_PLEX_IGNORED_DIR_RES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(rx, re.IGNORECASE)
    for rx in (
        r"\bextras?\b",
        r"!?samples?",
        r"bonus",
        r".*bonus disc.*",
        r"^bdmv$",
        r"^video_ts$",
        r"^interview.?$",
        r"^scene.?$",
        r"^trailer.?$",
        r"^deleted.?(scene.?)?$",
        r"^behind.?the.?scenes$",
        r"^featurette.?$",
        r"^short.?$",
        r"^other.?$",
    )
)


def plex_ignored_dir_segment(rel_path: str) -> str:
    """Return the first parent directory segment in rel_path ignored by Plex scanners, or '' if none."""
    parts = [p for p in str(rel_path or "").replace("\\", "/").split("/") if p]
    for seg in parts[:-1]:
        for rx in _PLEX_IGNORED_DIR_RES:
            if rx.search(seg):
                return seg
    return ""


def scan_folder_video_files(
    target_dir: Path,
    *,
    video_exts: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Return sorted relative POSIX paths of valid, non-empty video files inside target_dir."""
    if not target_dir.is_dir():
        return []
    exts = {e.lower() for e in (video_exts or DEFAULT_VIDEO_EXTENSIONS)}
    found: list[str] = []
    for root, dirs, files in os.walk(target_dir):
        dirs[:] = sorted((d for d in dirs if not d.startswith(".") and d != BRIDGE_DIR_NAME), key=_natural_sort_key)
        rpath = Path(root)
        for fn in sorted(files, key=_natural_sort_key):
            fp = rpath / fn
            if not is_valid_video_file(fp, exts):
                continue
            try:
                rel = fp.relative_to(target_dir).as_posix()
            except ValueError:
                continue
            found.append(rel)
    found.sort(key=_natural_sort_key)
    return found


def build_episode_mapping_entries(
    target_dir: Path,
    *,
    manual_overrides: dict[str, str] | None = None,
    ignored_files: list[str] | set[str] | None = None,
    video_exts: set[str] | frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Build per-file episode mapping state combining auto-detection, .movarr.json overrides, and ignored files."""
    meta = read_meta(target_dir) or {}
    if manual_overrides is None:
        raw_map = meta.get("plexmatch_episodes")
        manual_overrides = raw_map if isinstance(raw_map, dict) else {}
    if ignored_files is None:
        raw_ign = meta.get("plexignore_files")
        ignored_files = raw_ign if isinstance(raw_ign, list) else []

    norm_manual: dict[str, str] = {}
    for k, v in manual_overrides.items():
        rk = str(k).replace("\\", "/").strip("/")
        if rk:
            norm_manual[rk] = str(v or "").strip()

    norm_ignored: set[str] = {
        str(p).replace("\\", "/").strip("/")
        for p in ignored_files
        if str(p).replace("\\", "/").strip("/")
    }

    rel_files = scan_folder_video_files(target_dir, video_exts=video_exts)
    sample_flags = {rel: is_sample_video(target_dir / rel) for rel in rel_files}
    parsed = parse_folder(
        rel_files,
        skip={rel for rel in rel_files if sample_flags[rel]},
        video_exts=video_exts,
    )

    # Compute deterministic _MovarrLinks/ relative paths for files inside Plex-ignored directories
    ignored_dir_rels = [rel for rel in rel_files if plex_ignored_dir_segment(rel)]
    basename_counts: dict[str, int] = {}
    for rel in ignored_dir_rels:
        bn = rel.rsplit("/", 1)[-1].lower()
        basename_counts[bn] = basename_counts.get(bn, 0) + 1

    entries: list[dict[str, Any]] = []
    for rel in rel_files:
        is_sample = sample_flags[rel]
        auto_hint = "" if is_sample else parsed[rel].episode_hint
        dir_group = rel.rsplit("/", 1)[0] if "/" in rel else ""
        ignored_dir = plex_ignored_dir_segment(rel)
        bridge_rel = ""
        if ignored_dir:
            bn = rel.rsplit("/", 1)[-1]
            link_name = bn if basename_counts.get(bn.lower(), 0) <= 1 else rel.replace("/", "__")
            bridge_rel = f"{BRIDGE_DIR_NAME}/{link_name}"
        is_ignored = rel in norm_ignored
        if is_ignored:
            eff = ""
            source = "ignored"
            manual_val = ""
        elif rel in norm_manual:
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
                "ignored": is_ignored,
                "is_sample": is_sample,
                "plex_ignored_dir": ignored_dir,
                "bridge_rel_path": bridge_rel,
                "bridged": bool(bridge_rel and (target_dir / bridge_rel).is_symlink()),
            }
        )
    return entries


def sync_plexmatch_bridges(
    target_dir: Path,
    episode_entries: list[dict[str, Any]],
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Create/update relative symlinks in <target_dir>/_MovarrLinks for mapped files inside Plex-ignored dirs and prune stale links."""
    stats = {"created": 0, "removed": 0}
    if not target_dir.is_dir():
        return stats
    bridge_dir = target_dir / BRIDGE_DIR_NAME
    desired_links: dict[str, str] = {}

    for entry in episode_entries or []:
        if entry.get("ignored"):
            continue
        eff = str(entry.get("effective_hint") or "").strip()
        rel = str(entry.get("rel_path") or "").strip()
        bridge_rel = str(entry.get("bridge_rel_path") or "").strip()
        if not (eff and rel and bridge_rel and entry.get("plex_ignored_dir")):
            continue
        src_abs = target_dir / rel
        if not src_abs.is_file():
            continue
        link_name = bridge_rel.split("/", 1)[-1]
        rel_target = os.path.relpath(src_abs, bridge_dir).replace("\\", "/")
        desired_links[link_name] = rel_target

        # Mirror matching sidecar subtitle files alongside the bridged video symlink
        link_stem = Path(link_name).stem
        orig_stem = src_abs.stem
        for sub in find_sidecar_subtitles(src_abs):
            suffix_part = sub.name[len(orig_stem):] if sub.name.startswith(orig_stem) else sub.suffix
            sub_link_name = f"{link_stem}{suffix_part}"
            desired_links[sub_link_name] = os.path.relpath(sub, bridge_dir).replace("\\", "/")

    if desired_links and not bridge_dir.exists() and not dry_run:
        bridge_dir.mkdir(parents=True, exist_ok=True)

    # Create or update required symlinks
    for link_name, rel_target in desired_links.items():
        link_path = bridge_dir / link_name
        if link_path.is_symlink():
            try:
                if os.readlink(link_path) == rel_target:
                    continue
            except OSError:
                pass
            if not dry_run:
                link_path.unlink(missing_ok=True)
        elif link_path.exists():
            # Never overwrite a real user file
            continue
        if not dry_run:
            try:
                link_path.symlink_to(rel_target)
                stats["created"] += 1
            except OSError as exc:
                log.warning("Failed to create bridge symlink %s -> %s: %s", link_path, rel_target, exc)
        else:
            stats["created"] += 1

    # Prune stale symlinks inside _MovarrLinks (never touch non-symlink user files)
    if bridge_dir.is_dir():
        for child in list(bridge_dir.iterdir()):
            if child.is_symlink() and child.name not in desired_links:
                if not dry_run:
                    try:
                        child.unlink(missing_ok=True)
                        stats["removed"] += 1
                    except OSError:
                        pass
                else:
                    stats["removed"] += 1
        if not dry_run:
            try:
                if not any(bridge_dir.iterdir()):
                    bridge_dir.rmdir()
            except OSError:
                pass
    return stats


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
        if entry.get("ignored"):
            continue
        eff = str(entry.get("effective_hint") or "").strip()
        rel = str(entry.get("bridge_rel_path") or entry.get("rel_path") or "").strip()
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


def extract_custom_plexignore_lines(existing_content: str) -> list[str]:
    """Extract user-authored lines outside Movarr's managed .plexignore block."""
    custom_lines: list[str] = []
    if not existing_content:
        return custom_lines
    in_managed = False
    for raw_line in existing_content.splitlines():
        stripped = raw_line.strip()
        if stripped == MANAGED_IGNORE_START:
            in_managed = True
            continue
        if stripped == MANAGED_IGNORE_END:
            in_managed = False
            continue
        if in_managed:
            continue
        if stripped:
            custom_lines.append(raw_line.rstrip())
    return custom_lines


def build_plexignore_content(
    ignored_rel_paths: list[str],
    existing_content: str = "",
) -> str:
    """Render .plexignore preserving user-authored custom rules; returns '' if nothing remains."""
    cleaned = sorted(
        {str(p).replace("\\", "/").strip("/") for p in (ignored_rel_paths or []) if str(p).replace("\\", "/").strip("/")},
        key=_natural_sort_key,
    )
    custom_lines = extract_custom_plexignore_lines(existing_content)
    if not cleaned and not custom_lines:
        return ""

    out_lines: list[str] = []
    if cleaned:
        out_lines.append(MANAGED_IGNORE_START)
        out_lines.append(MANAGED_IGNORE_NOTE_1)
        out_lines.append(MANAGED_IGNORE_NOTE_2)
        out_lines.extend(cleaned)
        out_lines.append(MANAGED_IGNORE_END)
    if custom_lines:
        if out_lines:
            out_lines.append("")
        out_lines.extend(custom_lines)
    return "\n".join(out_lines) + "\n"


def sync_plexignore_file(
    target_dir: Path,
    ignored_rel_paths: list[str],
    *,
    dry_run: bool = False,
) -> str:
    """Write, update, or remove <target_dir>/.plexignore. Returns 'written', 'removed', or 'unchanged'."""
    if not target_dir.is_dir():
        return "unchanged"
    pi_path = target_dir / ".plexignore"
    existing_content = ""
    if pi_path.is_file():
        try:
            existing_content = pi_path.read_text(encoding="utf-8")
        except OSError:
            existing_content = ""
    new_content = build_plexignore_content(ignored_rel_paths, existing_content=existing_content)
    if not new_content:
        if not pi_path.is_file():
            return "unchanged"
        if dry_run:
            log.info("[PLEXIGNORE-PLAN] remove %s", pi_path)
            return "removed"
        try:
            pi_path.unlink()
            log.info("[PLEXIGNORE-REMOVED] %s", pi_path)
            return "removed"
        except OSError as exc:
            log.warning("Failed to remove %s: %s", pi_path, exc)
            return "unchanged"

    if pi_path.is_file() and existing_content == new_content:
        return "unchanged"
    if dry_run:
        log.info("[PLEXIGNORE-PLAN] write %s (%d entries)", pi_path, len(ignored_rel_paths))
        return "written"
    try:
        pi_path.write_text(new_content, encoding="utf-8")
        try:
            os.chmod(pi_path, 0o666)
        except OSError:
            pass
        log.info("[PLEXIGNORE-UPDATED] %s (%d entries)", pi_path, len(ignored_rel_paths))
        return "written"
    except OSError as exc:
        log.warning("Failed to write %s: %s", pi_path, exc)
        return "unchanged"
