"""Slack interactive bot using Socket Mode WebSocket and Block Kit buttons."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

import aiohttp

from ..classifiers import Classification
from ..core.config import Config, SettingsStore
from ..core.i18n import t
from .base import ActionHandler, BaseInteractiveBot, TorrentAddHandler, extract_magnet_links

log = logging.getLogger("movarr")


class SlackInteractiveBot(BaseInteractiveBot):
    """Slack interactive bot using Socket Mode WebSocket and Block Kit buttons."""

    id = "slack"
    name = "Slack"

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        session: aiohttp.ClientSession,
        action_handler: ActionHandler,
        torrent_add_handler: TorrentAddHandler | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.session = session
        self.action_handler = action_handler
        self.torrent_add_handler = torrent_add_handler
        self._task: asyncio.Task[None] | None = None
        self._active_tokens: tuple[str, str] = ("", "")

    @property
    def _bot_cfg(self) -> dict[str, Any]:
        return self.settings.interactive_bots.get("slack", {})

    @property
    def channel_id(self) -> str:
        return str(self._bot_cfg.get("channel_id", "")).strip()

    @property
    def enabled(self) -> bool:
        return bool(
            self._bot_cfg.get("enabled", False)
            and self.cfg.slack_app_token
            and self.cfg.slack_bot_token
            and self.channel_id
        )

    async def start(self) -> None:
        if not self.enabled:
            return
        cur_tokens = (self.cfg.slack_app_token, self.cfg.slack_bot_token)
        if self._task and not self._task.done():
            if self._active_tokens == cur_tokens:
                return
            log.info("Slack bot token changed; reconnecting Socket Mode")
            await self.stop()
        self._active_tokens = cur_tokens
        self._task = asyncio.create_task(self._socket_loop())
        log.info("Slack Socket Mode bot started (channel=%s)", self.channel_id)

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        self._active_tokens = ("", "")

    async def _open_socket_url(self) -> str | None:
        headers = {"Authorization": f"Bearer {self.cfg.slack_app_token}"}
        async with self.session.post(
            "https://slack.com/api/apps.connections.open",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            data = await resp.json()
            if data.get("ok") and data.get("url"):
                return str(data["url"])
            log.warning("Slack apps.connections.open failed: %s", data.get("error"))
            return None

    async def _socket_loop(self) -> None:
        while self.enabled:
            try:
                ws_url = await self._open_socket_url()
                if not ws_url:
                    await asyncio.sleep(10)
                    continue
                async with self.session.ws_connect(ws_url, heartbeat=25) as ws:
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        frame = json.loads(msg.data)
                        env_id = frame.get("envelope_id")
                        if env_id:
                            await ws.send_json({"envelope_id": env_id})
                        if frame.get("type") == "interactive":
                            await self._handle_interaction(frame.get("payload") or {})
                        elif frame.get("type") == "events_api":
                            event = (frame.get("payload") or {}).get("event") or {}
                            if event.get("type") == "message":
                                await self._handle_message(event)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning("Slack Socket Mode error: %s", exc)
                await asyncio.sleep(8)

    async def _handle_message(self, event: dict[str, Any]) -> None:
        if not self.torrent_add_handler:
            return
        if event.get("bot_id") or event.get("subtype") in ("bot_message", "message_changed", "message_deleted"):
            return
        if str(event.get("channel") or "") != self.channel_id:
            return

        replies: list[str] = []
        for magnet in extract_magnet_links(str(event.get("text") or "")):
            ok, detail = await self.torrent_add_handler(magnet=magnet)
            replies.append(f"{'✅' if ok else '⚠️'} {detail}")

        for fobj in event.get("files") or []:
            if not isinstance(fobj, dict):
                continue
            fname = str(fobj.get("name") or "")
            dl_url = str(fobj.get("url_private_download") or fobj.get("url_private") or "")
            if fname.lower().endswith(".torrent") and dl_url:
                try:
                    async with self.session.get(
                        dl_url,
                        headers={"Authorization": f"Bearer {self.cfg.slack_bot_token}"},
                        timeout=aiohttp.ClientTimeout(total=30),
                    ) as fresp:
                        fresp.raise_for_status()
                        raw = await fresp.read()
                    ok, detail = await self.torrent_add_handler(torrent_bytes=raw, filename=fname)
                    replies.append(f"{'✅' if ok else '⚠️'} {detail}")
                except Exception as exc:
                    replies.append(f"⚠️ Failed to download `{fname}`: {exc}")

        if replies:
            payload: dict[str, Any] = {"channel": self.channel_id, "text": "\n".join(replies)}
            if event.get("ts"):
                payload["thread_ts"] = event["ts"]
            try:
                await self.session.post(
                    "https://slack.com/api/chat.postMessage",
                    headers={"Authorization": f"Bearer {self.cfg.slack_bot_token}"},
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=15),
                )
            except Exception as exc:
                log.warning("Slack torrent reply failed: %s", exc)

    async def _handle_interaction(
        self, payload: dict[str, Any], *, bot_token_override: str = ""
    ) -> bool:
        actions = payload.get("actions") or []
        if not actions:
            return False
        val = str(actions[0].get("value", ""))
        if not val.startswith("mv:"):
            return False
        btok = bot_token_override or self.cfg.slack_bot_token
        if val.startswith("mv:test:"):
            test_token = val[len("mv:test:"):]
            ok, msg_text = (
                self._confirm_test_fn(test_token, edited=True)
                if self._confirm_test_fn
                else (True, t("bot_test_confirmed", self.settings.ui_language))
            )
            ch = (payload.get("channel") or {}).get("id")
            ts = (payload.get("message") or {}).get("ts")
            if ch and ts:
                try:
                    await self.session.post(
                        "https://slack.com/api/chat.update",
                        headers={"Authorization": f"Bearer {btok}"},
                        json={"channel": ch, "ts": ts, "text": msg_text, "blocks": []},
                        timeout=aiohttp.ClientTimeout(total=10),
                    )
                except Exception as exc:
                    log.warning("Slack test chat.update failed: %s", exc)
            return ok
        parts = val.split(":", 3)
        if len(parts) != 4:
            return False
        _, action, cat_id, iid = parts
        ok, detail = await self.action_handler(iid, action, cat_id)
        ch = (payload.get("channel") or {}).get("id")
        ts = (payload.get("message") or {}).get("ts")
        if ok and ch and ts:
            text = f"✅ {detail}" if action == "move" else f"🙈 {detail}"
            try:
                await self.session.post(
                    "https://slack.com/api/chat.update",
                    headers={"Authorization": f"Bearer {btok}"},
                    json={"channel": ch, "ts": ts, "text": text, "blocks": []},
                    timeout=aiohttp.ClientTimeout(total=10),
                )
            except Exception as exc:
                log.warning("Slack chat.update failed: %s", exc)
        return ok

    async def send_prompt(self, item_id: str, name: str, result: Classification) -> None:
        if not self.enabled:
            return
        elements: list[dict[str, Any]] = []
        for idx, cat in enumerate(self.settings.categories[:24]):
            btn: dict[str, Any] = {
                "type": "button",
                "text": {"type": "plain_text", "text": f"{cat.emoji} {cat.name}"[:75]},
                "action_id": f"mv_act_{idx}",
                "value": f"mv:move:{cat.id}:{item_id}",
            }
            if cat.id == result.category:
                btn["style"] = "primary"
            elements.append(btn)
        lang = self.settings.ui_language
        elements.append({
            "type": "button",
            "text": {"type": "plain_text", "text": t("bot_ignore_button", lang)[:75]},
            "style": "danger",
            "action_id": "mv_act_ignore",
            "value": f"mv:ignore::{item_id}",
        })
        blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": t(
                        "bot_prompt_slack",
                        lang,
                        name=name,
                        case_label=result.case_label,
                        reason=result.reason,
                    ),
                },
            },
            {"type": "actions", "elements": elements[:25]},
        ]
        try:
            await self.session.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {self.cfg.slack_bot_token}"},
                json={
                    "channel": self.channel_id,
                    "text": t("bot_prompt_slack_fallback", lang, name=name),
                    "blocks": blocks,
                },
                timeout=aiohttp.ClientTimeout(total=15),
            )
        except Exception as exc:
            log.warning("Slack send_prompt error: %s", exc)

    async def send_text(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            await self.session.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {self.cfg.slack_bot_token}"},
                json={"channel": self.channel_id, "text": text},
                timeout=aiohttp.ClientTimeout(total=15),
            )
        except Exception as exc:
            log.warning("Slack send_text error: %s", exc)

    async def send_notification(
        self, title: str, body: str, *, discord_markdown: str | None = None
    ) -> None:
        await self.send_text(f"{title}\n{body}")

    async def _temp_socket_test(
        self, ws_url: str, bot_token: str, test_token: str, expires_at: float
    ) -> None:
        import time

        try:
            async with self.session.ws_connect(ws_url, heartbeat=30) as ws:
                while time.time() < expires_at:
                    remaining = max(0.5, expires_at - time.time())
                    try:
                        msg = await asyncio.wait_for(ws.receive(), timeout=remaining)
                    except asyncio.TimeoutError:
                        return
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            return
                        continue
                    try:
                        envelope = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    eid = envelope.get("envelope_id")
                    if eid:
                        await ws.send_json({"envelope_id": eid})
                    if envelope.get("type") == "interactive":
                        payload = envelope.get("payload") or {}
                        actions = payload.get("actions") or []
                        if actions and str(actions[0].get("value", "")) == f"mv:test:{test_token}":
                            await self._handle_interaction(payload, bot_token_override=bot_token)
                            return
        except asyncio.CancelledError:
            return
        except Exception as exc:
            log.debug("Slack temp socket test listener ended: %s", exc)

    async def send_test(
        self,
        overrides: dict[str, Any] | None = None,
        *,
        test_token: str = "",
        expires_at: float = 0.0,
    ) -> tuple[bool, str]:
        ov = overrides or {}
        bot_token = str(ov.get("bot_token") or "").strip() or self.cfg.slack_bot_token
        app_token = str(ov.get("app_token") or "").strip() or self.cfg.slack_app_token
        channel_id = str(ov.get("channel_id") or "").strip() or self.channel_id
        if not bot_token:
            return False, "Slack Bot Token is not configured"
        if not channel_id:
            return False, "Slack Channel ID is not configured"
        lang = self.settings.ui_language
        ws_url: str | None = None
        try:
            if app_token:
                async with self.session.post(
                    "https://slack.com/api/apps.connections.open",
                    headers={"Authorization": f"Bearer {app_token}"},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as sresp:
                    sdata = await sresp.json()
                    if not sdata.get("ok"):
                        return False, f"Slack App-Level Token error: {sdata.get('error', 'unknown')}"
                    ws_url = str(sdata.get("url") or "") or None
            text = t("bot_test_message", lang, bot_name="Slack")
            body: dict[str, Any] = {"channel": channel_id, "text": text}
            if test_token:
                body["blocks"] = [
                    {"type": "section", "text": {"type": "mrkdwn", "text": text}},
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": t("bot_test_confirm_button", lang)[:75]},
                                "style": "primary",
                                "action_id": "mv_test_confirm",
                                "value": f"mv:test:{test_token}",
                            }
                        ],
                    },
                ]
            async with self.session.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {bot_token}"},
                json=body,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                data = await resp.json()
                if data.get("ok"):
                    is_live = bool(self._task and not self._task.done() and app_token == self.cfg.slack_app_token)
                    if test_token and expires_at and ws_url and not is_live and self._register_temp_task_fn:
                        task = asyncio.create_task(
                            self._temp_socket_test(ws_url, bot_token, test_token, expires_at)
                        )
                        self._register_temp_task_fn(self.id, task)
                    return True, f"Sent test message to Slack channel {channel_id}"
                return False, f"Slack API error: {data.get('error', 'unknown')}"
        except Exception as exc:
            return False, f"Slack send failed: {exc}"
