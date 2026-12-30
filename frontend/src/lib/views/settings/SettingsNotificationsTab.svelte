<script lang="ts">
  import { onMount } from 'svelte';
  import PasswordInput from '../../components/PasswordInput.svelte';
  import SearchableSelect from '../../components/SearchableSelect.svelte';
  import SecretField from '../../components/SecretField.svelte';
  import StatusBadge from '../../components/StatusBadge.svelte';
  import { localizeApiMessage } from '../../apiMessage';
  import * as m from '../../../paraglide/messages';
  import {
    NOTIF_SCHEMAS,
    type NotificationProvider,
    type SecretSummary,
    type SelectOption,
    type SettingsData,
  } from '../../types';

  interface Props {
    settings: SettingsData;
    secretDrafts: Record<string, string>;
    secrets: SecretSummary[];
    services: Record<string, boolean>;
    isFromEnv: (fieldKey: string, currentValue: string | undefined) => boolean;
    setDraft: (key: string, val: string) => void;
    hasSecretConfigured: (key: string) => boolean;
    ontoast: (msg: string) => void;
  }

  let {
    settings = $bindable(),
    secretDrafts,
    secrets,
    services,
    isFromEnv,
    setDraft,
    hasSecretConfigured,
    ontoast,
  }: Props = $props();

  const notifTypeOptions: SelectOption[] = Object.entries(NOTIF_SCHEMAS).map(([value, s]) => ({
    value,
    label: s.label,
  }));

  const SLACK_APP_MANIFEST = `{
  "display_information": {
    "name": "Movarr",
    "description": "Interactive media classification and torrent intake bot for Movarr.",
    "long_description": "Movarr automatically classifies Movies, TV Shows, and Anime from your download inbox and routes them to Plex, Radarr, and Sonarr. Use this bot to approve ambiguous titles with interactive buttons and send magnet links or .torrent files directly from Slack."
  },
  "features": {
    "bot_user": {
      "display_name": "Movarr",
      "always_online": false
    }
  },
  "oauth_config": {
    "scopes": {
      "bot": [
        "chat:write",
        "channels:history",
        "files:read"
      ]
    },
    "pkce_enabled": false
  },
  "settings": {
    "event_subscriptions": {
      "bot_events": [
        "message.channels"
      ]
    },
    "interactivity": {
      "is_enabled": true
    },
    "org_deploy_enabled": false,
    "socket_mode_enabled": true,
    "is_mcp_enabled": false,
    "token_rotation_enabled": false,
    "app_level_token_rotation_enabled": false
  }
}`;

  let newNotifType = $state('');
  let testingNotifIdx = $state<number | null>(null);
  let testingBotId = $state<string | null>(null);
  let detectingTelegramChatId = $state(false);
  let slackManifestCopied = $state(false);
  let discordAppId = $state('');
  let discordInviteCopied = $state(false);

  const discordInviteUrl = $derived.by(() => {
    const id = discordAppId.trim();
    return `https://discord.com/oauth2/authorize?client_id=${id || '<APPLICATION_ID>'}&permissions=68608&scope=bot`;
  });

  const discordInviteValid = $derived(/^\d{15,22}$/.test(discordAppId.trim()));

  type BotTestState = {
    token: string;
    expiresAt: number;
    status: 'waiting' | 'confirmed' | 'expired';
    remainingSec: number;
    edited: boolean;
  };
  const BOT_TESTS_STORAGE_KEY = 'movarr_bot_tests';
  let botTestStates = $state<Record<string, BotTestState>>({});

  function saveBotTestStates(states: Record<string, BotTestState>) {
    try {
      const active: Record<string, { token: string; expiresAt: number }> = {};
      const nowSec = Date.now() / 1000;
      for (const [bid, st] of Object.entries(states)) {
        if (st.status === 'waiting' && st.expiresAt > nowSec) {
          active[bid] = { token: st.token, expiresAt: st.expiresAt };
        }
      }
      if (Object.keys(active).length > 0) {
        sessionStorage.setItem(BOT_TESTS_STORAGE_KEY, JSON.stringify(active));
      } else {
        sessionStorage.removeItem(BOT_TESTS_STORAGE_KEY);
      }
    } catch {
      // Ignore storage errors
    }
  }

  onMount(() => {
    // Restore any active 60s bot test countdown across page refreshes
    try {
      const raw = sessionStorage.getItem(BOT_TESTS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Record<string, { token: string; expiresAt: number }>;
        const nowSec = Date.now() / 1000;
        const restored: Record<string, BotTestState> = {};
        for (const [bid, rec] of Object.entries(parsed)) {
          if (rec?.token && rec.expiresAt > nowSec) {
            restored[bid] = {
              token: rec.token,
              expiresAt: rec.expiresAt,
              status: 'waiting',
              remainingSec: Math.max(0, Math.ceil(rec.expiresAt - nowSec)),
              edited: false,
            };
          }
        }
        if (Object.keys(restored).length > 0) {
          botTestStates = { ...botTestStates, ...restored };
        } else {
          sessionStorage.removeItem(BOT_TESTS_STORAGE_KEY);
        }
      }
    } catch {
      // Ignore storage errors
    }

    let tick = 0;
    const timer = window.setInterval(() => {
      tick += 1;
      const nowSec = Date.now() / 1000;
      const entries = Object.entries(botTestStates);
      if (entries.length === 0) return;
      let changed = false;
      const next: Record<string, BotTestState> = { ...botTestStates };
      for (const [bid, st] of entries) {
        if (st.status !== 'waiting') continue;
        const rem = Math.max(0, Math.ceil(st.expiresAt - nowSec));
        if (rem !== st.remainingSec) {
          next[bid] = { ...st, remainingSec: rem };
          changed = true;
        }
        if (rem <= 0) {
          next[bid] = { ...st, remainingSec: 0, status: 'expired' };
          changed = true;
          continue;
        }
        if (tick % 2 === 0) {
          void (async () => {
            try {
              const r = await fetch(
                `/api/bots/${encodeURIComponent(bid)}/test-status?token=${encodeURIComponent(st.token)}`
              );
              if (!r.ok) return;
              const d = await r.json();
              const cur = botTestStates[bid];
              if (!cur || cur.token !== st.token) return;
              if (d.status === 'confirmed') {
                botTestStates = {
                  ...botTestStates,
                  [bid]: { ...cur, status: 'confirmed', remainingSec: 0, edited: Boolean(d.edited) },
                };
                saveBotTestStates(botTestStates);
              } else if (d.status === 'expired' || d.status === 'unknown') {
                botTestStates = {
                  ...botTestStates,
                  [bid]: { ...cur, status: 'expired', remainingSec: 0 },
                };
                saveBotTestStates(botTestStates);
              }
            } catch {
              // Ignore transient poll errors
            }
          })();
        }
      }
      if (changed) {
        botTestStates = next;
        saveBotTestStates(next);
      }
    }, 1000);

    return () => {
      window.clearInterval(timer);
    };
  });

  function generateNtfyTopic(): string {
    const bytes = new Uint8Array(8);
    crypto.getRandomValues(bytes);
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    return `movarr-${hex}`;
  }

  async function detectTelegramChatId() {
    detectingTelegramChatId = true;
    try {
      const payload: Record<string, string> = {};
      if (secretDrafts['telegram_bot_token']) {
        payload.bot_token = secretDrafts['telegram_bot_token'];
      }
      const res = await fetch('/api/bots/telegram/detect-chat-id', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.ok && data.chat_id) {
        settings.interactive_bots.telegram.chat_id = String(data.chat_id);
        ontoast(m.toast_telegram_chat_detected({ id: String(data.chat_id) }));
      } else {
        ontoast(m.toast_detect_failed({ detail: String(data.detail || res.status) }));
      }
    } catch (err) {
      ontoast(m.toast_detect_error({ error: String(err) }));
    } finally {
      detectingTelegramChatId = false;
    }
  }

  async function copyDiscordInviteUrl() {
    try {
      await navigator.clipboard.writeText(discordInviteUrl);
      discordInviteCopied = true;
      window.setTimeout(() => { discordInviteCopied = false; }, 2000);
    } catch {
      ontoast(m.toast_copy_failed());
    }
  }

  async function copySlackManifest() {
    try {
      await navigator.clipboard.writeText(SLACK_APP_MANIFEST);
      slackManifestCopied = true;
      window.setTimeout(() => { slackManifestCopied = false; }, 2000);
    } catch {
      ontoast(m.toast_copy_failed());
    }
  }

  function canTestBot(botId: 'discord' | 'telegram' | 'slack' | 'ntfy'): boolean {
    if (botId === 'discord') {
      return (
        settings.interactive_bots.discord.enabled &&
        hasSecretConfigured('discord_bot_token') &&
        settings.interactive_bots.discord.channel_id.trim().length > 0
      );
    }
    if (botId === 'telegram') {
      return (
        settings.interactive_bots.telegram.enabled &&
        hasSecretConfigured('telegram_bot_token') &&
        settings.interactive_bots.telegram.chat_id.trim().length > 0
      );
    }
    if (botId === 'slack') {
      return (
        settings.interactive_bots.slack.enabled &&
        hasSecretConfigured('slack_bot_token') &&
        settings.interactive_bots.slack.channel_id.trim().length > 0
      );
    }
    return (
      settings.interactive_bots.ntfy.enabled &&
      settings.interactive_bots.ntfy.server_url.trim().length > 0 &&
      settings.interactive_bots.ntfy.topic.trim().length > 0
    );
  }

  async function testInteractiveBot(botId: string) {
    testingBotId = botId;
    try {
      const payload: Record<string, string> = {};
      const bots = settings.interactive_bots;
      if (botId === 'discord') {
        if (secretDrafts['discord_bot_token']) payload.bot_token = secretDrafts['discord_bot_token'];
        if (bots?.discord?.channel_id) payload.channel_id = String(bots.discord.channel_id);
      } else if (botId === 'telegram') {
        if (secretDrafts['telegram_bot_token']) payload.bot_token = secretDrafts['telegram_bot_token'];
        if (bots?.telegram?.chat_id) payload.chat_id = String(bots.telegram.chat_id);
      } else if (botId === 'slack') {
        if (secretDrafts['slack_app_token']) payload.app_token = secretDrafts['slack_app_token'];
        if (secretDrafts['slack_bot_token']) payload.bot_token = secretDrafts['slack_bot_token'];
        if (bots?.slack?.channel_id) payload.channel_id = String(bots.slack.channel_id);
      } else if (botId === 'ntfy') {
        if (secretDrafts['ntfy_bot_token']) payload.token = secretDrafts['ntfy_bot_token'];
        if (bots?.ntfy?.server_url) payload.server_url = String(bots.ntfy.server_url);
        if (bots?.ntfy?.topic) payload.topic = String(bots.ntfy.topic);
      }
      const res = await fetch(`/api/bots/${encodeURIComponent(botId)}/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        ontoast(m.toast_test_sent());
        if (data.test_token && data.expires_at) {
          const nowSec = Date.now() / 1000;
          const nextState: Record<string, BotTestState> = {
            ...botTestStates,
            [botId]: {
              token: String(data.test_token),
              expiresAt: Number(data.expires_at),
              status: 'waiting',
              remainingSec: Math.max(1, Math.ceil(Number(data.expires_at) - nowSec)),
              edited: false,
            },
          };
          botTestStates = nextState;
          saveBotTestStates(nextState);
        }
      } else {
        ontoast(m.toast_test_failed({ detail: localizeApiMessage(data, String(res.status)) }));
      }
    } catch (err) {
      ontoast(m.toast_test_error({ error: String(err) }));
    } finally {
      testingBotId = null;
    }
  }

  function addNotification() {
    if (!newNotifType) return;
    const schema = NOTIF_SCHEMAS[newNotifType] ?? NOTIF_SCHEMAS.bark;
    settings.notifications.providers = [
      ...settings.notifications.providers,
      {
        id: '',
        type: newNotifType,
        name: schema.label,
        enabled: true,
        notify_on_auto_move: true,
        notify_on_pending: true,
        notify_on_error: true,
        config: { ...schema.defaults },
      },
    ];
    newNotifType = '';
  }

  function removeNotification(idx: number) {
    settings.notifications.providers = settings.notifications.providers.filter((_, i) => i !== idx);
  }

  function canTestNotification(prov: NotificationProvider): boolean {
    if (!prov.enabled) return false;
    const req: Record<string, string[]> = {
      bark: ['server_url', 'device_key'],
      discord_webhook: ['webhook_url'],
      telegram: ['bot_token', 'chat_id'],
      ntfy: ['server_url', 'topic'],
      gotify: ['server_url', 'app_token'],
      pushover: ['user_key', 'app_token'],
      slack: ['webhook_url'],
    };
    const keys = req[prov.type] ?? [];
    return keys.every((k) => String(prov.config[k] ?? '').trim().length > 0);
  }

  async function testNotification(idx: number) {
    const provider = settings.notifications.providers[idx];
    if (!provider) return;
    testingNotifIdx = idx;
    try {
      const res = await fetch('/api/notifications/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        ontoast(m.toast_test_sent());
      } else {
        ontoast(m.toast_test_failed({ detail: String(data.detail || data.error || res.status) }));
      }
    } catch (err) {
      ontoast(m.toast_test_error({ error: String(err) }));
    } finally {
      testingNotifIdx = null;
    }
  }
</script>

<div class="space-y-4">
  <!-- 1. Discord Interactive Bot -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.bot_discord_title()}</h2>
      {#if 'Discord' in services}
        <StatusBadge connected={Boolean(services['Discord'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.bot_discord_desc()}
    </p>
    <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
      <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
        {m.bot_discord_setup_title()}
      </summary>
      <div class="mt-2.5 space-y-2.5">
        <div>
          <a
            href="https://discord.com/developers/applications"
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex items-center gap-1 font-semibold text-accent underline underline-offset-2 hover:opacity-80"
          >
            Discord Developer Portal ↗
          </a>
        </div>
        <p class="whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_discord_setup_steps()}</p>
        <div class="flex flex-col gap-1 border-t border-line-subtle pt-2.5">
          <span class="text-[11px] font-medium text-ink-secondary">{m.bot_discord_app_id_label()}</span>
          <input
            type="text"
            bind:value={discordAppId}
            placeholder={m.bot_discord_app_id_placeholder()}
            class="field-input font-mono text-xs"
          />
        </div>
        <div class="overflow-x-auto rounded-md border border-line-subtle bg-surface px-2.5 py-2 font-mono text-[11px] text-ink break-all">
          {discordInviteUrl}
        </div>
        <div class="flex flex-wrap items-center justify-end gap-2">
          <button
            type="button"
            onclick={copyDiscordInviteUrl}
            class="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-semibold text-ink hover:bg-surface-hover-strong"
          >
            {discordInviteCopied ? m.bot_slack_manifest_copied() : m.bot_discord_invite_copy()}
          </button>
          {#if discordInviteValid}
            <a
              href={discordInviteUrl}
              target="_blank"
              rel="noopener noreferrer"
              class="rounded-md bg-accent px-2.5 py-1 text-[11px] font-semibold text-white hover:opacity-90"
            >
              {m.bot_discord_invite_open()}
            </a>
          {/if}
        </div>
      </div>
    </details>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.interactive_bots.discord.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.bot_discord_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.bot_discord_enable_desc()}</span>
        </div>
      </div>

      {#if settings.interactive_bots.discord.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <SecretField
            secretKey="discord_bot_token"
            label={m.bot_discord_token_label()}
            description={m.bot_discord_token_desc()}
            {secrets}
            draftValue={secretDrafts['discord_bot_token']}
            oninput={(v) => setDraft('discord_bot_token', v)}
          />
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.bot_discord_channel_id()}</span>
              {#if isFromEnv('interactive_bots.discord.channel_id', settings.interactive_bots.discord.channel_id)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <span class="text-[11px] text-ink-muted">{m.bot_discord_channel_hint()}</span>
            <input
              type="text"
              bind:value={settings.interactive_bots.discord.channel_id}
              placeholder="e.g. 123456789012345678"
              class="field-input"
            />
          </div>
          <div>
            <button
              type="button"
              disabled={testingBotId === 'discord' || !canTestBot('discord')}
              onclick={() => testInteractiveBot('discord')}
              class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
            >
              {testingBotId === 'discord' ? m.btn_sending() : m.btn_send_test()}
            </button>
            {#if botTestStates['discord']}
              {@const st = botTestStates['discord']}
              <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                {:else}⏱️ {m.bot_test_expired_ui()}{/if}
              </span>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- 2. Telegram Interactive Bot -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.bot_telegram_title()}</h2>
      {#if 'Telegram' in services}
        <StatusBadge connected={Boolean(services['Telegram'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.bot_telegram_desc()}
    </p>
    <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
      <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
        {m.bot_telegram_setup_title()}
      </summary>
      <p class="mt-2 whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_telegram_setup_steps()}</p>
    </details>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.interactive_bots.telegram.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.bot_telegram_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.bot_telegram_enable_desc()}</span>
        </div>
      </div>

      {#if settings.interactive_bots.telegram.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <SecretField
            secretKey="telegram_bot_token"
            label={m.bot_telegram_token_label()}
            description={m.bot_telegram_token_desc()}
            {secrets}
            draftValue={secretDrafts['telegram_bot_token']}
            oninput={(v) => setDraft('telegram_bot_token', v)}
          />
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.bot_telegram_chat_id()}</span>
            <div class="flex items-center gap-2">
              <input
                type="text"
                bind:value={settings.interactive_bots.telegram.chat_id}
                placeholder="e.g. 123456789 or -1001234567890"
                class="field-input flex-1"
              />
              <button
                type="button"
                disabled={detectingTelegramChatId || !hasSecretConfigured('telegram_bot_token')}
                onclick={detectTelegramChatId}
                class="h-[34px] shrink-0 rounded-lg border border-line bg-surface-muted px-3 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
              >
                {detectingTelegramChatId ? m.bot_telegram_detecting() : m.bot_telegram_detect_chat_id()}
              </button>
            </div>
            <span class="text-[11px] text-ink-muted">{m.bot_telegram_chat_id_hint()}</span>
          </div>
          <div>
            <button
              type="button"
              disabled={testingBotId === 'telegram' || !canTestBot('telegram')}
              onclick={() => testInteractiveBot('telegram')}
              class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
            >
              {testingBotId === 'telegram' ? m.btn_sending() : m.btn_send_test()}
            </button>
            {#if botTestStates['telegram']}
              {@const st = botTestStates['telegram']}
              <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                {:else}⏱️ {m.bot_test_expired_ui()}{/if}
              </span>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- 3. Slack Interactive Bot -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.bot_slack_title()}</h2>
      {#if 'Slack' in services}
        <StatusBadge connected={Boolean(services['Slack'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.bot_slack_desc()}
    </p>
    <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
      <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
        {m.bot_slack_setup_title()}
      </summary>
      <div class="mt-2.5 space-y-2.5">
        <div>
          <a
            href="https://api.slack.com/apps"
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex items-center gap-1 font-semibold text-accent underline underline-offset-2 hover:opacity-80"
          >
            api.slack.com/apps ↗
          </a>
        </div>
        <p class="whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_slack_setup_steps()}</p>
        <div class="flex justify-end border-t border-line-subtle pt-2">
          <button
            type="button"
            onclick={copySlackManifest}
            class="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-semibold text-ink hover:bg-surface-hover-strong"
          >
            {slackManifestCopied ? m.bot_slack_manifest_copied() : m.bot_slack_manifest_copy()}
          </button>
        </div>
        <pre class="overflow-x-auto rounded-md border border-line-subtle bg-surface p-2.5 font-mono text-[11px] leading-relaxed text-ink">{SLACK_APP_MANIFEST}</pre>
      </div>
    </details>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.interactive_bots.slack.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.bot_slack_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.bot_slack_enable_desc()}</span>
        </div>
      </div>

      {#if settings.interactive_bots.slack.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <SecretField
            secretKey="slack_app_token"
            label={m.bot_slack_app_token_label()}
            description={m.bot_slack_app_token_desc()}
            {secrets}
            draftValue={secretDrafts['slack_app_token']}
            oninput={(v) => setDraft('slack_app_token', v)}
          />
          <SecretField
            secretKey="slack_bot_token"
            label={m.bot_slack_bot_token_label()}
            description={m.bot_slack_bot_token_desc()}
            {secrets}
            draftValue={secretDrafts['slack_bot_token']}
            oninput={(v) => setDraft('slack_bot_token', v)}
          />
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.bot_slack_channel_id()}</span>
            <input
              type="text"
              bind:value={settings.interactive_bots.slack.channel_id}
              placeholder="e.g. C0123456789"
              class="field-input"
            />
          </div>
          <div>
            <button
              type="button"
              disabled={testingBotId === 'slack' || !canTestBot('slack')}
              onclick={() => testInteractiveBot('slack')}
              class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
            >
              {testingBotId === 'slack' ? m.btn_sending() : m.btn_send_test()}
            </button>
            {#if botTestStates['slack']}
              {@const st = botTestStates['slack']}
              <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                {:else}⏱️ {m.bot_test_expired_ui()}{/if}
              </span>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- 4. ntfy Interactive Bot -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.bot_ntfy_title()}</h2>
      {#if 'ntfy' in services}
        <StatusBadge connected={Boolean(services['ntfy'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.bot_ntfy_desc()}
    </p>
    <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
      <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
        {m.bot_ntfy_setup_title()}
      </summary>
      <p class="mt-2 whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_ntfy_setup_steps()}</p>
    </details>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.interactive_bots.ntfy.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.bot_ntfy_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.bot_ntfy_enable_desc()}</span>
        </div>
      </div>

      {#if settings.interactive_bots.ntfy.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.bot_ntfy_url()}</span>
            <input
              type="text"
              bind:value={settings.interactive_bots.ntfy.server_url}
              placeholder="e.g. https://ntfy.sh"
              class="field-input"
            />
          </div>
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.bot_ntfy_topic()}</span>
            <div class="flex items-center gap-2">
              <input
                type="text"
                bind:value={settings.interactive_bots.ntfy.topic}
                placeholder="my-movarr-topic"
                class="field-input flex-1 font-mono text-xs"
              />
              <button
                type="button"
                onclick={() => { settings.interactive_bots.ntfy.topic = generateNtfyTopic(); }}
                class="h-[34px] shrink-0 rounded-lg border border-line bg-surface-muted px-3 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
              >
                {m.bot_ntfy_generate_topic()}
              </button>
            </div>
          </div>
          <SecretField
            secretKey="ntfy_bot_token"
            label={m.bot_ntfy_token_label()}
            description={m.bot_ntfy_token_desc()}
            {secrets}
            draftValue={secretDrafts['ntfy_bot_token']}
            oninput={(v) => setDraft('ntfy_bot_token', v)}
          />
          <div>
            <button
              type="button"
              disabled={testingBotId === 'ntfy' || !canTestBot('ntfy')}
              onclick={() => testInteractiveBot('ntfy')}
              class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
            >
              {testingBotId === 'ntfy' ? m.btn_sending() : m.btn_send_test()}
            </button>
            {#if botTestStates['ntfy']}
              {@const st = botTestStates['ntfy']}
              <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                {:else}⏱️ {m.bot_test_expired_ui()}{/if}
              </span>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- Bespoke One-Way Notification Channels -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="mb-4 space-y-3">
      <div>
        <div class="flex flex-wrap items-center gap-2.5">
          <h2 class="text-base font-semibold text-accent">{m.notif_oneway_title()}</h2>
          {#if 'Notifications' in services}
            <StatusBadge connected={Boolean(services['Notifications'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
          {/if}
        </div>
        <p class="mt-0.5 text-xs text-ink-muted">
          {m.notif_oneway_subtitle()}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div class="w-44">
          <SearchableSelect
            options={notifTypeOptions}
            bind:value={newNotifType}
            placeholder={m.notif_channels_placeholder()}
            searchable={false}
          />
        </div>
        <button
          type="button"
          disabled={!newNotifType}
          onclick={addNotification}
          class="h-[38px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-40"
        >
          {m.btn_plus_add()}
        </button>
      </div>
    </div>

    {#if settings.notifications.providers.length === 0}
      <div class="max-w-xl rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-6 text-center text-xs text-ink-muted">
        {m.notif_empty()}
      </div>
    {:else}
      <div class="space-y-4">
        {#each settings.notifications.providers as prov, idx (prov.id || `np-${idx}`)}
          {@const schema = NOTIF_SCHEMAS[prov.type] ?? NOTIF_SCHEMAS.bark}
          <div class="max-w-xl rounded-xl border border-line-subtle bg-surface-subtle p-4">
            <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2.5">
                <span class="rounded-full bg-accent-soft px-2.5 py-0.5 text-xs font-semibold text-accent">
                  {schema.label}
                </span>
                <strong class="text-sm text-ink">{prov.name || schema.label}</strong>
                <div class="flex items-center gap-1.5 text-xs text-ink-secondary">
                  <input type="checkbox" bind:checked={prov.enabled} class="cursor-pointer accent-accent" />
                  <span>{m.label_enabled()}</span>
                </div>
              </div>
              <div class="flex items-center gap-2">
                <button
                  type="button"
                  onclick={() => removeNotification(idx)}
                  class="h-[34px] rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                >
                  {m.btn_remove()}
                </button>
              </div>
            </div>

            <div class="space-y-3.5">
              <div class="flex flex-col gap-1 text-xs text-ink-muted">
                <span>{m.notif_channel_name()}</span>
                <input type="text" bind:value={prov.name} class="field-input" />
              </div>

              {#each schema.fields as f (f.key)}
                <div class="flex flex-col gap-1 text-xs text-ink-muted">
                  <span>{f.label}</span>
                  {#if f.secret}
                    <PasswordInput
                      value={String(prov.config[f.key] ?? '')}
                      placeholder={f.placeholder}
                      oninput={(v) => { prov.config[f.key] = v; }}
                    />
                  {:else if f.type === 'number'}
                    <input
                      type="number"
                      value={Number(prov.config[f.key] ?? 5)}
                      placeholder={f.placeholder}
                      onchange={(e) => { prov.config[f.key] = parseInt(e.currentTarget.value, 10) || 0; }}
                      class="field-input"
                    />
                  {:else}
                    <input
                      type="text"
                      value={String(prov.config[f.key] ?? '')}
                      placeholder={f.placeholder}
                      oninput={(e) => { prov.config[f.key] = e.currentTarget.value; }}
                      class="field-input"
                    />
                  {/if}
                </div>
              {/each}

              <div class="space-y-2.5 border-t border-line-subtle pt-3">
                <div class="flex items-start gap-2.5">
                  <input type="checkbox" bind:checked={prov.notify_on_auto_move} class="mt-0.5 cursor-pointer accent-accent" />
                  <div>
                    <span class="block text-xs font-semibold text-ink">{m.notif_on_auto_move()}</span>
                    <span class="block text-xs text-ink-muted">{m.notif_on_auto_move_desc()}</span>
                  </div>
                </div>
                <div class="flex items-start gap-2.5">
                  <input type="checkbox" bind:checked={prov.notify_on_pending} class="mt-0.5 cursor-pointer accent-accent" />
                  <div>
                    <span class="block text-xs font-semibold text-ink">{m.notif_on_pending()}</span>
                    <span class="block text-xs text-ink-muted">{m.notif_on_pending_desc()}</span>
                  </div>
                </div>
                <div class="flex items-start gap-2.5">
                  <input type="checkbox" bind:checked={prov.notify_on_error} class="mt-0.5 cursor-pointer accent-accent" />
                  <div>
                    <span class="block text-xs font-semibold text-ink">{m.notif_on_error()}</span>
                    <span class="block text-xs text-ink-muted">{m.notif_on_error_desc()}</span>
                  </div>
                </div>
              </div>

              <div>
                <button
                  type="button"
                  disabled={testingNotifIdx === idx || !canTestNotification(prov)}
                  onclick={() => testNotification(idx)}
                  class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {testingNotifIdx === idx ? m.btn_sending() : m.btn_send_test()}
                </button>
              </div>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</div>
