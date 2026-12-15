"""ntfy interactive notifications with up to 3 HTTP POST classification action buttons."""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

from ..classifiers import Classification
from ..core.auth import ACTION_TOKEN_HEADER, AuthStore
from ..core.config import Config, SettingsStore
from ..core.i18n import t
from ..core.state import StateStore
from .base import BaseInteractiveBot

log = logging.getLogger("movarr")


class NtfyInteractiveBot(BaseInteractiveBot):
    """ntfy interactive notifications with up to 3 HTTP POST classification action buttons."""

    id = "ntfy"
    name = "ntfy"

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        session: aiohttp.ClientSession,
        state: StateStore | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session
        self.state = state

    @property
    def _bot_cfg(self) -> dict[str, Any]:
        return self.settings.interactive_bots.get("ntfy", {})

    @property
    def server_url(self) -> str:
        return str(self._bot_cfg.get("server_url") or "https://ntfy.sh").rstrip("/")

    @property
    def topic(self) -> str:
        return str(self._bot_cfg.get("topic") or "").strip().lstrip("/")

    @property
    def enabled(self) -> bool:
        return bool(self._bot_cfg.get("enabled", False) and self.server_url and self.topic)

    def build_prompt_actions(self, item_id: str, suggested_id: str | None) -> list[dict[str, Any]]:
        """Build up to 3 ntfy HTTP POST actions (recommended move, 2nd category, Ignore)."""
        base = self.cfg.web_ui_public_url.rstrip("/")
        if not base:
            return []
        action_url = f"{base}/api/items/{item_id}/action"
        auth = AuthStore(self.state) if self.state is not None else None
        cats = self.settings.categories
        ordered = sorted(cats, key=lambda c: (0 if c.id == suggested_id else 1))
        actions: list[dict[str, Any]] = []
        for cat in ordered[:2]:
            headers = {"Content-Type": "application/json"}
            if auth:
                tok = auth.create_action_token(item_id, "move", cat.id)
                if tok:
                    headers[ACTION_TOKEN_HEADER] = tok
            actions.append({
                "action": "http",
                "label": f"{cat.emoji} {cat.name}",
                "url": action_url,
                "method": "POST",
                "headers": headers,
                "body": json.dumps({"action": "move", "category_id": cat.id}),
                "clear": True,
            })
        ignore_headers = {"Content-Type": "application/json"}
        if auth:
            tok_ign = auth.create_action_token(item_id, "ignore", "")
            if tok_ign:
                ignore_headers[ACTION_TOKEN_HEADER] = tok_ign
        actions.append({
            "action": "http",
            "label": t("bot_ignore_plain", self.settings.ui_language),
            "url": action_url,
            "method": "POST",
            "headers": ignore_headers,
            "body": json.dumps({"action": "ignore", "category_id": ""}),
            "clear": True,
        })
        return actions[:3]

    async def send_prompt(self, item_id: str, name: str, result: Classification) -> None:
        if not self.enabled:
            return
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.cfg.ntfy_bot_token:
            headers["Authorization"] = f"Bearer {self.cfg.ntfy_bot_token}"
        payload: dict[str, Any] = {
            "topic": self.topic,
            "title": t("bot_notif_pending_title", self.settings.ui_language),
            "message": f"{name}\n{result.case_label} — {result.reason}",
            "actions": self.build_prompt_actions(item_id, result.category),
        }
        if self.cfg.web_ui_public_url:
            payload["click"] = self.cfg.web_ui_public_url
        try:
            async with self.session.post(
                self.server_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status >= 300:
                    log.warning("ntfy interactive prompt failed: HTTP %s", resp.status)
        except Exception as exc:
            log.warning("ntfy interactive prompt error: %s", exc)

    async def send_text(self, title: str, message: str) -> None:
        if not self.enabled:
            return
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.cfg.ntfy_bot_token:
            headers["Authorization"] = f"Bearer {self.cfg.ntfy_bot_token}"
        payload: dict[str, Any] = {
            "topic": self.topic,
            "title": title,
            "message": message,
        }
        if self.cfg.web_ui_public_url:
            payload["click"] = self.cfg.web_ui_public_url
        try:
            await self.session.post(
                self.server_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            )
        except Exception as exc:
            log.warning("ntfy send_text error: %s", exc)

    async def send_notification(
        self, title: str, body: str, *, discord_markdown: str | None = None
    ) -> None:
        await self.send_text(title, body)

    async def send_test(
        self,
        overrides: dict[str, Any] | None = None,
        *,
        test_token: str = "",
        expires_at: float = 0.0,
    ) -> tuple[bool, str]:
        ov = overrides or {}
        server_url = str(ov.get("server_url") or "").strip().rstrip("/") or self.server_url
        topic = str(ov.get("topic") or "").strip().lstrip("/") or self.topic
        token = str(ov.get("token") or "").strip() or self.cfg.ntfy_bot_token
        if not server_url or not topic:
            return False, "ntfy Server URL and Topic are required"
        lang = self.settings.ui_language
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        payload: dict[str, Any] = {
            "topic": topic,
            "title": t("notif_test_title", lang),
            "message": t("bot_test_message", lang, bot_name="ntfy"),
        }
        base = self.cfg.web_ui_public_url.rstrip("/")
        if base:
            payload["click"] = base
            if test_token:
                payload["actions"] = [
                    {
                        "action": "http",
                        "label": t("bot_test_confirm_button", lang),
                        "url": f"{base}/api/bots/ntfy/test-ack?token={test_token}",
                        "method": "POST",
                        "clear": True,
                    }
                ]
        try:
            async with self.session.post(
                server_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status in (200, 201, 202):
                    return True, f"Sent test notification to {server_url}/{topic}"
                body = await resp.text()
                return False, f"ntfy HTTP {resp.status}: {body[:120]}"
        except Exception as exc:
            return False, f"ntfy send failed: {exc}"
