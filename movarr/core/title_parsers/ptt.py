"""Optional PTT / Parsett title parser adapter (pip install parsett)."""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseTitleParser, _as_int_year, _as_str_list, _merge_unique_titles

log = logging.getLogger("movarr.title_parser")


class PttTitleParser(BaseTitleParser):
    """Optional title parser adapter backed by PTT / parsett."""

    id = "ptt"
    label = "PTT / Parsett"

    def __init__(self, parse_title_fn: Any | None = None, *, adult_keywords: list[str] | None = None) -> None:
        super().__init__(adult_keywords=adult_keywords)
        if parse_title_fn is not None:
            self._parse_title = parse_title_fn
        else:
            from PTT import parse_title  # type: ignore[import-not-found]
            self._parse_title = parse_title

    def _run(self, name: str) -> dict[str, Any]:
        try:
            res = self._parse_title(name)
            return dict(res) if isinstance(res, dict) else {}
        except Exception as exc:
            log.warning("PTT failed on %r: %s", name, exc)
            return {}

    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        info = self._run(name)
        ext_titles = _as_str_list(info.get("title"))
        return _merge_unique_titles(ext_titles, [])

    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        info = self._run(name)
        return _as_int_year(info.get("year"))

    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        info = self._run(name)
        is_tv = bool(info.get("seasons")) or bool(info.get("episodes"))
        return is_tv

    def is_adult_suspect(self, name: str, keywords: list[str] | None = None) -> bool:
        info = self._run(name)
        if bool(info.get("adult")):
            return True
        return super().is_adult_suspect(name, keywords)
