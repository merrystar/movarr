"""Bespoke async HTTP notification providers (Bark, Discord Webhook, Telegram, ntfy, Gotify, Pushover, Slack)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from ..core.config import Config, NotificationProviderRule, SettingsStore
from ..core.i18n import t

log = logging.getLogger("movarr")


class NotificationManager:
    """Dispatches notifications directly via aiohttp to configured bespoke providers."""

    def __init__(
        self, cfg: Config, settings: SettingsStore, session: aiohttp.ClientSession | None = None
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session

    @property
    def enabled(self) -> bool:
        return any(p.enabled for p in self.settings.notification_providers)

    @staticmethod
    def build_request(
        provider: NotificationProviderRule,
        title: str,
        body: str,
        click_url: str = "",
        event: str = "info",
    ) -> tuple[str, dict[str, str], dict[str, Any] | str]:
        """Build (url, headers, json_or_text_body) for a bespoke notification provider."""
        c = provider.config
        ptype = provider.type

        if ptype == "bark":
            server = str(c.get("server_url") or "https://api.day.app").rstrip("/")
            device_key = str(c.get("device_key") or "").strip()
            if not device_key:
                raise ValueError("Bark device_key is required")
            payload: dict[str, Any] = {
                "device_key": device_key,
                "title": title,
                "body": body,
            }
            if c.get("group"):
                payload["group"] = str(c["group"])
            if c.get("sound"):
                payload["sound"] = str(c["sound"])
            if click_url:
                payload["url"] = click_url
            return f"{server}/push", {"Content-Type": "application/json"}, payload

        if ptype == "discord_webhook":
            webhook_url = str(c.get("webhook_url") or "").strip()
            if not webhook_url:
                raise ValueError("Discord webhook_url is required")
            color_map = {"auto_move": 0x22C55E, "pending": 0xF59E0B, "error": 0xEF4444}
            embed: dict[str, Any] = {
                "title": title,
                "description": body,
                "color": color_map.get(event, 0x38BDF8),
            }
            if click_url:
                embed["url"] = click_url
            return webhook_url, {"Content-Type": "application/json"}, {"embeds": [embed]}

        if ptype == "telegram":
            bot_token = str(c.get("bot_token") or "").strip()
            chat_id = str(c.get("chat_id") or "").strip()
            if not bot_token or not chat_id:
                raise ValueError("Telegram bot_token and chat_id are required")
            text = f"<b>{title}</b>\n{body}"
            if click_url and click_url not in body:
                text += f"\n{click_url}"
            return (
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                {"Content-Type": "application/json"},
                {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
            )

        if ptype == "ntfy":
            server = str(c.get("server_url") or "https://ntfy.sh").rstrip("/")
            topic = str(c.get("topic") or "").strip().lstrip("/")
            if not topic:
                raise ValueError("ntfy topic is required")
            # Use ntfy JSON publish API so non-ASCII/Korean titles are UTF-8 safe
            headers: dict[str, str] = {"Content-Type": "application/json"}
            if c.get("token"):
                headers["Authorization"] = f"Bearer {c['token']}"
            payload = {
                "topic": topic,
                "title": title,
                "message": body,
            }
            if click_url:
                payload["click"] = click_url
                payload["actions"] = [{"action": "view", "label": "Open Movarr", "url": click_url}]
            return server, headers, payload

        if ptype == "gotify":
            server = str(c.get("server_url") or "").rstrip("/")
            token = str(c.get("app_token") or "").strip()
            if not server or not token:
                raise ValueError("Gotify server_url and app_token are required")
            try:
                priority = int(c.get("priority", 5))
            except (TypeError, ValueError):
                priority = 5
            msg = f"{body}\n{click_url}" if (click_url and click_url not in body) else body
            return (
                f"{server}/message?token={token}",
                {"Content-Type": "application/json"},
                {"title": title, "message": msg, "priority": priority},
            )

        if ptype == "pushover":
            user_key = str(c.get("user_key") or "").strip()
            app_token = str(c.get("app_token") or "").strip()
            if not user_key or not app_token:
                raise ValueError("Pushover user_key and app_token are required")
            payload = {
                "token": app_token,
                "user": user_key,
                "title": title,
                "message": body,
            }
            if click_url:
                payload["url"] = click_url
                payload["url_title"] = "Open Movarr"
            return "https://api.pushover.net/1/messages.json", {"Content-Type": "application/json"}, payload

        if ptype == "slack":
            webhook_url = str(c.get("webhook_url") or "").strip()
            if not webhook_url:
                raise ValueError("Slack webhook_url is required")
            text = f"*{title}*\n{body}"
            if click_url and click_url not in body:
                text += f"\n<{click_url}|Open Movarr>"
            return webhook_url, {"Content-Type": "application/json"}, {"text": text}

        raise ValueError(f"Unsupported notification provider: {ptype}")

    async def _send_one(
        self,
        provider: NotificationProviderRule,
        title: str,
        body: str,
        click_url: str = "",
        event: str = "info",
    ) -> tuple[bool, str]:
        if self.session is None:
            return False, "HTTP session is not initialized"
        try:
            url, headers, payload = self.build_request(provider, title, body, click_url=click_url, event=event)
        except ValueError as exc:
            return False, str(exc)

        try:
            kwargs: dict[str, Any] = {
                "headers": headers,
                "timeout": aiohttp.ClientTimeout(total=15),
            }
            if isinstance(payload, str):
                kwargs["data"] = payload.encode("utf-8")
            else:
                kwargs["json"] = payload
            async with self.session.post(url, **kwargs) as resp:
                if 200 <= resp.status < 300:
                    return True, f"Sent via {provider.name} (HTTP {resp.status})"
                err_body = (await resp.text())[:160]
                return False, f"HTTP {resp.status}: {err_body}"
        except Exception as exc:
            return False, str(exc)

    async def notify(self, event: str, title: str, body: str, click_url: str = "") -> int:
        """Send notification to all enabled providers subscribed to the given event."""
        event_attr = {
            "auto_move": "notify_on_auto_move",
            "pending": "notify_on_pending",
            "error": "notify_on_error",
        }.get(event)
        targets = [
            p
            for p in self.settings.notification_providers
            if p.enabled and (not event_attr or getattr(p, event_attr, True))
        ]
        if not targets:
            return 0
        results = await asyncio.gather(
            *(self._send_one(p, title, body, click_url=click_url, event=event) for p in targets)
        )
        ok_count = 0
        for p, (ok, detail) in zip(targets, results):
            if ok:
                ok_count += 1
            else:
                log.warning("Notification failed [%s/%s]: %s", p.type, p.name, detail)
        return ok_count

    async def send_test(self, provider_dict: dict[str, Any]) -> tuple[bool, str]:
        rule = NotificationProviderRule.from_dict(provider_dict)
        click_url = self.cfg.web_ui_public_url if self.cfg.web_ui_enabled else ""
        lang = self.settings.ui_language
        return await self._send_one(
            rule,
            t("notif_test_title", lang),
            t("notif_test_body", lang, provider_name=rule.name),
            click_url=click_url,
            event="info",
        )
