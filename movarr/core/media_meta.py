"""Self-contained .movarr.json metadata helpers for media folders and unwrapped loose files."""

from __future__ import annotations

import copy
import json
import logging
import os
import stat as stat_mod
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("movarr")

MOVARR_META_FILENAME = ".movarr.json"
META_CACHE_TTL_SEC = 60.0
MEDIA_EXISTENCE_CACHE_TTL_SEC = 30.0

_UNSET: Any = object()
_META_CACHE_LOCK = threading.RLock()
_META_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}
_MEDIA_EXISTENCE_CACHE: dict[str, tuple[float, bool, bool]] = {}


def invalidate_meta_cache(directory: Path | None = None) -> None:
    """Invalidate cached .movarr.json and media existence entries for one directory or the entire cache."""
    with _META_CACHE_LOCK:
        if directory is None:
            _META_CACHE.clear()
            _MEDIA_EXISTENCE_CACHE.clear()
        else:
            key = str(directory)
            _META_CACHE.pop(key, None)
            prefix = key.rstrip("/\\") + os.sep
            stale_keys = [k for k in _MEDIA_EXISTENCE_CACHE if k == key or k.startswith(prefix)]
            for k in stale_keys:
                _MEDIA_EXISTENCE_CACHE.pop(k, None)


def probe_media_path(dst_raw: str) -> tuple[bool, bool]:
    """Return (exists_or_symlink, is_dir) for a media destination path with an in-memory TTL cache."""
    if not dst_raw:
        return False, False
    now = time.monotonic()
    with _META_CACHE_LOCK:
        cached = _MEDIA_EXISTENCE_CACHE.get(dst_raw)
        if cached is not None and (now - cached[0]) < MEDIA_EXISTENCE_CACHE_TTL_SEC:
            return cached[1], cached[2]

    exists_in_media = False
    is_dir = False
    try:
        st_l = os.lstat(dst_raw)
        exists_in_media = True
        if stat_mod.S_ISLNK(st_l.st_mode):
            try:
                is_dir = stat_mod.S_ISDIR(os.stat(dst_raw).st_mode)
            except OSError:
                is_dir = False
        else:
            is_dir = stat_mod.S_ISDIR(st_l.st_mode)
    except OSError:
        exists_in_media = False
        is_dir = False

    with _META_CACHE_LOCK:
        _MEDIA_EXISTENCE_CACHE[dst_raw] = (now, exists_in_media, is_dir)
    return exists_in_media, is_dir


def normalize_origin_country(
    raw: list[str] | tuple[str, ...] | None = None,
    *,
    fallback_country: str = "",
) -> list[str]:
    """Normalize ISO origin_country codes, deriving from fallback_country name when needed."""
    out: list[str] = []
    seen: set[str] = set()
    for item in raw or []:
        code = str(item or "").strip().upper()
        if code and code not in seen:
            seen.add(code)
            out.append(code)
    if not out and fallback_country:
        from .parser import resolve_folder_to_country

        iso = resolve_folder_to_country(fallback_country, "iso_code")
        if iso:
            out.append(iso.upper())
    return out


def resolve_meta_country(
    meta: dict[str, Any] | None,
    *,
    loose_entry: dict[str, Any] | None = None,
    fallback_locale: str = "",
    tmdb_language: str = "en-US",
    home_country: str = "United States",
) -> tuple[list[str], str]:
    """Extract (origin_country_codes, primary_iso_code) from .movarr.json, falling back to DB locale only when raw fields are absent."""
    from .parser import resolve_country_folder

    m = meta if isinstance(meta, dict) else {}
    le = loose_entry if isinstance(loose_entry, dict) else {}
    raw_oc = m.get("origin_country") or le.get("origin_country")
    origin_codes = normalize_origin_country(raw_oc if isinstance(raw_oc, (list, tuple)) else None)
    orig_lang = str(m.get("original_language") or le.get("original_language") or "").strip() or None

    if origin_codes or orig_lang:
        primary_iso = resolve_country_folder(
            orig_lang,
            origin_codes or None,
            country_format="iso_code",
            tmdb_language=tmdb_language,
            home_country=home_country,
        )
        return origin_codes, primary_iso

    db_codes = normalize_origin_country(None, fallback_country=str(fallback_locale or "").strip())
    return db_codes, (db_codes[0] if db_codes else "")


