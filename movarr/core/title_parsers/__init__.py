"""Pluggable title parser package (1 adapter per file) and runtime registry."""

from .aniparse import AniparseTitleParser
from .anitopy import AnitopyTitleParser
from .base import BaseTitleParser, TitleParseResult
from .builtin import BuiltinTitleParser
from .custom import CustomModuleTitleParser
from .guessit import GuessitTitleParser
from .ptn import PtnTitleParser
from .ptt import PttTitleParser
from .registry import (
    OPTIONAL_PARSER_PACKAGES,
    can_self_install_packages,
    get_recorded_title_parsers,
    install_title_parser_package,
    is_docker_env,
    is_package_available,
    list_title_parser_options,
    record_installed_title_parser,
    resolve_title_parser,
    sync_installed_title_parsers,
)

__all__ = [
    "AniparseTitleParser",
    "AnitopyTitleParser",
    "BaseTitleParser",
    "BuiltinTitleParser",
    "CustomModuleTitleParser",
    "GuessitTitleParser",
    "OPTIONAL_PARSER_PACKAGES",
    "PtnTitleParser",
    "PttTitleParser",
    "TitleParseResult",
    "can_self_install_packages",
    "get_recorded_title_parsers",
    "install_title_parser_package",
    "is_docker_env",
    "is_package_available",
    "list_title_parser_options",
    "record_installed_title_parser",
    "resolve_title_parser",
    "sync_installed_title_parsers",
]
