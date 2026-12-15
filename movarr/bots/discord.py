"""Discord interactive bot (persistent classification buttons, channel notices, onboarding)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

import discord

from ..classifiers import Classification
from ..core.config import Config, SettingsStore
from ..core.i18n import t
from ..core.state import StateStore
from .base import BaseInteractiveBot, TorrentAddHandler, extract_magnet_links

log = logging.getLogger("movarr")
ActionHandler = Callable[[str, str, str], Awaitable[tuple[bool, str]]]


def build_choice_view(
    item_id: str, settings: SettingsStore, suggested: str | None
) -> discord.ui.View:
    """Build a persistent Discord button view dynamically from settings.categories."""
    view = discord.ui.View(timeout=None)
    cats = settings.categories
    per_row = 3 if len(cats) <= 5 else 4
    for idx, cat in enumerate(cats):
        row = min(4, idx // per_row)
        style = (
            discord.ButtonStyle.primary
            if cat.id == suggested
            else discord.ButtonStyle.secondary
        )
        view.add_item(
            discord.ui.Button(
                label=f"{cat.emoji} {cat.name}",
                style=style,
                custom_id=f"mv:move:{cat.id}:{item_id}",
                row=row,
            )
        )
    ignore_row = min(4, len(cats) // per_row)
    view.add_item(
        discord.ui.Button(
            label=t("bot_ignore_button", settings.ui_language),
            style=discord.ButtonStyle.danger,
            custom_id=f"mv:ignore::{item_id}",
            row=ignore_row,
        )
    )
    return view


class _DiscordClient(discord.Client):
    def __init__(self, owner: "DiscordInteractiveBot", *, message_content: bool = True) -> None:
        intents = discord.Intents.default()
        if message_content:
            intents.message_content = True
        super().__init__(intents=intents)
        self.owner = owner

    async def on_ready(self) -> None:
        log.info("Movarr Discord bot logged in as %s", self.user)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not self.owner.torrent_add_handler:
            return
        if message.channel.id != self.owner.active_channel_id():
            return

        replies: list[str] = []
        for magnet in extract_magnet_links(message.content or ""):
            ok, detail = await self.owner.torrent_add_handler(magnet=magnet)
            replies.append(f"{'✅' if ok else '⚠️'} {detail}")

        for att in message.attachments:
            if (att.filename or "").lower().endswith(".torrent"):
                try:
                    raw = await att.read()
                    ok, detail = await self.owner.torrent_add_handler(
                        torrent_bytes=raw, filename=att.filename
                    )
                    replies.append(f"{'✅' if ok else '⚠️'} {detail}")
                except Exception as exc:
                    replies.append(f"⚠️ Failed to download attachment `{att.filename}`: {exc}")

        if replies:
            try:
                await message.reply("\n".join(replies), mention_author=False)
            except Exception as exc:
                log.warning("Discord torrent reply failed: %s", exc)

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type != discord.InteractionType.component:
            return
        cid = (interaction.data or {}).get("custom_id", "")
        if not cid.startswith("mv:"):
            return
        if cid.startswith("mv:test:"):
            test_token = cid[len("mv:test:"):]
            ok, msg_text = (
                self.owner._confirm_test_fn(test_token, edited=True)
                if self.owner._confirm_test_fn
                else (True, t("bot_test_confirmed", self.owner.settings.ui_language))
            )
            try:
                await interaction.response.edit_message(content=msg_text, view=None)
            except Exception as exc:
                log.warning("Discord test button edit failed: %s", exc)
            return
        parts = cid.split(":", 3)
        if len(parts) != 4:
            return
        _, action, cat_id, iid = parts

        self.owner.settings.reload_if_changed()
        self.owner.state.reload_if_changed()
        rec = self.owner.state.get_by_id(iid)
        if not rec:
            await interaction.response.send_message(
                t("bot_item_not_found", self.owner.settings.ui_language), ephemeral=True
            )
            return

        name = rec["name"]
        if rec.get("status") in ("moved", "ignored"):
            await interaction.response.send_message(
                t("bot_item_already_processed", self.owner.settings.ui_language, status=rec["status"]), ephemeral=True
            )
            return

        if action == "ignore":
            ok, detail = await self.owner.action_handler(iid, "ignore", "")
            if ok:
                await interaction.response.edit_message(
                    content=t("bot_ignored", self.owner.settings.ui_language, name=name),
                    view=None,
                )
            else:
                await interaction.response.send_message(f"⚠️ {detail}", ephemeral=True)
            return

        if action == "move" and self.owner.settings.get_category(cat_id):
            await interaction.response.defer()
            ok, detail = await self.owner.action_handler(iid, "move", cat_id)
            if ok:
                new_content = t("bot_moved", self.owner.settings.ui_language, name=name, detail=detail)
                if interaction.message is not None:
                    await interaction.message.edit(content=new_content, view=None)
                else:
                    await interaction.edit_original_response(content=new_content, view=None)
            else:
                await interaction.followup.send(
                    t("bot_move_failed", self.owner.settings.ui_language, name=name, detail=detail), ephemeral=True
                )


class DiscordInteractiveBot(BaseInteractiveBot):
    """Discord interactive bot managed alongside Telegram, Slack, and ntfy in InteractiveBotHub."""

    id = "discord"
    name = "Discord"

    def __init__(
        self,
        cfg: Config,
        settings: SettingsStore,
        state: StateStore,
        action_handler: ActionHandler,
        torrent_add_handler: TorrentAddHandler | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.state = state
        self.action_handler = action_handler
        self.torrent_add_handler = torrent_add_handler
        self._client: _DiscordClient | None = None
        self._task: asyncio.Task[None] | None = None
        self._active_token: str = ""

    @property
    def _bot_cfg(self) -> dict[str, Any]:
        return self.settings.interactive_bots.get("discord", {})

    def active_channel_id(self) -> int:
        raw = str(self._bot_cfg.get("channel_id", "")).strip()
        if raw.isdigit():
            return int(raw)
        return self.cfg.discord_channel_id

    @property
    def enabled(self) -> bool:
        return bool(
            self._bot_cfg.get("enabled", True)
            and self.cfg.discord_bot_token
            and self.active_channel_id() > 0
        )

    async def start(self) -> None:
        if not self.enabled:
            return
        if self._task and not self._task.done():
            if self._active_token == self.cfg.discord_bot_token:
                return
            log.info("Discord bot token changed; reconnecting Discord client")
            await self.stop()
        self._active_token = self.cfg.discord_bot_token
        self._client = _DiscordClient(self)
        self._task = asyncio.create_task(self._run_client())

    async def _run_client(self) -> None:
        assert self._client is not None
        try:
            await self._client.start(self.cfg.discord_bot_token)
        except discord.PrivilegedIntentsRequired:
            log.warning(
                "Discord Message Content Intent is not enabled in Developer Portal; "
                "falling back to default intents (classification buttons still work, magnet text intake disabled)"
            )
            try:
                await self._client.close()
            except Exception:
                pass
            self._client = _DiscordClient(self, message_content=False)
            try:
                await self._client.start(self.cfg.discord_bot_token)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                log.error("Discord bot stopped with error: %s", exc)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log.error("Discord bot stopped with error: %s", exc)

    async def stop(self) -> None:
        if self._client and not self._client.is_closed():
            await self._client.close()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._client = None
        self._task = None
        self._active_token = ""

    async def _get_channel(self) -> discord.abc.Messageable | None:
        if not self._client or not self._client.is_ready():
            return None
        cid = self.active_channel_id()
        if cid <= 0:
            return None
        ch = self._client.get_channel(cid)
        if ch is None:
            ch = await self._client.fetch_channel(cid)
        return ch  # type: ignore[return-value]

    async def send_prompt(self, item_id: str, name: str, result: Classification) -> None:
        if not self.enabled:
            return
        try:
            ch = await self._get_channel()
            if ch is None:
                return
            view = build_choice_view(item_id, self.settings, result.category)
            locale_note = f" (`{result.locale}`)" if result.locale else ""
            msg = await ch.send(
                t(
                    "bot_classification_needed",
                    self.settings.ui_language,
                    name=name,
                    case_label=result.case_label,
                    locale_note=locale_note,
                    reason=result.reason,
                ),
                view=view,
            )
            self.state.set(name, status="pending", message_id=msg.id)
        except Exception as exc:
            log.warning("Discord send_prompt error: %s", exc)

    async def send_text(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            ch = await self._get_channel()
            if ch is not None:
                await ch.send(text)
        except Exception as exc:
            log.warning("Discord send_text error: %s", exc)

    async def send_notification(
        self, title: str, body: str, *, discord_markdown: str | None = None
    ) -> None:
        await self.send_text(discord_markdown or f"{title}\n{body}")

    async def send_test(
        self,
        overrides: dict[str, Any] | None = None,
        *,
        test_token: str = "",
        expires_at: float = 0.0,
    ) -> tuple[bool, str]:
        ov = overrides or {}
        draft_token = str(ov.get("bot_token") or "").strip()
        token = draft_token or self.cfg.discord_bot_token
        draft_ch_raw = str(ov.get("channel_id") or "").strip()
        ch_id = int(draft_ch_raw) if draft_ch_raw.isdigit() else self.active_channel_id()
        if not token:
            return False, "Discord Bot Token is not configured"
        if not ch_id:
            return False, "Discord Channel ID is not configured"
        lang = self.settings.ui_language
        test_text = t("bot_test_message_discord", lang)

        def _build_test_view() -> discord.ui.View | None:
            if not test_token:
                return None
            v = discord.ui.View(timeout=65)
            v.add_item(
                discord.ui.Button(
                    label=t("bot_test_confirm_button", lang),
                    style=discord.ButtonStyle.success,
                    custom_id=f"mv:test:{test_token}",
                )
            )
            return v

        # Use live gateway client when connected with the same token
        if not draft_token and self._client and self._client.is_ready():
            try:
                ch = self._client.get_channel(ch_id) or await self._client.fetch_channel(ch_id)
                if ch:
                    await ch.send(test_text, view=_build_test_view())
                    return True, f"Sent test message to Discord channel {ch_id}"
            except Exception as exc:
                return False, f"Discord send failed: {exc}"

        # Spawn a 60s one-shot discord.Client so unsaved draft tokens/channels can verify full button + message edit
        if test_token and expires_at and self._register_temp_task_fn:
            sent_future: asyncio.Future[tuple[bool, str]] = asyncio.get_running_loop().create_future()

            async def _run_temp_discord() -> None:
                import time

                owner = self
                done_event = asyncio.Event()

                class _TempDiscordClient(discord.Client):
                    async def on_ready(self) -> None:
                        try:
                            ch = self.get_channel(ch_id) or await self.fetch_channel(ch_id)
                            if not ch:
                                if not sent_future.done():
                                    sent_future.set_result((False, f"Discord channel {ch_id} not found"))
                                done_event.set()
                                return
                            await ch.send(test_text, view=_build_test_view())
                            if not sent_future.done():
                                sent_future.set_result((True, f"Sent test message to Discord channel {ch_id}"))
                        except Exception as exc:
                            if not sent_future.done():
                                sent_future.set_result((False, f"Discord send failed: {exc}"))
                            done_event.set()

                    async def on_interaction(self, interaction: discord.Interaction) -> None:
                        if interaction.type != discord.InteractionType.component:
                            return
                        cid = (interaction.data or {}).get("custom_id", "")
                        if cid == f"mv:test:{test_token}":
                            _, msg_text = (
                                owner._confirm_test_fn(test_token, edited=True)
                                if owner._confirm_test_fn
                                else (True, t("bot_test_confirmed", lang))
                            )
                            try:
                                await interaction.response.edit_message(content=msg_text, view=None)
                            except Exception as exc:
                                log.warning("Temp Discord test edit failed: %s", exc)
                            done_event.set()

                tmp = _TempDiscordClient(intents=discord.Intents.default())
                runner = asyncio.create_task(tmp.start(token))
                try:
                    wait_sec = max(1.0, expires_at - time.time())
                    done_task = asyncio.create_task(done_event.wait())
                    await asyncio.wait({runner, done_task}, timeout=wait_sec, return_when=asyncio.FIRST_COMPLETED)
                    if not done_task.done():
                        done_task.cancel()
                    if runner.done() and not sent_future.done():
                        exc = runner.exception()
                        sent_future.set_result((False, f"Discord login failed: {exc or 'closed'}"))
                except asyncio.CancelledError:
                    pass
                finally:
                    if not sent_future.done():
                        sent_future.set_result((False, "Discord test timed out"))
                    try:
                        await tmp.close()
                    except Exception:
                        pass
                    if not runner.done():
                        runner.cancel()

            task = asyncio.create_task(_run_temp_discord())
            self._register_temp_task_fn(self.id, task)
            try:
                return await asyncio.wait_for(sent_future, timeout=15.0)
            except asyncio.TimeoutError:
                task.cancel()
                return False, "Discord temporary test login timed out (check Bot Token)"

        # Fallback plain REST send if no test_token was provided
        try:
            import aiohttp

            async with aiohttp.ClientSession() as sess:
                async with sess.post(
                    f"https://discord.com/api/v10/channels/{ch_id}/messages",
                    headers={"Authorization": f"Bot {token}", "Content-Type": "application/json"},
                    json={"content": test_text},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status in (200, 201):
                        return True, f"Sent test message to Discord channel {ch_id}"
                    body = await resp.text()
                    return False, f"Discord API error (HTTP {resp.status}): {body[:160]}"
        except Exception as exc:
            return False, f"Discord send failed: {exc}"

    async def edit_prompt(self, message_id: int | None, content: str) -> None:
        if not message_id or not self.enabled:
            return
        try:
            ch = await self._get_channel()
            if ch is None:
                return
            msg = await ch.fetch_message(int(message_id))
            await msg.edit(content=content, view=None)
        except discord.NotFound:
            pass
        except Exception as exc:
            log.warning("Failed to update Discord prompt (msg=%s): %s", message_id, exc)