def _write_json_atomic(path: Path, data: dict[str, Any]) -> bool:
    tmp_path = path.parent / f".{path.name}.tmp.{os.getpid()}"
    payload_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(payload_text, encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o666)
        except OSError:
            pass
        try:
            os.replace(tmp_path, path)
        except PermissionError:
            # NFS4/SMB shares may deny atomic RENAME over an existing file even when writable (0666)
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            path.write_text(payload_text, encoding="utf-8")
        invalidate_meta_cache(path.parent)
        return True
    except OSError as exc:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        log.warning("Failed to write %s: %s", path, exc)
        return False


def read_meta(directory: Path, *, use_cache: bool = True) -> dict[str, Any] | None:
    """Read .movarr.json from a directory with an in-memory TTL cache, returning None if absent or invalid."""
    key = str(directory)
    now = time.monotonic()
    if use_cache:
        with _META_CACHE_LOCK:
            cached = _META_CACHE.get(key)
            if cached is not None and (now - cached[0]) < META_CACHE_TTL_SEC:
                return copy.deepcopy(cached[1]) if cached[1] is not None else None

    meta_path = directory / MOVARR_META_FILENAME
    result: dict[str, Any] | None = None
    if meta_path.is_file():
        try:
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            result = raw if isinstance(raw, dict) else None
        except Exception as exc:
            log.warning("Failed to read %s: %s", meta_path, exc)
            result = None

    with _META_CACHE_LOCK:
        _META_CACHE[key] = (now, copy.deepcopy(result) if result is not None else None)
    return result


def _media_identity_matches(
    existing: dict[str, Any],
    *,
    tmdb_id: int | None = None,
    imdb_id: str = "",
    title: str = "",
    year: int | None = None,
) -> bool:
    """Return True when two media identities clearly refer to the same work."""
    # Case 1: Compare TMDB IDs when both present
    ex_tmdb = existing.get("tmdb_id")
    if tmdb_id and ex_tmdb:
        return int(tmdb_id) == int(ex_tmdb)
    # Case 2: Compare IMDb IDs when both present
    ex_imdb = str(existing.get("imdb_id") or "").strip().lower()
    if imdb_id and ex_imdb:
        return imdb_id.strip().lower() == ex_imdb
    # Case 3: Fall back to normalized title + year match
    ex_title = str(existing.get("title") or "").strip().lower()
    if title and ex_title and title.strip().lower() == ex_title:
        ex_year = existing.get("year")
        if year and ex_year:
            return int(year) == int(ex_year)
        return True
    return False


def can_merge_single_file_into_folder(
    folder: Path,
    *,
    tmdb_id: int | None = None,
    imdb_id: str = "",
    title: str = "",
    year: int | None = None,
) -> bool:
    """Return True ONLY when folder is a wrapped title/series folder of the same media work."""
    meta = read_meta(folder)
    if not meta:
        return False
    sources = meta.get("sources")
    if not isinstance(sources, list) or not sources:
        return False
    # Allow merging single files into folders created from single files or wrapped series folders (never into renamed release folders)
    if not all(
        isinstance(s, dict) and (bool(s.get("is_file", False)) or bool(s.get("wrapped_folder", False)))
        for s in sources
    ):
        return False
    return _media_identity_matches(meta, tmdb_id=tmdb_id, imdb_id=imdb_id, title=title, year=year)


