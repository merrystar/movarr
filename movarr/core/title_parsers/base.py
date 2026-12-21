"""Abstract base class and shared normalization helpers for pluggable title parsers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .. import title_parser as builtin_parser
from ..title_parser import TitleParseResult


def _as_str_list(val: Any) -> list[str]:
    if isinstance(val, str):
        s = val.strip()
        return [s] if s else []
    if isinstance(val, (list, tuple)):
        out: list[str] = []
        for item in val:
            s = str(item or "").strip()
            if s:
                out.append(s)
        return out
    return []


def _as_int_year(val: Any) -> int | None:
    if isinstance(val, (list, tuple)) and val:
        val = val[-1]
    if isinstance(val, int) and 1900 <= val <= 2099:
        return val
    s = str(val or "").strip()
    if len(s) == 4 and s.isdigit():
        y = int(s)
        if 1900 <= y <= 2099:
            return y
    return None


def _merge_unique_titles(primary: list[str], fallback: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for t in (*primary, *fallback):
        s = str(t or "").strip()
        if not s:
            continue
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


class BaseTitleParser(ABC):
    """Abstract contract for Movarr title parser backends."""

    id: str = "builtin"
    label: str = "Built-in (Default)"

    def __init__(self, *, adult_keywords: list[str] | None = None) -> None:
        # None keeps built-in default patterns (same as is_adult_suspect(..., keywords=None)).
        # A list, including empty, replaces those defaults. Compile once at construction.
        self.adult_keywords = None if adult_keywords is None else [str(x) for x in adult_keywords]
        self._adult_patterns = builtin_parser.adult_patterns_for(self.adult_keywords)

    @abstractmethod
    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        ...

    @abstractmethod
    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        ...

    @abstractmethod
    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        ...

    def parse(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> TitleParseResult:
        """Return titles, year, TV flag, and adult suspect in one result.

        Optional parsers keep their existing per-field methods; season/episode stay empty unless a
        subclass fills them. Folder/sibling context is a Built-in concern used by .plexmatch.
        """
        return TitleParseResult(
            titles=self.parse_titles(name, video_exts, inner_name=inner_name),
            year=self.parse_year(name, video_exts, inner_name=inner_name),
            is_tv=self.has_tv_pattern(name, inner_name=inner_name),
            adult_suspect=self.is_adult_suspect(name),
        )

    def is_adult_suspect(self, name: str, keywords: list[str] | None = None) -> bool:
        """Match injected adult patterns. An explicit keywords list still overrides for callers/tests."""
        if keywords is not None:
            return builtin_parser.is_adult_suspect(name, keywords)
        return builtin_parser.name_matches_adult_patterns(name, self._adult_patterns)
