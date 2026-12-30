<script lang="ts">
  import { onMount } from 'svelte';
  import Button from '../../components/Button.svelte';
  import MultiSelect from '../../components/MultiSelect.svelte';
  import SearchableSelect from '../../components/SearchableSelect.svelte';
  import SecretField from '../../components/SecretField.svelte';
  import StatusBadge from '../../components/StatusBadge.svelte';
  import { localizeApiMessage } from '../../apiMessage';
  import * as m from '../../../paraglide/messages';
  import type {
    PlexLibraryInfo,
    SecretSummary,
    SelectOption,
    SettingsData,
  } from '../../types';

  interface Props {
    settings: SettingsData;
    secretDrafts: Record<string, string>;
    secrets: SecretSummary[];
    services: Record<string, boolean>;
    countryCodeOptions: SelectOption[];
    isFromEnv: (fieldKey: string, currentValue: string | undefined) => boolean;
    setDraft: (key: string, val: string) => void;
    ontoast: (msg: string) => void;
  }

  let {
    settings = $bindable(),
    secretDrafts,
    secrets,
    services,
    countryCodeOptions,
    isFromEnv,
    setDraft,
    ontoast,
  }: Props = $props();

  type IntegrationServiceId = 'plex' | 'radarr' | 'sonarr' | 'transmission' | 'qbittorrent';

  const primaryDownloaderOptions: SelectOption[] = [
    { value: 'transmission', label: 'Transmission' },
    { value: 'qbittorrent', label: 'qBittorrent' },
  ];

  let plexLibraries = $state<PlexLibraryInfo[]>([]);
  let testingService = $state<Record<string, boolean>>({});
  let testServiceResult = $state<Record<string, { ok: boolean; text: string }>>({});
  let plexAuthWaiting = $state(false);
  let plexAuthUrl = $state('');
  let plexAuthPollTimer: number | null = null;
  let prevPlexConnected = $state(false);

  function hasPathTokens(folder: string | undefined): boolean {
    const s = folder ?? '';
    return s.includes('{') && s.includes('}');
  }

  const categorySelectOptions = $derived<SelectOption[]>(
    settings.categories.map((c) => ({ value: c.id, label: c.name }))
  );

  const tokenCategorySelectOptions = $derived<SelectOption[]>(
    settings.categories
      .filter((c) => hasPathTokens(c.folder))
      .map((c) => ({ value: c.id, label: `${c.name} (${c.folder})` }))
  );

  const plexTvLibraryOptions = $derived<SelectOption[]>(
    plexLibraries
      .filter((lib) => lib.type === 'show')
      .map((lib) => ({ value: lib.key, label: `${lib.title} (#${lib.key})` }))
  );

  async function fetchPlexLibraries() {
    try {
      const res = await fetch('/api/plex/libraries');
      if (res.ok) {
        const data = await res.json();
        plexLibraries = Array.isArray(data.libraries) ? data.libraries : [];
      }
    } catch {
      // ignore
    }
  }

  $effect(() => {
    const connected = Boolean(services['Plex']);
    if (connected && !prevPlexConnected && settings.integrations.plex.enabled) {
      void fetchPlexLibraries();
    }
    prevPlexConnected = connected;
  });

  onMount(() => {
    if (settings.integrations.plex.enabled && plexLibraries.length === 0) {
      void fetchPlexLibraries();
    }
    return () => {
      stopPlexAuthPolling();
    };
  });

  function addPlexTvMapping() {
    const mappings = settings.integrations.plex.tv_sync_mappings ?? [];
    settings.integrations.plex.tv_sync_mappings = [
      ...mappings,
      {
        category_id: '',
        section_key: '',
        section_title: '',
      },
    ];
  }

  function removePlexTvMapping(idx: number) {
    settings.integrations.plex.tv_sync_mappings = (settings.integrations.plex.tv_sync_mappings ?? []).filter(
      (_, i) => i !== idx
    );
  }

  function addArrRule(serviceKey: 'radarr' | 'sonarr') {
    const existing = settings.integrations[serviceKey].rules ?? [];
    settings.integrations[serviceKey].rules = [
      ...existing,
      { category_id: '', countries: [] },
    ];
  }

  function removeArrRule(serviceKey: 'radarr' | 'sonarr', idx: number) {
    settings.integrations[serviceKey].rules = (settings.integrations[serviceKey].rules ?? []).filter(
      (_, i) => i !== idx
    );
  }

  function stopPlexAuthPolling() {
    if (plexAuthPollTimer !== null) {
      window.clearInterval(plexAuthPollTimer);
      plexAuthPollTimer = null;
    }
    plexAuthWaiting = false;
  }

  async function startPlexSignIn() {
    stopPlexAuthPolling();
    plexAuthWaiting = true;
    plexAuthUrl = '';
    const popup = window.open('about:blank', '_blank');
    try {
      const res = await fetch('/api/integrations/plex/pin', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        if (popup && !popup.closed) popup.close();
        plexAuthWaiting = false;
        ontoast(m.toast_plex_signin_failed({ detail: String(data.detail || res.status) }));
        return;
      }
      plexAuthUrl = String(data.auth_url);
      if (popup && !popup.closed) {
        popup.location.href = plexAuthUrl;
      } else {
        window.open(plexAuthUrl, '_blank', 'noopener');
      }
      const pinId = data.pin_id;
      const code = String(data.code);
      const clientId = String(data.client_id);
      const deadline = Date.now() + 120_000;
      plexAuthPollTimer = window.setInterval(() => {
        if (Date.now() > deadline) {
          stopPlexAuthPolling();
          ontoast(m.int_plex_login_expired());
          return;
        }
        void (async () => {
          try {
            const r = await fetch(
              `/api/integrations/plex/pin/${encodeURIComponent(String(pinId))}?code=${encodeURIComponent(code)}&client_id=${encodeURIComponent(clientId)}`
            );
            if (!r.ok) return;
            const d = await r.json();
            if (d.status === 'authorized' && d.token) {
              setDraft('plex_token', String(d.token));
              stopPlexAuthPolling();
              ontoast(m.int_plex_token_received());
            } else if (d.status === 'expired') {
              stopPlexAuthPolling();
              ontoast(m.int_plex_login_expired());
            }
          } catch {
            // Ignore transient poll errors
          }
        })();
      }, 2000);
    } catch (err) {
      if (popup && !popup.closed) popup.close();
      plexAuthWaiting = false;
      ontoast(m.toast_plex_signin_error({ error: String(err) }));
    }
  }

  async function testIntegration(svc: IntegrationServiceId) {
    testingService = { ...testingService, [svc]: true };
    const body: Record<string, string> = {};
    if (svc === 'plex') {
      body.url = settings.integrations.plex.url || '';
      if (secretDrafts['plex_token']) body.token = secretDrafts['plex_token'];
    } else if (svc === 'radarr') {
      body.url = settings.integrations.radarr.url || '';
      if (secretDrafts['radarr_api_key']) body.api_key = secretDrafts['radarr_api_key'];
    } else if (svc === 'sonarr') {
      body.url = settings.integrations.sonarr.url || '';
      if (secretDrafts['sonarr_api_key']) body.api_key = secretDrafts['sonarr_api_key'];
    } else if (svc === 'transmission') {
      body.url = settings.integrations.transmission.url || '';
      if (secretDrafts['transmission_user']) body.user = secretDrafts['transmission_user'];
      if (secretDrafts['transmission_pass']) body.password = secretDrafts['transmission_pass'];
    } else if (svc === 'qbittorrent') {
      body.url = settings.integrations.qbittorrent.url || '';
      if (secretDrafts['qbittorrent_api_key']) body.api_key = secretDrafts['qbittorrent_api_key'];
      if (secretDrafts['qbittorrent_user']) body.user = secretDrafts['qbittorrent_user'];
      if (secretDrafts['qbittorrent_pass']) body.password = secretDrafts['qbittorrent_pass'];
    }
    try {
      const res = await fetch(`/api/integrations/${svc}/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        testServiceResult = {
          ...testServiceResult,
          [svc]: { ok: true, text: m.toast_connected() },
        };
      } else {
        testServiceResult = {
          ...testServiceResult,
          [svc]: { ok: false, text: localizeApiMessage(data, m.toast_connection_failed({ status: String(res.status) })) },
        };
      }
    } catch (err) {
      testServiceResult = {
        ...testServiceResult,
        [svc]: { ok: false, text: m.toast_network_error({ error: String(err) }) },
      };
    } finally {
      testingService = { ...testingService, [svc]: false };
    }
  }
</script>

<div class="space-y-4">
  <!-- 1. Plex -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">Plex</h2>
      {#if 'Plex' in services}
        <StatusBadge connected={Boolean(services['Plex'])} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.int_plex_desc()}
    </p>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.integrations.plex.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.int_plex_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.int_plex_enable_desc()}</span>
        </div>
      </div>

      {#if settings.integrations.plex.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.int_plex_url()}</span>
              {#if isFromEnv('integrations.plex.url', settings.integrations.plex.url)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <input
              type="text"
              bind:value={settings.integrations.plex.url}
              placeholder="e.g. http://127.0.0.1:32400"
              class="field-input"
            />
          </div>
          <SecretField
            secretKey="plex_token"
            label={m.int_plex_token_label()}
            description={m.int_plex_token_desc()}
            {secrets}
            draftValue={secretDrafts['plex_token']}
            oninput={(v) => setDraft('plex_token', v)}
          />
          <div class="flex flex-wrap items-center gap-2.5">
            <Button
              variant="secondary"
              size="sm"
              disabled={plexAuthWaiting}
              onclick={() => void startPlexSignIn()}
            >
              {plexAuthWaiting ? m.int_plex_signing_in() : m.int_plex_sign_in()}
            </Button>
            {#if plexAuthWaiting && plexAuthUrl}
              <a
                href={plexAuthUrl}
                target="_blank"
                rel="noopener noreferrer"
                class="text-xs font-medium text-accent underline underline-offset-2 hover:opacity-80"
              >
                {m.int_plex_open_login()} ↗
              </a>
            {/if}
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(testingService['plex'])}
              onclick={() => void testIntegration('plex')}
            >
              {testingService['plex'] ? m.btn_testing() : m.btn_test_connection()}
            </Button>
            {#if testServiceResult['plex']}
              <span class={`text-xs font-medium ${testServiceResult['plex'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                {testServiceResult['plex'].text}
              </span>
            {/if}
          </div>

          <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
            <div class="flex items-start gap-2.5">
              <input
                type="checkbox"
                bind:checked={settings.integrations.plex.tv_sync_enabled}
                class="mt-0.5 cursor-pointer accent-accent"
              />
              <div>
                <span class="block text-xs font-semibold text-ink">{m.plex_tv_sync_title()}</span>
                <span class="block text-xs text-ink-muted">{m.cat_plex_sync_desc()}</span>
              </div>
            </div>

            {#if settings.integrations.plex.tv_sync_enabled}
              <div class="space-y-3 border-t border-line-subtle pt-3">
                <div class="rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-[11px] font-medium text-warn-ink">
                  {m.plex_tv_sync_warn()}
                </div>

                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-xs font-semibold text-ink">{m.mappings_heading()}</span>
                  <button
                    type="button"
                    disabled={tokenCategorySelectOptions.length === 0}
                    onclick={addPlexTvMapping}
                    class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
                  >
                    {m.btn_plus_add()}
                  </button>
                </div>

                {#if (settings.integrations.plex.tv_sync_mappings ?? []).length === 0}
                  <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-5 text-center text-xs text-ink-muted">
                    {m.plex_no_mappings()}
                  </div>
                {:else}
                  <div class="space-y-2.5">
                    {#each settings.integrations.plex.tv_sync_mappings ?? [] as mapping, mIdx (`pm-${mIdx}`)}
                      <div class="flex flex-wrap items-center gap-2 rounded-lg border border-line-subtle bg-surface-subtle p-3">
                        <div class="min-w-[180px] flex-1">
                          <SearchableSelect
                            options={tokenCategorySelectOptions}
                            bind:value={mapping.category_id}
                            searchable={false}
                            placeholder={m.placeholder_category()}
                          />
                        </div>
                        <span class="text-xs text-ink-muted">→</span>
                        <div class="min-w-[180px] flex-1">
                          <SearchableSelect
                            options={plexTvLibraryOptions}
                            bind:value={mapping.section_key}
                            searchable={false}
                            placeholder={plexTvLibraryOptions.length ? m.placeholder_plex_library() : m.int_plex_no_libraries()}
                            onchange={(val) => {
                              const found = plexLibraries.find((l) => l.key === val);
                              mapping.section_title = found?.title ?? '';
                            }}
                          />
                        </div>
                        <button
                          type="button"
                          onclick={() => removePlexTvMapping(mIdx)}
                          class="h-[38px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                        >
                          {m.btn_remove()}
                        </button>
                      </div>
                    {/each}
                  </div>
                {/if}
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- 2. Radarr -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">Radarr</h2>
      {#if 'Radarr' in services}
        <StatusBadge connected={Boolean(services['Radarr'])} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.int_radarr_desc()}
    </p>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.integrations.radarr.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.int_radarr_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.int_radarr_enable_desc()}</span>
        </div>
      </div>

      {#if settings.integrations.radarr.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.int_radarr_url()}</span>
              {#if isFromEnv('integrations.radarr.url', settings.integrations.radarr.url)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <input
              type="text"
              bind:value={settings.integrations.radarr.url}
              placeholder="e.g. http://127.0.0.1:7878"
              class="field-input"
            />
          </div>
          <SecretField
            secretKey="radarr_api_key"
            label={m.int_radarr_key_label()}
            description={m.int_radarr_key_desc()}
            {secrets}
            draftValue={secretDrafts['radarr_api_key']}
            oninput={(v) => setDraft('radarr_api_key', v)}
          />
          <div class="flex flex-wrap items-center gap-2.5">
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(testingService['radarr'])}
              onclick={() => void testIntegration('radarr')}
            >
              {testingService['radarr'] ? m.btn_testing() : m.btn_test_connection()}
            </Button>
            {#if testServiceResult['radarr']}
              <span class={`text-xs font-medium ${testServiceResult['radarr'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                {testServiceResult['radarr'].text}
              </span>
            {/if}
          </div>

          <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
            <div class="flex items-start gap-2.5">
              <input
                type="checkbox"
                bind:checked={settings.integrations.radarr.auto_register_enabled}
                class="mt-0.5 cursor-pointer accent-accent"
              />
              <div>
                <span class="block text-xs font-semibold text-ink">{m.arr_auto_register_title()}</span>
                <span class="block text-xs text-ink-muted">{m.arr_auto_register_desc()}</span>
              </div>
            </div>
            {#if settings.integrations.radarr.auto_register_enabled}
              <div class="space-y-3 border-t border-line-subtle pt-3">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-xs font-semibold text-ink">{m.rules_heading()}</span>
                  <button
                    type="button"
                    onclick={() => addArrRule('radarr')}
                    class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
                  >
                    {m.btn_plus_add()}
                  </button>
                </div>
                {#if (settings.integrations.radarr.rules ?? []).length === 0}
                  <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-5 text-center text-xs text-ink-muted">
                    {m.arr_no_rules()}
                  </div>
                {:else}
                  <div class="space-y-2.5">
                    {#each settings.integrations.radarr.rules ?? [] as rule, rIdx (`rad-${rIdx}`)}
                      <div class="space-y-2.5 rounded-lg border border-line-subtle bg-surface-subtle p-3">
                        <div class="flex items-center gap-2">
                          <div class="flex-1">
                            <SearchableSelect options={categorySelectOptions} bind:value={rule.category_id} placeholder={m.placeholder_category()} searchable={false} />
                          </div>
                          <button
                            type="button"
                            onclick={() => removeArrRule('radarr', rIdx)}
                            class="h-[38px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                          >
                            {m.btn_remove()}
                          </button>
                        </div>
                        <MultiSelect
                          options={countryCodeOptions}
                          bind:values={rule.countries}
                          placeholder={m.arr_countries_placeholder()}
                          searchPlaceholder={m.setup_country_search()}
                        />
                      </div>
                    {/each}
                  </div>
                {/if}
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- 3. Sonarr -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">Sonarr</h2>
      {#if 'Sonarr' in services}
        <StatusBadge connected={Boolean(services['Sonarr'])} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.int_sonarr_desc()}
    </p>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.integrations.sonarr.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.int_sonarr_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.int_sonarr_enable_desc()}</span>
        </div>
      </div>

      {#if settings.integrations.sonarr.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.int_sonarr_url()}</span>
              {#if isFromEnv('integrations.sonarr.url', settings.integrations.sonarr.url)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <input
              type="text"
              bind:value={settings.integrations.sonarr.url}
              placeholder="e.g. http://127.0.0.1:8989"
              class="field-input"
            />
          </div>
          <SecretField
            secretKey="sonarr_api_key"
            label={m.int_sonarr_key_label()}
            description={m.int_sonarr_key_desc()}
            {secrets}
            draftValue={secretDrafts['sonarr_api_key']}
            oninput={(v) => setDraft('sonarr_api_key', v)}
          />
          <div class="flex flex-wrap items-center gap-2.5">
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(testingService['sonarr'])}
              onclick={() => void testIntegration('sonarr')}
            >
              {testingService['sonarr'] ? m.btn_testing() : m.btn_test_connection()}
            </Button>
            {#if testServiceResult['sonarr']}
              <span class={`text-xs font-medium ${testServiceResult['sonarr'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                {testServiceResult['sonarr'].text}
              </span>
            {/if}
          </div>

          <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
            <div class="flex items-start gap-2.5">
              <input
                type="checkbox"
                bind:checked={settings.integrations.sonarr.auto_register_enabled}
                class="mt-0.5 cursor-pointer accent-accent"
              />
              <div>
                <span class="block text-xs font-semibold text-ink">{m.arr_auto_register_title()}</span>
                <span class="block text-xs text-ink-muted">{m.arr_auto_register_desc()}</span>
              </div>
            </div>
            {#if settings.integrations.sonarr.auto_register_enabled}
              <div class="space-y-3 border-t border-line-subtle pt-3">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-xs font-semibold text-ink">{m.rules_heading()}</span>
                  <button
                    type="button"
                    onclick={() => addArrRule('sonarr')}
                    class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
                  >
                    {m.btn_plus_add()}
                  </button>
                </div>
                {#if (settings.integrations.sonarr.rules ?? []).length === 0}
                  <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-5 text-center text-xs text-ink-muted">
                    {m.arr_no_rules()}
                  </div>
                {:else}
                  <div class="space-y-2.5">
                    {#each settings.integrations.sonarr.rules ?? [] as rule, rIdx (`son-${rIdx}`)}
                      <div class="space-y-2.5 rounded-lg border border-line-subtle bg-surface-subtle p-3">
                        <div class="flex items-center gap-2">
                          <div class="flex-1">
                            <SearchableSelect options={categorySelectOptions} bind:value={rule.category_id} placeholder={m.placeholder_category()} searchable={false} />
                          </div>
                          <button
                            type="button"
                            onclick={() => removeArrRule('sonarr', rIdx)}
                            class="h-[38px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                          >
                            {m.btn_remove()}
                          </button>
                        </div>
                        <MultiSelect
                          options={countryCodeOptions}
                          bind:values={rule.countries}
                          placeholder={m.arr_countries_placeholder()}
                          searchPlaceholder={m.setup_country_search()}
                        />
                      </div>
                    {/each}
                  </div>
                {/if}
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  {#if settings.integrations.transmission.enabled && settings.integrations.qbittorrent.enabled}
    <!-- Primary Torrent Client -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <h2 class="text-base font-semibold text-accent">{m.int_primary_dl_title()}</h2>
      <p class="mt-1 text-xs text-ink-muted">
        {m.int_primary_dl_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4">
        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.int_primary_dl_label()}</span>
          <SearchableSelect
            options={primaryDownloaderOptions}
            bind:value={settings.general.primary_downloader}
            searchable={false}
          />
        </div>
      </div>
    </div>
  {/if}

  <!-- 4. Transmission -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">Transmission</h2>
      {#if 'Transmission' in services}
        <StatusBadge connected={Boolean(services['Transmission'])} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.int_tr_desc()}
    </p>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.integrations.transmission.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.int_tr_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.int_tr_enable_desc()}</span>
        </div>
      </div>

      {#if settings.integrations.transmission.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.int_tr_url()}</span>
              {#if isFromEnv('integrations.transmission.url', settings.integrations.transmission.url)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <input
              type="text"
              bind:value={settings.integrations.transmission.url}
              placeholder="e.g. http://192.168.1.10:9091/transmission/rpc"
              class="field-input"
            />
          </div>
          <SecretField
            secretKey="transmission_user"
            label={m.int_tr_user()}
            {secrets}
            draftValue={secretDrafts['transmission_user']}
            oninput={(v) => setDraft('transmission_user', v)}
          />
          <SecretField
            secretKey="transmission_pass"
            label={m.int_tr_pass()}
            {secrets}
            draftValue={secretDrafts['transmission_pass']}
            oninput={(v) => setDraft('transmission_pass', v)}
          />
          <div class="flex flex-wrap items-center gap-2.5">
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(testingService['transmission'])}
              onclick={() => void testIntegration('transmission')}
            >
              {testingService['transmission'] ? m.btn_testing() : m.btn_test_connection()}
            </Button>
            {#if testServiceResult['transmission']}
              <span class={`text-xs font-medium ${testServiceResult['transmission'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                {testServiceResult['transmission'].text}
              </span>
            {/if}
          </div>
          <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
            <div class="flex items-start gap-2.5">
              <input
                type="checkbox"
                bind:checked={settings.integrations.transmission.restrict_to_inbox}
                class="mt-0.5 cursor-pointer accent-accent"
              />
              <div>
                <span class="block text-xs font-semibold text-ink">{m.int_restrict_inbox_title()}</span>
                <span class="block text-xs text-ink-muted">{m.int_restrict_inbox_desc()}</span>
              </div>
            </div>
            {#if settings.integrations.transmission.restrict_to_inbox}
              <div class="flex flex-col gap-1 border-t border-line-subtle pt-3">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-xs font-medium text-ink-secondary">{m.int_tr_inbox_path()}</span>
                  {#if isFromEnv('integrations.transmission.inbox_root', settings.integrations.transmission.inbox_root || '')}
                    <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                  {/if}
                </div>
                <input
                  type="text"
                  bind:value={settings.integrations.transmission.inbox_root}
                  placeholder={m.int_inbox_placeholder()}
                  class="field-input font-mono text-xs"
                />
                <span class="text-[11px] text-ink-muted">{m.int_tr_inbox_hint()}</span>
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- 5. qBittorrent -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">qBittorrent</h2>
      {#if 'qBittorrent' in services}
        <StatusBadge connected={Boolean(services['qBittorrent'])} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.int_qbit_desc()}
    </p>
    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.integrations.qbittorrent.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.int_qbit_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.int_qbit_enable_desc()}</span>
        </div>
      </div>

      {#if settings.integrations.qbittorrent.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.int_qbit_url()}</span>
              {#if isFromEnv('integrations.qbittorrent.url', settings.integrations.qbittorrent.url)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <input
              type="text"
              bind:value={settings.integrations.qbittorrent.url}
              placeholder="e.g. http://192.168.1.10:8080"
              class="field-input"
            />
          </div>
          <SecretField
            secretKey="qbittorrent_api_key"
            label={m.int_qbit_api_key()}
            description={m.int_qbit_api_key_desc()}
            placeholder="e.g. qbt_..."
            {secrets}
            draftValue={secretDrafts['qbittorrent_api_key']}
            oninput={(v) => setDraft('qbittorrent_api_key', v)}
          />
          <SecretField
            secretKey="qbittorrent_user"
            label={m.int_qbit_user()}
            {secrets}
            draftValue={secretDrafts['qbittorrent_user']}
            oninput={(v) => setDraft('qbittorrent_user', v)}
          />
          <SecretField
            secretKey="qbittorrent_pass"
            label={m.int_qbit_pass()}
            {secrets}
            draftValue={secretDrafts['qbittorrent_pass']}
            oninput={(v) => setDraft('qbittorrent_pass', v)}
          />
          <div class="flex flex-wrap items-center gap-2.5">
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(testingService['qbittorrent'])}
              onclick={() => void testIntegration('qbittorrent')}
            >
              {testingService['qbittorrent'] ? m.btn_testing() : m.btn_test_connection()}
            </Button>
            {#if testServiceResult['qbittorrent']}
              <span class={`text-xs font-medium ${testServiceResult['qbittorrent'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                {testServiceResult['qbittorrent'].text}
              </span>
            {/if}
          </div>
          <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
            <div class="flex items-start gap-2.5">
              <input
                type="checkbox"
                bind:checked={settings.integrations.qbittorrent.restrict_to_inbox}
                class="mt-0.5 cursor-pointer accent-accent"
              />
              <div>
                <span class="block text-xs font-semibold text-ink">{m.int_restrict_inbox_title()}</span>
                <span class="block text-xs text-ink-muted">{m.int_restrict_inbox_desc()}</span>
              </div>
            </div>
            {#if settings.integrations.qbittorrent.restrict_to_inbox}
              <div class="flex flex-col gap-1 border-t border-line-subtle pt-3">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-xs font-medium text-ink-secondary">{m.int_qbit_inbox_path()}</span>
                  {#if isFromEnv('integrations.qbittorrent.inbox_root', settings.integrations.qbittorrent.inbox_root || '')}
                    <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                  {/if}
                </div>
                <input
                  type="text"
                  bind:value={settings.integrations.qbittorrent.inbox_root}
                  placeholder={m.int_inbox_placeholder()}
                  class="field-input font-mono text-xs"
                />
                <span class="text-[11px] text-ink-muted">{m.int_qbit_inbox_hint()}</span>
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>
</div>
