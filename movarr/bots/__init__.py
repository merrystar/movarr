"""Unified hub managing all interactive classification bots (Discord, Telegram, Slack, ntfy)."""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any

import aiohttp

from ..classifiers import Classification
from ..core.config import Config, SettingsStore
from ..core.i18n import t
from ..core.state import StateStore
from .base import ActionHandler, BaseInteractiveBot, TorrentAddHandler
from .discord import DiscordInteractiveBot
from .ntfy import NtfyInteractiveBot
from .slack import SlackInteractiveBot
from .telegram import TelegramInteractiveBot


class InteractiveBotHub:
    """Manages all registered BaseInteractiveBot instances symmetrically."""

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        state: StateStore,
        session: aiohttp.ClientSession,
        action_handler: ActionHandler,
        torrent_add_handler: TorrentAddHandler | None = None,
    ) -> None:
        self.discord = DiscordInteractiveBot(
            cfg, settings, state, action_handler, torrent_add_handler=torrent_add_handler
        )
        self.telegram = TelegramInteractiveBot(
            cfg, settings, session, action_handler, torrent_add_handler=torrent_add_handler
        )
        self.slack = SlackInteractiveBot(
            cfg, settings, session, action_handler, torrent_add_handler=torrent_add_handler
        )
        self.ntfy = NtfyInteractiveBot(cfg, settings, session, state=state)
        self._settings = settings
        self._pending_tests: dict[str, dict[str, Any]] = {}
        self._temp_tasks: dict[str, asyncio.Task[None]] = {}
        self._bots: list[BaseInteractiveBot] = [
            self.discord,
            self.telegram,
            self.slack,
            self.ntfy,
        ]
        for bot in self._bots:
            bot.set_test_hooks(self.confirm_test_token, self.register_temp_task)

    @property
    def bots(self) -> list[BaseInteractiveBot]:
        return list(self._bots)

    async def start(self) -> None:
        await self.reload_from_settings()

    async def stop(self) -> None:
        for bot_id in list(self._temp_tasks):
            self.cancel_temp_task(bot_id)
        await asyncio.gather(*(bot.stop() for bot in self._bots))

    async def reload_from_settings(self) -> None:
        for bot in self._bots:
            if bot.enabled:
                # Cancel any temporary test listener before starting the persistent bot
                self.cancel_temp_task(bot.id)
                await bot.start()
            else:
                await bot.stop()

    async def ask_all(self, item_id: str, name: str, result: Classification) -> None:
        await asyncio.gather(*(bot.send_prompt(item_id, name, result) for bot in self._bots))

    async def notify_text(self, title: str, body: str, discord_markdown: str | None = None) -> None:
        await asyncio.gather(
            *(bot.send_notification(title, body, discord_markdown=discord_markdown) for bot in self._bots)
        )

    def get_bot(self, bot_id: str) -> BaseInteractiveBot | None:
        target = bot_id.strip().lower()
        for bot in self._bots:
            if bot.id == target:
                return bot
        return None

    def register_temp_task(self, bot_id: str, task: asyncio.Task[None]) -> None:
        self.cancel_temp_task(bot_id)
        self._temp_tasks[bot_id] = task

    def cancel_temp_task(self, bot_id: str) -> None:
        old = self._temp_tasks.pop(bot_id, None)
        if old and not old.done():
            old.cancel()

    def _prune_tests(self) -> None:
        now = time.time()
        for tok, rec in list(self._pending_tests.items()):
            if now - float(rec.get("expires_at", 0.0)) > 300:
                self._pending_tests.pop(tok, None)

    def create_test_token(self, bot_id: str, ttl_sec: float = 60.0) -> tuple[str, float]:
        self._prune_tests()
        tok = secrets.token_urlsafe(9)
        now = time.time()
        expires_at = now + ttl_sec
        self._pending_tests[tok] = {
            "bot_id": bot_id,
            "status": "waiting",
            "created_at": now,
            "expires_at": expires_at,
            "confirmed_at": None,
            "edited": False,
        }
        return tok, expires_at

    def confirm_test_token(self, token: str, *, edited: bool = False) -> tuple[bool, str]:
        lang = self._settings.ui_language
        rec = self._pending_tests.get(token)
        if not rec or time.time() > float(rec.get("expires_at", 0.0)):
            if rec:
                rec["status"] = "expired"
            return False, t("bot_test_expired", lang)
        rec["status"] = "confirmed"
        rec["confirmed_at"] = time.time()
        rec["edited"] = bool(edited)
        return True, t("bot_test_confirmed", lang)

    def get_test_status(self, bot_id: str, token: str) -> dict[str, Any]:
        rec = self._pending_tests.get(token)
        if not rec or rec.get("bot_id") != bot_id:
            return {"status": "unknown", "remaining_sec": 0, "edited": False}
        now = time.time()
        rem = max(0, int(round(float(rec["expires_at"]) - now)))
        st = str(rec["status"])
        if st == "waiting" and rem <= 0:
            rec["status"] = "expired"
            st = "expired"
        return {
            "status": st,
            "remaining_sec": rem,
            "edited": bool(rec.get("edited", False)),
            "expires_at": float(rec["expires_at"]),
        }

    async def test_bot(
        self, bot_id: str, overrides: dict[str, Any] | None = None
    ) -> tuple[bool, str, str, float]:
        bot = self.get_bot(bot_id)
        if not bot:
            return False, f"Unknown interactive bot: {bot_id}", "", 0.0
        test_token, expires_at = self.create_test_token(bot.id, ttl_sec=60.0)
        ok, detail = await bot.send_test(
            overrides=overrides, test_token=test_token, expires_at=expires_at
        )
        if not ok:
            self._pending_tests.pop(test_token, None)
            return False, detail, "", 0.0
        return True, detail, test_token, expires_at


__all__ = [
    "ActionHandler",
    "BaseInteractiveBot",
    "DiscordInteractiveBot",
    "InteractiveBotHub",
    "NtfyInteractiveBot",
    "SlackInteractiveBot",
    "TelegramInteractiveBot",
    "TorrentAddHandler",
]
