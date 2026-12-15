"""Telegram interactive bot using Long Polling and Inline Keyboard buttons."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

import aiohttp

from ..classifiers import Classification
from ..core.config import Config, SettingsStore
from ..core.i18n import t
from .base import ActionHandler, BaseInteractiveBot, TorrentAddHandler, extract_magnet_links

log = logging.getLogger("movarr")


class TelegramInteractiveBot(BaseInteractiveBot):
    """Telegram interactive bot using Long Polling and Inline Keyboard buttons."""

    id = "telegram"
    name = "Telegram"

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
        self._offset = 0
        self._active_token: str = ""
        self._last_seen_chat_id: str = ""

    @property
    def _bot_cfg(self) -> dict[str, Any]:
        return self.settings.interactive_bots.get("telegram", {})

    @property
    def chat_id(self) -> str:
        return str(self._bot_cfg.get("chat_id", "")).strip()

    @property
    def enabled(self) -> bool:
        return bool(self._bot_cfg.get("enabled", False) and self.cfg.telegram_bot_token and self.chat_id)

    def _api(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.cfg.telegram_bot_token}/{method}"

    async def start(self) -> None:
        if not self.enabled:
            return
        if self._task and not self._task.done():
            if self._active_token == self.cfg.telegram_bot_token:
                return
            log.info("Telegram bot token changed; restarting polling loop")
            await self.stop()
        self._active_token = self.cfg.telegram_bot_token
        self._task = asyncio.create_task(self._poll_loop())
        log.info("Telegram interactive bot polling started (chat_id=%s)", self.chat_id)

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        self._active_token = ""

    async def _poll_loop(self) -> None:
        while self.enabled:
            try:
                payload = {
                    "offset": self._offset,
                    "timeout": 25,
                    "allowed_updates": ["callback_query", "message"],
                }
                async with self.session.post(
                    self._api("getUpdates"),
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=35),
                ) as resp:
                    if resp.status != 200:
                        await asyncio.sleep(5)
                        continue
                    data = await resp.json()
                for upd in data.get("result", []):
                    self._offset = max(self._offset, int(upd.get("update_id", 0)) + 1)
                    cq = upd.get("callback_query")
                    if isinstance(cq, dict):
                        cid = (cq.get("message") or {}).get("chat", {}).get("id")
                        if cid is not None:
                            self._last_seen_chat_id = str(cid)
                        await self._handle_callback(cq)
                    msg = upd.get("message")
                    if isinstance(msg, dict):
                        cid = (msg.get("chat") or {}).get("id")
                        if cid is not None:
                            self._last_seen_chat_id = str(cid)
                        await self._handle_message(msg)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning("Telegram poll error: %s", exc)
                await asyncio.sleep(5)

    async def _handle_message(self, msg: dict[str, Any]) -> None:
        if not self.torrent_add_handler:
            return
        msg_chat = str((msg.get("chat") or {}).get("id", "")).strip()
        if not msg_chat or msg_chat != self.chat_id:
            return
        if (msg.get("from") or {}).get("is_bot"):
            return

        replies: list[str] = []
        text = str(msg.get("text") or msg.get("caption") or "")
        for magnet in extract_magnet_links(text):
            ok, detail = await self.torrent_add_handler(magnet=magnet)
            replies.append(f"{'✅' if ok else '⚠️'} {detail}")

        doc = msg.get("document")
        if isinstance(doc, dict):
            fname = str(doc.get("file_name") or "")
            file_id = str(doc.get("file_id") or "")
            if fname.lower().endswith(".torrent") and file_id:
                try:
                    async with self.session.post(
                        self._api("getFile"),
                        json={"file_id": file_id},
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as resp:
                        fdata = await resp.json()
                    fpath = str((fdata.get("result") or {}).get("file_path") or "")
                    if fpath:
                        dl_url = f"https://api.telegram.org/file/bot{self.cfg.telegram_bot_token}/{fpath}"
                        async with self.session.get(dl_url, timeout=aiohttp.ClientTimeout(total=30)) as fresp:
                            fresp.raise_for_status()
                            raw = await fresp.read()
                        ok, detail = await self.torrent_add_handler(torrent_bytes=raw, filename=fname)
                        replies.append(f"{'✅' if ok else '⚠️'} {detail}")
                except Exception as exc:
                    replies.append(f"⚠️ Failed to download `{fname}`: {exc}")

        if replies:
            reply_payload: dict[str, Any] = {"chat_id": self.chat_id, "text": "\n".join(replies)}
            if msg.get("message_id"):
                reply_payload["reply_to_message_id"] = msg["message_id"]
            try:
                await self.session.post(
                    self._api("sendMessage"),
                    json=reply_payload,
                    timeout=aiohttp.ClientTimeout(total=15),
                )
            except Exception as exc:
                log.warning("Telegram torrent reply failed: %s", exc)

    async def _handle_callback(self, cq: dict[str, Any], *, token_override: str = "") -> bool:
        cq_id = str(cq.get("id", ""))
        raw = str(cq.get("data", ""))
        if not raw.startswith("mv:"):
            return False
        api_token = token_override or self.cfg.telegram_bot_token
        api_base = f"https://api.telegram.org/bot{api_token}"
        if raw.startswith("mv:test:"):
            test_token = raw[len("mv:test:"):]
            ok, msg_text = (
                self._confirm_test_fn(test_token, edited=True)
                if self._confirm_test_fn
                else (True, t("bot_test_confirmed", self.settings.ui_language))
            )
            try:
                await self.session.post(
                    f"{api_base}/answerCallbackQuery",
                    json={"callback_query_id": cq_id, "text": msg_text[:180], "show_alert": not ok},
                    timeout=aiohttp.ClientTimeout(total=10),
                )
                msg = cq.get("message") or {}
                msg_chat = msg.get("chat", {}).get("id")
                msg_id = msg.get("message_id")
                if msg_chat and msg_id:
                    await self.session.post(
                        f"{api_base}/editMessageText",
                        json={"chat_id": msg_chat, "message_id": msg_id, "text": msg_text},
                        timeout=aiohttp.ClientTimeout(total=10),
                    )
            except Exception as exc:
                log.warning("Telegram test callback reply failed: %s", exc)
            return ok
        parts = raw.split(":", 3)
        if len(parts) != 4:
            return False
        _, action, cat_id, iid = parts

        ok, detail = await self.action_handler(iid, action, cat_id)
        try:
            await self.session.post(
                f"{api_base}/answerCallbackQuery",
                json={"callback_query_id": cq_id, "text": detail[:180], "show_alert": not ok},
                timeout=aiohttp.ClientTimeout(total=10),
            )
            msg = cq.get("message") or {}
            msg_chat = msg.get("chat", {}).get("id")
            msg_id = msg.get("message_id")
            if ok and msg_chat and msg_id:
                status_text = f"✅ {detail}" if action == "move" else f"🙈 {detail}"
                await self.session.post(
                    f"{api_base}/editMessageText",
                    json={"chat_id": msg_chat, "message_id": msg_id, "text": status_text},
                    timeout=aiohttp.ClientTimeout(total=10),
                )
        except Exception as exc:
            log.warning("Telegram callback reply failed: %s", exc)
        return ok

    async def send_prompt(self, item_id: str, name: str, result: Classification) -> None:
        if not self.enabled:
            return
        cats = self.settings.categories
        rows: list[list[dict[str, str]]] = []
        row: list[dict[str, str]] = []
        for cat in cats:
            prefix = "⭐ " if cat.id == result.category else ""
            row.append({
                "text": f"{prefix}{cat.emoji} {cat.name}",
                "callback_data": f"mv:move:{cat.id}:{item_id}",
            })
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([{"text": t("bot_ignore_button", self.settings.ui_language), "callback_data": f"mv:ignore::{item_id}"}])

        locale_note = f" ({result.locale})" if result.locale else ""
        text = t(
            "bot_prompt_telegram",
            self.settings.ui_language,
            name=name,
            case_label=result.case_label,
            locale_note=locale_note,
            reason=result.reason,
        )
        try:
            async with self.session.post(
                self._api("sendMessage"),
                json={"chat_id": self.chat_id, "text": text, "reply_markup": {"inline_keyboard": rows}},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    log.warning("Telegram send_prompt failed: HTTP %s", resp.status)
        except Exception as exc:
            log.warning("Telegram send_prompt error: %s", exc)

    async def send_text(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            await self.session.post(
                self._api("sendMessage"),
                json={"chat_id": self.chat_id, "text": text},
                timeout=aiohttp.ClientTimeout(total=15),
            )
        except Exception as exc:
            log.warning("Telegram send_text error: %s", exc)

    async def send_notification(
        self, title: str, body: str, *, discord_markdown: str | None = None
    ) -> None:
        await self.send_text(f"{title}\n{body}")

    async def detect_chat_id(self, bot_token_override: str = "") -> tuple[bool, str, str]:
        """Inspect recent Telegram updates to auto-detect the user's or group's Chat ID."""
        token = bot_token_override.strip() or self.cfg.telegram_bot_token
        if not token:
            return False, "", "Telegram Bot Token is not configured"
        lang = self.settings.ui_language
        # If the persistent loop is already polling this exact token, avoid a 409 getUpdates conflict
        if self._task and not self._task.done() and token == self.cfg.telegram_bot_token:
            cid = self._last_seen_chat_id or self.chat_id
            if cid:
                return True, cid, f"Detected Chat ID: {cid}"
            return False, "", t("bot_telegram_no_updates", lang)
        try:
            async with self.session.post(
                f"https://api.telegram.org/bot{token}/getUpdates",
                json={"limit": 20, "timeout": 0},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                data = await resp.json()
                if resp.status != 200 or not data.get("ok"):
                    return (
                        False,
                        "",
                        f"Telegram API error (HTTP {resp.status}): {data.get('description', 'unknown')}",
                    )
            updates = data.get("result") or []
            for upd in reversed(updates):
                if not isinstance(upd, dict):
                    continue
                chat = None
                for key in ("message", "edited_message", "channel_post", "my_chat_member"):
                    obj = upd.get(key)
                    if isinstance(obj, dict) and isinstance(obj.get("chat"), dict):
                        chat = obj["chat"]
                        break
                if chat is None:
                    cq = upd.get("callback_query")
                    if isinstance(cq, dict) and isinstance((cq.get("message") or {}).get("chat"), dict):
                        chat = cq["message"]["chat"]
                if chat and chat.get("id") is not None:
                    cid = str(chat["id"])
                    label = (
                        chat.get("title")
                        or chat.get("username")
                        or " ".join(p for p in (chat.get("first_name"), chat.get("last_name")) if p)
                    )
                    detail = f"Detected Chat ID: {cid} ({label})" if label else f"Detected Chat ID: {cid}"
                    return True, cid, detail
            return False, "", t("bot_telegram_no_updates", lang)
        except Exception as exc:
            return False, "", f"Telegram detect failed: {exc}"

    async def _temp_poll_test(self, token: str, test_token: str, expires_at: float) -> None:
        import time

        offset = 0
        # Flush old queued updates first so we only process clicks after sending the test
        try:
            async with self.session.post(
                f"https://api.telegram.org/bot{token}/getUpdates",
                json={"offset": -1, "timeout": 0, "allowed_updates": ["callback_query"]},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    for upd in data.get("result", []):
                        offset = max(offset, int(upd.get("update_id", 0)) + 1)
        except Exception:
            pass

        while time.time() < expires_at:
            remaining = max(1, min(10, int(expires_at - time.time())))
            try:
                async with self.session.post(
                    f"https://api.telegram.org/bot{token}/getUpdates",
                    json={"offset": offset, "timeout": remaining, "allowed_updates": ["callback_query"]},
                    timeout=aiohttp.ClientTimeout(total=remaining + 5),
                ) as resp:
                    if resp.status == 409:
                        # Persistent bot started polling on the same token; yield cleanly
                        return
                    if resp.status != 200:
                        await asyncio.sleep(2)
                        continue
                    data = await resp.json()
                for upd in data.get("result", []):
                    offset = max(offset, int(upd.get("update_id", 0)) + 1)
                    cq = upd.get("callback_query")
                    if isinstance(cq, dict) and str(cq.get("data", "")) == f"mv:test:{test_token}":
                        await self._handle_callback(cq, token_override=token)
                        return
            except asyncio.CancelledError:
                return
            except Exception as exc:
                log.debug("Telegram temp test poll error: %s", exc)
                await asyncio.sleep(2)

    async def send_test(
        self,
        overrides: dict[str, Any] | None = None,
        *,
        test_token: str = "",
        expires_at: float = 0.0,
    ) -> tuple[bool, str]:
        ov = overrides or {}
        token = str(ov.get("bot_token") or "").strip() or self.cfg.telegram_bot_token
        chat_id = str(ov.get("chat_id") or "").strip() or self.chat_id
        if not token:
            return False, "Telegram Bot Token is not configured"
        if not chat_id:
            return False, "Telegram Chat ID is not configured"
        lang = self.settings.ui_language
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": t("bot_test_message", lang, bot_name="Telegram"),
        }
        if test_token:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": t("bot_test_confirm_button", lang), "callback_data": f"mv:test:{test_token}"}]
                ]
            }
        try:
            async with self.session.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                data = await resp.json()
                if resp.status == 200 and data.get("ok"):
                    # Spawn 60s temporary listener only if the persistent loop isn't already polling this token
                    is_live = bool(self._task and not self._task.done() and token == self.cfg.telegram_bot_token)
                    if test_token and expires_at and not is_live and self._register_temp_task_fn:
                        task = asyncio.create_task(self._temp_poll_test(token, test_token, expires_at))
                        self._register_temp_task_fn(self.id, task)
                    return True, f"Sent test message to Telegram chat {chat_id}"
                return False, f"Telegram API error (HTTP {resp.status}): {data.get('description', 'unknown')}"
        except Exception as exc:
            return False, f"Telegram send failed: {exc}"
