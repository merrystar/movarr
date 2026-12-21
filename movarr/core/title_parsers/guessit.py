"""Optional GuessIt title parser adapter (pip install guessit)."""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseTitleParser, _as_int_year, _as_str_list, _merge_unique_titles

log = logging.getLogger("movarr.title_parser")


class GuessitTitleParser(BaseTitleParser):
    """Optional title parser adapter backed by guessit."""

    id = "guessit"
    label = "GuessIt"

    def __init__(self, guessit_fn: Any | None = None, *, adult_keywords: list[str] | None = None) -> None:
        super().__init__(adult_keywords=adult_keywords)
        if guessit_fn is not None:
            self._guessit = guessit_fn
        else:
            from guessit import guessit  # type: ignore[import-not-found]
            self._guessit = guessit

    def _run(self, name: str) -> dict[str, Any]:
        try:
            res = self._guessit(name)
            return dict(res) if res else {}
        except Exception as exc:
            log.warning("GuessIt failed on %r: %s", name, exc)
            return {}

    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        ext_titles: list[str] = []
        # Case 1: Path context ("folder/inner_file") if available; also keep folder-only parse as safety fallback
        if inner_name:
            path_info = self._run(f"{name}/{inner_name}")
            ext_titles.extend(_as_str_list(path_info.get("title")) + _as_str_list(path_info.get("alternative_title")))
        info = self._run(name)
        ext_titles.extend(_as_str_list(info.get("title")) + _as_str_list(info.get("alternative_title")))
        return _merge_unique_titles(ext_titles, [])

    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        if inner_name:
            y = _as_int_year(self._run(f"{name}/{inner_name}").get("year"))
            if y:
                return y
        info = self._run(name)
        return _as_int_year(info.get("year"))

    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        target = f"{name}/{inner_name}" if inner_name else name
        info = self._run(target)
        is_tv = (
            info.get("type") == "episode"
            or info.get("season") is not None
            or info.get("episode") is not None
        )
        return bool(is_tv)