def can_merge_into_series_folder(
    folder: Path,
    *,
    tmdb_id: int | None = None,
    imdb_id: str = "",
    title: str = "",
    year: int | None = None,
) -> bool:
    """Return True when folder is a Movarr-managed series/title wrapper folder for the same media work."""
    return can_merge_single_file_into_folder(
        folder,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        title=title,
        year=year,
    )


def get_source_original_name(src: Any) -> str:
    """Return the original source name from a .movarr.json source entry (supports legacy 'name')."""
    if not isinstance(src, dict):
        return ""
    return str(src.get("original_name") or src.get("name") or "").strip()


def _build_core_meta_fields(
    prev: dict[str, Any],
    *,
    category_id: str = "",
    media_type: str = "",
    title: str = "",
    original_title: str = "",
    year: int | None = None,
    origin_country: list[str] | None = None,
    original_language: str = "",
    primary_genre: str = "",
    tmdb_id: int | None = None,
    imdb_id: str = "",
    incomplete: bool = False,
) -> dict[str, Any]:
    """Merge shared media metadata fields with existing values (shared by folder and loose-file records)."""
    prev_oc = prev.get("origin_country") if isinstance(prev.get("origin_country"), list) else None
    resolved_oc = normalize_origin_country(origin_country if origin_country is not None else prev_oc)
    fields: dict[str, Any] = {
        "category_id": category_id or prev.get("category_id") or "",
        "media_type": media_type or prev.get("media_type") or "",
        "title": title or prev.get("title") or "",
        "original_title": original_title or prev.get("original_title") or "",
        "year": year if year is not None else prev.get("year"),
        "origin_country": resolved_oc,
        "original_language": original_language or prev.get("original_language") or "",
        "primary_genre": primary_genre or prev.get("primary_genre") or "",
        "tmdb_id": tmdb_id if tmdb_id is not None else prev.get("tmdb_id"),
        "imdb_id": imdb_id or prev.get("imdb_id") or "",
    }
    if incomplete:
        fields["incomplete"] = True
    return fields


def read_item_meta(
    dst_path: Path,
    name: str,
    *,
    is_dir: bool | None = None,
) -> tuple[dict[str, Any] | None, Path, bool]:
    """Read .movarr.json for a moved item, checking parent folder when dst_path is a wrapped folder/file.

    Returns (meta_dict_or_None, meta_dir, is_in_wrapped_parent).
    """
    dir_flag = dst_path.is_dir() if is_dir is None else is_dir
    if dir_flag:
        own_meta = read_meta(dst_path)
        if own_meta:
            return own_meta, dst_path, False
        parent_meta = read_meta(dst_path.parent)
        if parent_meta:
            sources = parent_meta.get("sources") if isinstance(parent_meta.get("sources"), list) else []
            if any(
                isinstance(s, dict)
                and (get_source_original_name(s) == name or s.get("leaf_name") == dst_path.name)
                for s in sources
            ):
                return parent_meta, dst_path.parent, True
        return None, dst_path, False
    return read_meta(dst_path.parent), dst_path.parent, False


