"""Optional Aniparse title parser adapter (pip install aniparse)."""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseTitleParser, _as_int_year, _as_str_list, _merge_unique_titles

log = logging.getLogger("movarr.title_parser")


class AniparseTitleParser(BaseTitleParser):
    """Optional title parser adapter backed by aniparse (scoring engine)."""

    id = "aniparse"
    label = "Aniparse"

    def __init__(self, parse_fn: Any | None = None, *, adult_keywords: list[str] | None = None) -> None:
        super().__init__(adult_keywords=adult_keywords)
        if parse_fn is not None:
            self._parse = parse_fn
        else:
            import aniparse  # type: ignore[import-not-found]
            self._parse = aniparse.parse

    def _run(self, name: str) -> dict[str, Any]:
        try:
            res = self._parse(name)
            if hasattr(res, "to_dict"):
                return dict(res.to_dict())
            return dict(res) if isinstance(res, dict) else {}
        except Exception as exc:
            log.warning("Aniparse failed on %r: %s", name, exc)
            return {}

    @staticmethod
    def _series_list(info: dict[str, Any]) -> list[dict[str, Any]]:
        raw = info.get("series")
        if isinstance(raw, list):
            return [s for s in raw if isinstance(s, dict)]
        return []

    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        ext_titles: list[str] = []
        # Case 1: Path context ("folder/inner_file") if available; also keep folder-only parse as safety fallback
        if inner_name:
            for s in self._series_list(self._run(f"{name}/{inner_name}")):
                ext_titles.extend(_as_str_list(s.get("title")))
        for s in self._series_list(self._run(name)):
            ext_titles.extend(_as_str_list(s.get("title")))
        return _merge_unique_titles(ext_titles, [])

    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        targets = (f"{name}/{inner_name}", name) if inner_name else (name,)
        for target in targets:
            for s in self._series_list(self._run(target)):
                years = s.get("year")
                if isinstance(years, list):
                    for entry in reversed(years):
                        if isinstance(entry, dict):
                            # Support both SequenceNumber ({"number": 2024}) and SequenceRange ({"start": {"number": 2013}, "end": ...})
                            val = entry.get("number")
                            if val is None and isinstance(entry.get("start"), dict):
                                val = entry["start"].get("number")
                        else:
                            val = entry
                        y = _as_int_year(val)
                        if y:
                            return y
        return None

    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        target = f"{name}/{inner_name}" if inner_name else name
        for s in self._series_list(self._run(target)):
            if s.get("season") or s.get("episode"):
                return True
        return False
