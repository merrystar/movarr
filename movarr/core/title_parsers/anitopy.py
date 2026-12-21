"""Optional Anitopy title parser adapter (pip install anitopy)."""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseTitleParser, _as_int_year, _as_str_list, _merge_unique_titles

log = logging.getLogger("movarr.title_parser")


class AnitopyTitleParser(BaseTitleParser):
    """Optional title parser adapter backed by anitopy / Anitomy."""

    id = "anitopy"
    label = "Anitopy"

    def __init__(self, parse_fn: Any | None = None, *, adult_keywords: list[str] | None = None) -> None:
        super().__init__(adult_keywords=adult_keywords)
        if parse_fn is not None:
            self._parse = parse_fn
        else:
            import anitopy  # type: ignore[import-not-found]
            self._parse = anitopy.parse

    def _run(self, name: str) -> dict[str, Any]:
        try:
            res = self._parse(name)
            return dict(res) if isinstance(res, dict) else {}
        except Exception as exc:
            log.warning("Anitopy failed on %r: %s", name, exc)
            return {}

    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        info = self._run(name)
        ext_titles = _as_str_list(info.get("anime_title"))
        return _merge_unique_titles(ext_titles, [])

    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        info = self._run(name)
        return _as_int_year(info.get("anime_year"))

    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        info = self._run(name)
        is_tv = any(
            info.get(k) is not None
            for k in ("anime_season", "episode_number", "episode_number_alt")
        )
        return bool(is_tv)
