<script lang="ts">
  import Button from '../components/Button.svelte';
  import Chip from '../components/Chip.svelte';
  import Modal from '../components/Modal.svelte';
  import LiveLogsView from './LiveLogsView.svelte';
  import SettingsAboutTab from './settings/SettingsAboutTab.svelte';
  import SettingsCategoriesTab from './settings/SettingsCategoriesTab.svelte';
  import SettingsClassifiersTab from './settings/SettingsClassifiersTab.svelte';
  import SettingsGeneralTab from './settings/SettingsGeneralTab.svelte';
  import SettingsIntegrationsTab from './settings/SettingsIntegrationsTab.svelte';
  import SettingsNotificationsTab from './settings/SettingsNotificationsTab.svelte';
  import * as m from '../../paraglide/messages';
  import type {
    GenreInfo,
    LogEntry,
    RuntimeDefaults,
    SecretSummary,
    SelectOption,
    SettingsData,
  } from '../types';

  interface Props {
    settings: SettingsData;
    secretDrafts: Record<string, string>;
    secrets: SecretSummary[];
    services: Record<string, boolean>;
    updateAvailable?: boolean;
    runtimeDefaults: RuntimeDefaults;
    countryOptions: SelectOption[];
    countryCodeByName: Record<string, string>;
    languageOptions: SelectOption[];
    genreList: GenreInfo[];
    isDirty: boolean;
    saving: boolean;
    aiModelsByKey: Record<string, string[]>;
    aiModelsLoadingByKey: Record<string, boolean>;
    logs: LogEntry[];
    sseConnected: boolean;
    onconnectlogs: () => void;
    onclearlogs: () => void;
    onsave: () => Promise<boolean>;
    ondiscard: () => void;
    onrefreshmodelsfor: (provider: string, baseUrl?: string) => Promise<void>;
    onrefreshallmodels: () => Promise<void>;
    ontoast: (msg: string) => void;
  }

  let {
    settings = $bindable(),
    secretDrafts = $bindable(),
    secrets,
    services,
    updateAvailable = false,
    runtimeDefaults,
    countryOptions,
    countryCodeByName,
    languageOptions,
    genreList,
    isDirty,
    saving,
    aiModelsByKey,
    aiModelsLoadingByKey,
    logs,
    sseConnected,
    onconnectlogs,
    onclearlogs,
    onsave,
    ondiscard,
    onrefreshmodelsfor,
    onrefreshallmodels,
    ontoast,
  }: Props = $props();

  const countryCodeOptions = $derived<SelectOption[]>(
    countryOptions.map((opt) => ({
      value: countryCodeByName[opt.value] || opt.value,
      label: opt.label,
    }))
  );

  function isFromEnv(fieldKey: string, currentValue: string | undefined): boolean {
    const ev = runtimeDefaults.env_values?.[fieldKey];
    return Boolean(ev && (currentValue ?? '').trim() === ev);
  }

  function setDraft(key: string, val: string) {
    secretDrafts = { ...secretDrafts, [key]: val };
  }

  function hasSecretConfigured(key: string): boolean {
    const draft = secretDrafts[key];
    if (draft !== undefined) return draft.trim().length > 0;
    return Boolean(secrets.find((s) => s.key === key)?.configured);
  }

  const VALID_SUB_TABS = ['categories', 'classifiers', 'general', 'integrations', 'notifications', 'logs', 'about'] as const;
  type SettingsSubTab = (typeof VALID_SUB_TABS)[number];

  function parseSubTabFromHash(): SettingsSubTab {
    const parts = window.location.hash.replace(/^#\/?/, '').split('/');
    const raw = (parts[0]?.toLowerCase() === 'settings' ? parts[1] : '')?.toLowerCase() ?? '';
    if ((VALID_SUB_TABS as readonly string[]).includes(raw)) {
      return raw as SettingsSubTab;
    }
    return 'categories';
  }

  let subTab = $state<SettingsSubTab>(parseSubTabFromHash());
  let pendingSubTab = $state<SettingsSubTab | null>(null);

  $effect(() => {
    const target = `#settings/${subTab}`;
    if (window.location.hash !== target) {
      history.replaceState(null, '', target);
    }
    if (subTab === 'logs') {
      onconnectlogs();
    }
  });

  function switchSubTab(tab: SettingsSubTab) {
    if (tab === subTab) return;
    if (isDirty) {
      pendingSubTab = tab;
      return;
    }
    subTab = tab;
    if (tab === 'logs') onconnectlogs();
  }

  function discardSubTabChange() {
    ondiscard();
    const target = pendingSubTab;
    pendingSubTab = null;
    if (target) {
      subTab = target;
      if (target === 'logs') onconnectlogs();
    }
  }

  async function saveSubTabChange() {
    const ok = await onsave();
    if (!ok) return;
    const target = pendingSubTab;
    pendingSubTab = null;
    if (target) {
      subTab = target;
      if (target === 'logs') onconnectlogs();
    }
  }
</script>

<!-- Sub-tabs Bar + Right-aligned Save Settings Button -->
<div class="mb-4 flex min-h-[34px] flex-wrap items-center justify-between gap-2 border-b border-line-subtle pb-3">
  <div class="flex flex-wrap items-center gap-2">
    {#each [
      ['categories', m.subtab_categories()],
      ['classifiers', m.subtab_classifiers()],
      ['general', m.subtab_general()],
      ['integrations', m.subtab_integrations()],
      ['notifications', m.subtab_notifications()],
      ['logs', m.subtab_logs()],
      ['about', m.subtab_about()],
    ] as [key, label] (key)}
      <button
        type="button"
        onclick={() => switchSubTab(key as SettingsSubTab)}
        class={`inline-flex h-[34px] items-center gap-1.5 rounded-lg border px-3.5 text-xs font-semibold transition-colors ${
          subTab === key
            ? 'border-accent bg-accent text-accent-fg'
            : 'border-line bg-transparent text-ink-muted hover:bg-surface-hover hover:text-ink'
        }`}
      >
        <span>{label}</span>
        {#if key === 'about' && updateAvailable}
          <Chip variant="badge" size="badge">1</Chip>
        {/if}
      </button>
    {/each}
  </div>

  {#if subTab !== 'logs' && subTab !== 'about'}
    <div class="flex items-center gap-2.5">
      {#if isDirty}
        <span class="rounded-full bg-warn-soft px-2.5 py-0.5 text-xs font-semibold text-warn-ink">
          {m.settings_unsaved_changes()}
        </span>
      {/if}
      <button
        type="button"
        disabled={!isDirty || saving}
        onclick={() => onsave()}
        class="inline-flex h-[34px] items-center rounded-lg bg-accent px-4 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
      >
        {saving ? m.btn_saving() : m.btn_save_settings()}
      </button>
    </div>
  {/if}
</div>

{#key subTab}
  <div class="page-enter">
    {#if subTab === 'categories'}
      <SettingsCategoriesTab
        bind:settings
        {runtimeDefaults}
        {countryCodeByName}
        {countryCodeOptions}
        {languageOptions}
        {genreList}
      />
    {:else if subTab === 'general'}
      <SettingsGeneralTab
        bind:settings
        {countryOptions}
        {isFromEnv}
      />
    {:else if subTab === 'classifiers'}
      <SettingsClassifiersTab
        bind:settings
        {secretDrafts}
        {secrets}
        {services}
        {runtimeDefaults}
        {languageOptions}
        {aiModelsByKey}
        {aiModelsLoadingByKey}
        {isFromEnv}
        {setDraft}
        {onrefreshmodelsfor}
        {onrefreshallmodels}
        {ontoast}
      />
    {:else if subTab === 'integrations'}
      <SettingsIntegrationsTab
        bind:settings
        {secretDrafts}
        {secrets}
        {services}
        {countryCodeOptions}
        {isFromEnv}
        {setDraft}
        {ontoast}
      />
    {:else if subTab === 'notifications'}
      <SettingsNotificationsTab
        bind:settings
        {secretDrafts}
        {secrets}
        {services}
        {isFromEnv}
        {setDraft}
        {hasSecretConfigured}
        {ontoast}
      />
    {:else if subTab === 'logs'}
      <LiveLogsView
        {logs}
        connected={sseConnected}
        onclear={onclearlogs}
      />
    {:else if subTab === 'about'}
      <SettingsAboutTab />
    {/if}
  </div>
{/key}

<Modal
  open={Boolean(pendingSubTab)}
  title={m.modal_unsaved_title()}
  onclose={() => { pendingSubTab = null; }}
>
  <p>{m.modal_unsaved_tab_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" onclick={() => { pendingSubTab = null; }}>
      {m.btn_stay()}
    </Button>
    <Button variant="danger" onclick={discardSubTabChange}>
      {m.btn_discard_switch()}
    </Button>
    <Button variant="primary" disabled={saving} onclick={saveSubTabChange}>
      {saving ? m.btn_saving() : m.btn_save_switch()}
    </Button>
  {/snippet}
</Modal>
