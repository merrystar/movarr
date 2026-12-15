"""Abstract base class (ABC) for all interactive classification bots."""

from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from typing import Awaitable, Callable, Protocol

from ..classifiers import Classification

ActionHandler = Callable[[str, str, str], Awaitable[tuple[bool, str]]]


class TorrentAddHandler(Protocol):
    async def __call__(
        self,
        *,
        magnet: str = "",
        torrent_bytes: bytes | None = None,
        filename: str = "",
        backend: str = "",
    ) -> tuple[bool, str]: ...


_MAGNET_RE = re.compile(r"magnet:\?[^\s<>\"'|]+", re.IGNORECASE)


def extract_magnet_links(text: str) -> list[str]:
    """Extract deduplicated magnet:? URIs from plain text or Slack/Discord formatted messages."""
    if not text:
        return []
    unescaped = html.unescape(text)
    seen: set[str] = set()
    out: list[str] = []
    for match in _MAGNET_RE.finditer(unescaped):
        uri = match.group(0).rstrip(".,);]>")
        if uri and uri not in seen:
            seen.add(uri)
            out.append(uri)
    return out


class BaseInteractiveBot(ABC):
    """Unified interface for interactive classification bots (Discord, Telegram, Slack, ntfy)."""

    @property
    @abstractmethod
    def id(self) -> str:
        """Stable machine identifier (e.g. 'discord', 'telegram', 'slack', 'ntfy')."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable bot name."""

    @property
    @abstractmethod
    def enabled(self) -> bool:
        """Whether this bot is configured and enabled in current settings."""

    async def start(self) -> None:
        """Start background listener loop if this bot uses one."""

    async def stop(self) -> None:
        """Stop background listener loop if this bot uses one."""

    @abstractmethod
    async def send_prompt(self, item_id: str, name: str, result: Classification) -> None:
        """Send an interactive classification prompt for a pending media item."""

    @abstractmethod
    async def send_notification(
        self, title: str, body: str, *, discord_markdown: str | None = None
    ) -> None:
        """Send a plain/formatted status notification."""

    _confirm_test_fn: Callable[..., tuple[bool, str]] | None = None
    _register_temp_task_fn: Callable[[str, Any], None] | None = None

    def set_test_hooks(
        self,
        confirm_fn: Callable[..., tuple[bool, str]],
        register_temp_task_fn: Callable[[str, Any], None],
    ) -> None:
        self._confirm_test_fn = confirm_fn
        self._register_temp_task_fn = register_temp_task_fn

    @abstractmethod
    async def send_test(
        self,
        overrides: dict[str, Any] | None = None,
        *,
        test_token: str = "",
        expires_at: float = 0.0,
    ) -> tuple[bool, str]:
        """Send a test message to verify bot connectivity and return (ok, detail)."""
