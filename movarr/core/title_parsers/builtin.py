"""Built-in zero-dependency title parser adapter."""

from __future__ import annotations

from .. import title_parser as builtin_parser
from ..title_parser import TitleParseResult
from .base import BaseTitleParser


class BuiltinTitleParser(BaseTitleParser):
    """Zero-dependency built-in Movarr title parser."""

    id = "builtin"
    label = "Built-in (Default)"

    def __init__(self, *, adult_keywords: list[str] | None = None) -> None:
        super().__init__(adult_keywords=adult_keywords)

    def parse(
        self,
        name: str,
        video_exts: set[str] | frozenset[str] | None = None,
        inner_name: str | None = None,
    ) -> TitleParseResult:
        parsed = builtin_parser.parse(name, video_exts, inner_name=inner_name)
        # Historical parse_titles/parse_year/has_tv_pattern parsed `name` as given.
        # Keep those fields identical for callers such as compare; season/episode still
        # come from parse(), which uses parent-directory context on relative paths.
        return TitleParseResult(
            titles=builtin_parser.parse_titles(name, video_exts),
            year=builtin_parser.parse_year(name, video_exts),
            is_tv=builtin_parser.has_tv_pattern(name),
            season=parsed.season,
            episode=parsed.episode,
            episode_end=parsed.episode_end,
            is_special=parsed.is_special,
            episode_hint=parsed.episode_hint,
            adult_suspect=self.is_adult_suspect(name),
        )

    def parse_folder(
        self,
        rel_files: list[str],
        *,
        skip: set[str] | frozenset[str] | None = None,
        video_exts: set[str] | frozenset[str] | None = None,
    ) -> dict[str, TitleParseResult]:
        return builtin_parser.parse_folder(rel_files, skip=skip, video_exts=video_exts)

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