def record_folder_source(
    folder: Path,
    *,
    source_name: str,
    is_file: bool,
    move_backend: str,
    sidecars: list[str] | None = None,
    category_id: str = "",
    media_type: str = "",
    title: str = "",
    original_title: str = "",
    year: int | None = None,
    origin_country: list[str] | None = None,
    original_language: str = "",
    primary_genre: str = "",
    tmdb_id: int | None = None,
    imdb_id: str = "",
    incomplete: bool = False,
    wrapped_folder: bool = False,
    leaf_name: str = "",
    split: dict[str, Any] | None = None,
) -> bool:
    """Create or update <folder>/.movarr.json with full token metadata and source entry."""
    existing = read_meta(folder) or {}
    prev_entry: dict[str, Any] = {}
    sources: list[dict[str, Any]] = []
    for s in existing.get("sources", []):
        if isinstance(s, dict):
            if get_source_original_name(s) == source_name:
                prev_entry = s
            else:
                sources.append(s)
    entry: dict[str, Any] = {
        "original_name": source_name,
        "is_file": bool(is_file),
        "move_backend": move_backend,
        "moved_at": int(time.time()),
    }
    if wrapped_folder or prev_entry.get("wrapped_folder"):
        entry["wrapped_folder"] = True
        eff_leaf = leaf_name or str(prev_entry.get("leaf_name") or source_name)
        if eff_leaf:
            entry["leaf_name"] = eff_leaf
    effective_sidecars = prev_entry.get("sidecars") if sidecars is None else sidecars
    clean_sidecars = [str(x).strip() for x in (effective_sidecars or []) if str(x).strip()]
    if clean_sidecars:
        entry["sidecars"] = clean_sidecars
    effective_split = split or prev_entry.get("split")
    if effective_split:
        entry["split"] = effective_split
    sources.append(entry)

    payload: dict[str, Any] = {
        "version": 1,
        **_build_core_meta_fields(
            existing,
            category_id=category_id,
            media_type=media_type,
            title=title,
            original_title=original_title,
            year=year,
            origin_country=origin_country,
            original_language=original_language,
            primary_genre=primary_genre,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            incomplete=incomplete,
        ),
        "sources": sources,
    }
    # Preserve loose-file map and user-defined .plexmatch settings
    if isinstance(existing.get("files"), dict) and existing["files"]:
        payload["files"] = existing["files"]
    if isinstance(existing.get("plexmatch_episodes"), dict) and existing["plexmatch_episodes"]:
        payload["plexmatch_episodes"] = dict(existing["plexmatch_episodes"])
    if isinstance(existing.get("plexmatch_include_episodes"), bool):
        payload["plexmatch_include_episodes"] = existing["plexmatch_include_episodes"]
    if isinstance(existing.get("plexignore_files"), list) and existing["plexignore_files"]:
        payload["plexignore_files"] = list(existing["plexignore_files"])
    return _write_json_atomic(folder / MOVARR_META_FILENAME, payload)


def set_plexmatch_episodes(
    folder: Path,
    episodes: dict[str, str],
    *,
    include_episodes: bool | None = None,
    ignored_files: list[str] | None = None,
) -> bool:
    """Persist user-defined .plexmatch episode overrides, toggle, and .plexignore files inside <folder>/.movarr.json."""
    existing = read_meta(folder) or {"version": 1}
    cleaned: dict[str, str] = {}
    for k, v in episodes.items():
        rk = str(k).replace("\\", "/").strip("/")
        if rk:
            cleaned[rk] = str(v or "").strip()
    if cleaned:
        existing["plexmatch_episodes"] = cleaned
    else:
        existing.pop("plexmatch_episodes", None)
    if include_episodes is not None:
        existing["plexmatch_include_episodes"] = bool(include_episodes)
    if ignored_files is not None:
        cleaned_ign = sorted({str(p).replace("\\", "/").strip("/") for p in ignored_files if str(p).replace("\\", "/").strip("/")})
        if cleaned_ign:
            existing["plexignore_files"] = cleaned_ign
        else:
            existing.pop("plexignore_files", None)
    return _write_json_atomic(folder / MOVARR_META_FILENAME, existing)


def remove_folder_source(folder: Path, source_name: str) -> tuple[dict[str, Any] | None, int]:
    """Remove a single source entry from <folder>/.movarr.json. Returns (removed_entry, remaining_count)."""
    meta = read_meta(folder)
    if not meta or not isinstance(meta.get("sources"), list):
        return None, 0
    removed: dict[str, Any] | None = None
    kept: list[dict[str, Any]] = []
    for s in meta["sources"]:
        if isinstance(s, dict) and get_source_original_name(s) == source_name and removed is None:
            removed = s
        else:
            kept.append(s)
    meta["sources"] = kept
    meta_path = folder / MOVARR_META_FILENAME
    has_files = isinstance(meta.get("files"), dict) and bool(meta["files"])
    if not kept and not has_files:
        try:
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        invalidate_meta_cache(folder)
    else:
        _write_json_atomic(meta_path, meta)
    return removed, len(kept)


