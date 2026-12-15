"""Built-in zero-dependency title parser adapter."""

from __future__ import annotations

from .. import title_parser as builtin_parser
from .base import BaseTitleParser


class BuiltinTitleParser(BaseTitleParser):
    """Zero-dependency built-in Movarr title parser."""

    id = "builtin"
    label = "Built-in (Default)"

    def parse_titles(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> list[str]:
        return builtin_parser.parse_titles(name, video_exts)

    def parse_year(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> int | None:
        return builtin_parser.parse_year(name, video_exts)

    def has_tv_pattern(self, name: str, inner_name: str | None = None) -> bool:
        return builtin_parser.has_tv_pattern(name)
