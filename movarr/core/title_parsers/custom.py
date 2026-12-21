"""Dynamic user-provided Python module title parser loader."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from types import ModuleType
from typing import Any

from .. import title_parser as builtin_parser
from .base import BaseTitleParser, _as_int_year, _as_str_list

log = logging.getLogger("movarr.title_parser")

_CUSTOM_MODULE_CACHE: dict[str, tuple[float, ModuleType]] = {}


def _load_custom_module(file_path: str) -> ModuleType | None:
    p = Path(file_path).expanduser()
    if not p.is_file():
        log.warning("Custom title parser file not found: %s", p)
        return None
    try:
        mtime = p.stat().st_mtime
    except OSError as exc:
        log.warning("Cannot stat custom title parser %s: %s", p, exc)
        return None

    key = str(p.resolve())
    cached = _CUSTOM_MODULE_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]

    try:
        spec = importlib.util.spec_from_file_location("movarr_custom_title_parser", key)
        if spec is None or spec.loader is None:
            log.warning("Failed to build module spec for custom title parser: %s", p)
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CUSTOM_MODULE_CACHE[key] = (mtime, mod)
        return mod
    except Exception as exc:
        log.warning("Failed to load custom title parser %s: %s", p, exc)
        return None


class CustomModuleTitleParser(BaseTitleParser):
    """Dynamic user-provided Python module parser overriding any subset of the 4 title_parser hooks."""

    id = "custom"
    label = "Custom Python Module"

    def __init__(self, module_path: str, *, adult_keywords: list[str] | None = None) -> None:
        super().__init__(adult_keywords=adult_keywords)
        self.module_path = module_path.strip()
        self._mod = _load_custom_module(self.module_path) if self.module_path else None

    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        fn = getattr(self._mod, "parse_titles", None) if self._mod else None
        if callable(fn):
            try:
                res = fn(name, video_exts, inner_name)
            except TypeError:
                try:
                    res = fn(name, video_exts)
                except TypeError:
                    res = fn(name)
            titles = _as_str_list(res)
            if titles:
                return titles
        return builtin_parser.parse_titles(name, video_exts)

    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        fn = getattr(self._mod, "parse_year", None) if self._mod else None
        if callable(fn):
            try:
                res = fn(name, video_exts, inner_name)
            except TypeError:
                try:
                    res = fn(name, video_exts)
                except TypeError:
                    res = fn(name)
            return _as_int_year(res)
        return builtin_parser.parse_year(name, video_exts)

    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        fn = getattr(self._mod, "has_tv_pattern", None) if self._mod else None
        if callable(fn):
            try:
                return bool(fn(name, inner_name))
            except TypeError:
                return bool(fn(name))
        return builtin_parser.has_tv_pattern(name)

    def is_adult_suspect(self, name: str, keywords: list[str] | None = None) -> bool:
        fn = getattr(self._mod, "is_adult_suspect", None) if self._mod else None
        # Public custom-module hook still receives keywords. Prefer an explicit override, else the
        # list injected at construction (None means built-in defaults, matching the old keywords=None path).
        hook_keywords = self.adult_keywords if keywords is None else keywords
        if callable(fn):
            try:
                return bool(fn(name, hook_keywords))
            except TypeError:
                return bool(fn(name))
        return super().is_adult_suspect(name, keywords)


def validate_custom_title_parser(file_path: str) -> dict[str, Any]:
    """Validate that a custom Python title parser file exists, defines supported hooks, and executes cleanly."""
    cleaned = str(file_path or "").strip()
    if not cleaned:
        return {"ok": False, "detail": "Module path is empty.", "hooks": []}
    p = Path(cleaned).expanduser()
    if not p.exists():
        return {"ok": False, "detail": f"File not found: {p}", "hooks": []}
    if not p.is_file():
        return {"ok": False, "detail": f"Path is not a file: {p}", "hooks": []}
    if p.suffix.lower() != ".py":
        return {"ok": False, "detail": f"Expected a .py Python module file: {p.name}", "hooks": []}

    key = str(p.resolve())
    try:
        spec = importlib.util.spec_from_file_location("movarr_custom_title_parser_validate", key)
        if spec is None or spec.loader is None:
            return {"ok": False, "detail": f"Could not create module spec for {p}", "hooks": []}
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        return {"ok": False, "detail": f"Failed to import module ({type(exc).__name__}): {exc}", "hooks": []}

    hook_names = ("parse_titles", "parse_year", "has_tv_pattern", "is_adult_suspect")
    found_hooks = [h for h in hook_names if callable(getattr(mod, h, None))]
    if not found_hooks:
        return {
            "ok": False,
            "detail": "No supported parser functions found. Define at least one of: parse_titles, parse_year, has_tv_pattern, is_adult_suspect.",
            "hooks": [],
        }

    # Execute a live smoke test against a sample release filename
    sample_name = "Whiplash.2014.1080p.BluRay.x264.mkv"
    sample_queries: list[str] = []
    sample_year: int | None = None
    sample_is_tv = False
    try:
        if "parse_titles" in found_hooks:
            fn = getattr(mod, "parse_titles")
            try:
                raw_q = fn(sample_name, builtin_parser.DEFAULT_VIDEO_EXTENSIONS, None)
            except TypeError:
                try:
                    raw_q = fn(sample_name, builtin_parser.DEFAULT_VIDEO_EXTENSIONS)
                except TypeError:
                    raw_q = fn(sample_name)
            sample_queries = _as_str_list(raw_q)
            if not isinstance(raw_q, (list, tuple, str)):
                return {
                    "ok": False,
                    "detail": f"parse_titles() must return list[str] or str, got {type(raw_q).__name__}.",
                    "hooks": found_hooks,
                }
        if "parse_year" in found_hooks:
            fn = getattr(mod, "parse_year")
            try:
                raw_y = fn(sample_name, builtin_parser.DEFAULT_VIDEO_EXTENSIONS, None)
            except TypeError:
                try:
                    raw_y = fn(sample_name, builtin_parser.DEFAULT_VIDEO_EXTENSIONS)
                except TypeError:
                    raw_y = fn(sample_name)
            sample_year = _as_int_year(raw_y)
        if "has_tv_pattern" in found_hooks:
            fn = getattr(mod, "has_tv_pattern")
            try:
                sample_is_tv = bool(fn(sample_name, None))
            except TypeError:
                sample_is_tv = bool(fn(sample_name))
        if "is_adult_suspect" in found_hooks:
            fn = getattr(mod, "is_adult_suspect")
            try:
                bool(fn(sample_name, []))
            except TypeError:
                bool(fn(sample_name))
    except Exception as exc:
        return {
            "ok": False,
            "detail": f"Runtime error while executing hook ({type(exc).__name__}): {exc}",
            "hooks": found_hooks,
        }

    # Refresh cache on successful validation
    try:
        _CUSTOM_MODULE_CACHE[key] = (p.stat().st_mtime, mod)
    except OSError:
        pass

    return {
        "ok": True,
        "detail": f"Valid module ({', '.join(found_hooks)})",
        "hooks": found_hooks,
        "sample_queries": sample_queries,
        "sample_year": sample_year,
        "sample_is_tv": sample_is_tv,
    }