def record_loose_file_meta(
    bucket_dir: Path,
    filename: str,
    *,
    move_backend: str,
    sidecars: list[str] | None = None,
    category_id: str = "",
    media_type: str = "",
    title: str = "",
    original_title: str = "",
    year: int | None = None,
    origin_country: list[str] | None = None,
    original_language: str = "",
    primary_genre: str = "",
    tmdb_id: int | None = None,
    imdb_id: str = "",
    incomplete: bool = False,
) -> bool:
    """Record an unwrapped loose file entry inside <bucket_dir>/.movarr.json['files']."""
    existing = read_meta(bucket_dir) or {"version": 1}
    files_map = existing.get("files") if isinstance(existing.get("files"), dict) else {}
    prev_file = files_map.get(filename) if isinstance(files_map.get(filename), dict) else {}
    entry: dict[str, Any] = {
        **_build_core_meta_fields(
            prev_file,
            category_id=category_id,
            media_type=media_type,
            title=title,
            original_title=original_title,
            year=year,
            origin_country=origin_country,
            original_language=original_language,
            primary_genre=primary_genre,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            incomplete=incomplete,
        ),
        "move_backend": move_backend or prev_file.get("move_backend") or "",
        "moved_at": int(time.time()),
    }
    effective_sidecars = prev_file.get("sidecars") if sidecars is None else sidecars
    clean_sidecars = [str(x).strip() for x in (effective_sidecars or []) if str(x).strip()]
    if clean_sidecars:
        entry["sidecars"] = clean_sidecars
    files_map[filename] = entry
    existing["version"] = 1
    existing["files"] = files_map
    return _write_json_atomic(bucket_dir / MOVARR_META_FILENAME, existing)


def pop_loose_file_meta(bucket_dir: Path, filename: str) -> dict[str, Any] | None:
    """Remove and return a loose file entry from <bucket_dir>/.movarr.json['files']."""
    meta = read_meta(bucket_dir)
    if not meta or not isinstance(meta.get("files"), dict) or filename not in meta["files"]:
        return None
    entry = meta["files"].pop(filename)
    meta_path = bucket_dir / MOVARR_META_FILENAME
    has_sources = isinstance(meta.get("sources"), list) and bool(meta["sources"])
    if not meta["files"] and not has_sources:
        try:
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        invalidate_meta_cache(bucket_dir)
    else:
        _write_json_atomic(meta_path, meta)
    return entry if isinstance(entry, dict) else None


def cleanup_meta_for_record(media_dir: Path, rec: dict[str, Any]) -> bool:
    """Remove only this item's metadata entry from .movarr.json without touching any media files."""
    name = str(rec.get("name") or "").strip()
    dst_raw = str(rec.get("dst_path") or "").strip()
    if not name or not dst_raw:
        return False
    dst_path = Path(dst_raw)
    try:
        dst_path.relative_to(media_dir)
    except ValueError:
        return False

    # Case 1: dst_path is a media directory -> remove source entry from <dst_path>/.movarr.json or parent series wrapper
    if dst_path.is_dir():
        removed, _ = remove_folder_source(dst_path, name)
        if removed is not None:
            return True
        if dst_path.parent.is_dir():
            removed_parent, _ = remove_folder_source(dst_path.parent, name)
            return removed_parent is not None
        return False

    # Case 2: dst_path is a file (either inside a wrapped folder or loose in a bucket dir)
    parent = dst_path.parent
    if not parent.is_dir():
        return False
    removed, _ = remove_folder_source(parent, name)
    if removed is not None:
        return True
    popped = pop_loose_file_meta(parent, dst_path.name)
    return popped is not None


def is_meta_incomplete(
    rec: dict[str, Any],
    media_dir: Path,
    cat: Any | None = None,
    *,
    preloaded_meta: Any = _UNSET,
    is_dir_hint: bool | None = None,
) -> bool:
    """Return True when a moved item's .movarr.json is missing or flagged as incomplete (e.g. DB backfill)."""
    if cat is not None and (getattr(cat, "is_adult_category", False) or not getattr(getattr(cat, "tmdb_rule", None), "enabled", True)):
        return False
    dst_raw = str(rec.get("dst_path") or "").strip()
    if not dst_raw:
        return False
    dst_path = Path(dst_raw)
    if is_dir_hint is None and not dst_path.exists() and not dst_path.is_symlink():
        return False
    try:
        dst_path.relative_to(media_dir)
    except ValueError:
        return False

    name = str(rec.get("name") or "").strip()
    is_dir = dst_path.is_dir() if is_dir_hint is None else is_dir_hint
    if preloaded_meta is _UNSET:
        meta, _, _ = read_item_meta(dst_path, name, is_dir=is_dir)
    else:
        meta = preloaded_meta
    if not meta:
        return True

    if is_dir:
        sources = meta.get("sources")
        if not isinstance(sources, list) or not sources:
            return True
        return bool(meta.get("incomplete", False))

    sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
    if any(get_source_original_name(s) == name for s in sources):
        return bool(meta.get("incomplete", False))

    files_map = meta.get("files") if isinstance(meta.get("files"), dict) else {}
    entry = files_map.get(dst_path.name)
    if not isinstance(entry, dict):
        return True
    return bool(entry.get("incomplete", False))


def is_meta_unmatched(
    rec: dict[str, Any],
    media_dir: Path,
    cat: Any | None = None,
    *,
    preloaded_meta: Any = _UNSET,
    is_dir_hint: bool | None = None,
) -> bool:
    """Return True when a moved item in a metadata-enabled category has neither TMDB nor IMDb ID."""
    if cat is not None and (getattr(cat, "is_adult_category", False) or not getattr(getattr(cat, "tmdb_rule", None), "enabled", True)):
        return False
    dst_raw = str(rec.get("dst_path") or "").strip()
    if not dst_raw:
        return False
    dst_path = Path(dst_raw)
    if is_dir_hint is None and not dst_path.exists() and not dst_path.is_symlink():
        return False
    try:
        dst_path.relative_to(media_dir)
    except ValueError:
        return False

    name = str(rec.get("name") or "").strip()
    is_dir = dst_path.is_dir() if is_dir_hint is None else is_dir_hint
    if preloaded_meta is _UNSET:
        loaded_meta, _, _ = read_item_meta(dst_path, name, is_dir=is_dir)
        meta = loaded_meta or {}
    else:
        meta = preloaded_meta or {}
    entry: dict[str, Any] = meta
    if not is_dir:
        sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
        if not any(get_source_original_name(s) == name for s in sources):
            files_map = meta.get("files") if isinstance(meta.get("files"), dict) else {}
            fe = files_map.get(dst_path.name)
            entry = fe if isinstance(fe, dict) else {}

    has_tmdb = bool(entry.get("tmdb_id") or rec.get("tmdb_id"))
    has_imdb = bool(str(entry.get("imdb_id") or rec.get("imdb_id") or "").strip())
    return not has_tmdb and not has_imdb


def resolve_moved_item_category(
    rec: dict[str, Any],
    media_dir: Path,
    categories: list[Any],
    *,
    preloaded_meta: Any = _UNSET,
    is_dir_hint: bool | None = None,
) -> Any | None:
    """Identify which CategoryRule owns a moved DB record using .movarr.json category_id or base_folder prefix."""
    dst_raw = str(rec.get("dst_path") or "").strip()
    if dst_raw:
        dst_path = Path(dst_raw)
        if preloaded_meta is _UNSET:
            is_dir = dst_path.is_dir() if is_dir_hint is None else is_dir_hint
            meta, _, _ = read_item_meta(dst_path, str(rec.get("name") or "").strip(), is_dir=is_dir)
        else:
            meta = preloaded_meta
        if meta:
            cat_id = ""
            if isinstance(meta.get("sources"), list) and meta.get("category_id"):
                cat_id = str(meta["category_id"])
            elif isinstance(meta.get("files"), dict) and dst_path.name in meta["files"]:
                entry = meta["files"][dst_path.name]
                if isinstance(entry, dict) and entry.get("category_id"):
                    cat_id = str(entry["category_id"])
            if cat_id:
                for c in categories:
                    if c.id == cat_id:
                        return c

    cat_rel = str(rec.get("category") or "").strip("/").replace("\\", "/")
    if not cat_rel and dst_raw:
        try:
            rel_p = Path(dst_raw).relative_to(media_dir)
            cat_rel = rel_p.parent.as_posix().strip("/")
        except ValueError:
            cat_rel = ""
    if not cat_rel:
        return None

    # Longest base_folder prefix match
    best = None
    best_len = -1
    for c in categories:
        base = (c.base_folder or c.folder).strip("/").replace("\\", "/")
        if not base:
            continue
        if cat_rel == base or cat_rel.startswith(base + "/"):
            if len(base) > best_len:
                best = c
                best_len = len(base)
    return best


def compute_expected_dst(
    rec: dict[str, Any],
    cat: Any,
    media_dir: Path,
    *,
    tmdb_language: str = "en-US",
    home_country: str = "United States",
    preloaded_meta: Any = _UNSET,
    is_dir_hint: bool | None = None,
) -> tuple[bool, Path | None]:
    """Compare a moved record's current dst_path against the category's current Destination Path & Folder Template.

    Returns (needs_reorganize, expected_dst_path).
    Never suggests moving an item into Other/Unknown when token metadata is missing.
    """
    from .parser import render_destination_path_with_missing, render_title_folder_name

    name = str(rec.get("name") or "").strip()
    dst_raw = str(rec.get("dst_path") or "").strip()
    if not name or not dst_raw or not cat:
        return False, None

    cur_path = Path(dst_raw)
    if is_dir_hint is None and not cur_path.exists() and not cur_path.is_symlink():
        return False, None

    is_dir = cur_path.is_dir() if is_dir_hint is None else is_dir_hint
    if preloaded_meta is _UNSET:
        loaded_meta, _, _ = read_item_meta(cur_path, name, is_dir=is_dir)
        meta = loaded_meta or {}
    else:
        meta = preloaded_meta or {}
    sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
    in_wrapped_folder = bool((not is_dir) and any(get_source_original_name(s) == name for s in sources))
    loose_entry = (
        meta.get("files", {}).get(cur_path.name, {})
        if (not is_dir and not in_wrapped_folder and isinstance(meta.get("files"), dict))
        else {}
    )
    if not isinstance(loose_entry, dict):
        loose_entry = {}

    title = str(meta.get("title") or loose_entry.get("title") or rec.get("matched_title") or "").strip()
    original_title = str(meta.get("original_title") or loose_entry.get("original_title") or "").strip()
    year = meta.get("year") if meta.get("year") is not None else loose_entry.get("year")
    tmdb_id = meta.get("tmdb_id") or loose_entry.get("tmdb_id") or rec.get("tmdb_id")
    imdb_id = str(meta.get("imdb_id") or loose_entry.get("imdb_id") or "").strip()
    original_language = str(meta.get("original_language") or loose_entry.get("original_language") or "").strip() or None
    primary_genre = str(meta.get("primary_genre") or loose_entry.get("primary_genre") or "").strip() or None
    origin_country, country_str = resolve_meta_country(
        meta,
        loose_entry=loose_entry,
        fallback_locale=str(rec.get("locale") or ""),
        tmdb_language=tmdb_language,
        home_country=home_country,
    )
    country = country_str or None

    # Compute expected destination parent dir from Destination Path
    if cat.has_path_tokens:
        expected_rel_dir, missing_toks = render_destination_path_with_missing(
            cat.folder,
            original_language=original_language,
            origin_country=origin_country or None,
            year=int(year) if year else None,
            primary_genre=primary_genre,
            tmdb_language=tmdb_language,
            home_country=home_country,
        )
        # Never mark needs_reorganize if required token metadata is missing (prevents moving valid items into Other/Unknown)
        if missing_toks:
            return False, None
        expected_rel_dir = expected_rel_dir or cat.base_folder
    else:
        expected_rel_dir = cat.resolve_rel_folder(media_dir)
    expected_rel_dir = expected_rel_dir.strip("/")
    if not expected_rel_dir:
        return False, None

    # Compute expected folder name if Title Folder Name Template is active for this item type
    rendered_folder = ""
    folder_mode = getattr(cat, "folder_mode", "rename" if getattr(cat, "rename_title_folder", False) else "keep")
    wrap_single_files = bool(getattr(cat, "wrap_single_files", getattr(cat, "rename_title_folder", False)))
    needs_title_folder = (folder_mode in ("rename", "wrap")) if is_dir else wrap_single_files
    if needs_title_folder and title:
        rendered_folder = render_title_folder_name(
            cat.title_folder_template,
            title=title,
            original_title=original_title,
            year=int(year) if year else None,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            country=country or "",
            original_name=name,
        )

    if is_dir:
        if folder_mode == "wrap" and rendered_folder:
            expected_dst = media_dir / expected_rel_dir / rendered_folder / cur_path.name
        elif folder_mode == "rename" and rendered_folder:
            expected_dst = media_dir / expected_rel_dir / rendered_folder
        else:
            expected_dst = media_dir / expected_rel_dir / cur_path.name
    elif wrap_single_files and rendered_folder:
        expected_dst = media_dir / expected_rel_dir / rendered_folder / cur_path.name
    elif in_wrapped_folder:
        expected_dst = media_dir / expected_rel_dir / cur_path.parent.name / cur_path.name
    else:
        expected_dst = media_dir / expected_rel_dir / cur_path.name

    return (expected_dst != cur_path), expected_dst


def resolve_title_folder_path(
    dst_path: Path,
    media_dir: Path,
    cat: CategoryRule | None = None,
    *,
    is_dir: bool | None = None,
) -> Path:
    """Resolve the title/series root directory for a moved item.

    For wrapped folders (`folder_mode == "wrap"`), a moved season/release folder lives at
    `<bucket>/<Title (Year)>/<Season Release>/`, so its parent `<bucket>/<Title (Year)>`
    is the series root used by Sonarr/Radarr and `.plexmatch`.
    """
    dir_flag = dst_path.is_dir() if is_dir is None else is_dir
    if not dir_flag:
        return dst_path.parent
    parent = dst_path.parent
    try:
        rel_dst = dst_path.relative_to(media_dir)
        rel_parent = parent.relative_to(media_dir)
    except ValueError:
        return dst_path
    if not rel_parent.parts:
        return dst_path

    # Case 1: Parent directory already holds .movarr.json tracking this child as a wrapped folder
    parent_meta = read_meta(parent)
    if parent_meta and isinstance(parent_meta.get("sources"), list):
        for src in parent_meta["sources"]:
            if isinstance(src, dict) and (
                (src.get("wrapped_folder") and str(src.get("leaf_name") or src.get("name") or "") == dst_path.name)
                or str(src.get("leaf_name") or "") == dst_path.name
            ):
                return parent

    # Case 2: Category uses folder_mode == "wrap" and dst_path sits one level below the title folder
    # e.g. template "TV Shows/{country}" (2 segments) -> bucket (2) + title (1) + release (1) = 4 parts
    if cat is not None and getattr(cat, "folder_mode", "keep") == "wrap":
        tmpl_parts = [p for p in str(cat.folder or "").replace("\\", "/").strip("/").split("/") if p]
        if len(rel_dst.parts) >= len(tmpl_parts) + 2:
            return parent

    return dst_path
