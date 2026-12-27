<script lang="ts">
  import PatternTagInput from '../../components/PatternTagInput.svelte';
  import SearchableSelect from '../../components/SearchableSelect.svelte';
  import { buildUiLanguageOptions } from '../../i18n';
  import * as m from '../../../paraglide/messages';
  import type { SelectOption, SettingsData } from '../../types';

  interface Props {
    settings: SettingsData;
    countryOptions: SelectOption[];
    isFromEnv: (fieldKey: string, currentValue: string | undefined) => boolean;
  }

  let {
    settings = $bindable(),
    countryOptions,
    isFromEnv,
  }: Props = $props();

  const uiLanguageOptions: SelectOption[] = buildUiLanguageOptions();

  const moveBackendOptions: SelectOption[] = [
    { value: 'local', label: 'Local Move (local)' },
    { value: 'symlink', label: 'Symlink — Keep Seeding (symlink)' },
    { value: 'ssh_linux', label: 'Remote SSH — Linux (ssh_linux)' },
    { value: 'ssh_windows', label: 'Remote SSH — Windows (ssh_windows)' },
  ];
</script>

<div class="space-y-4">
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
      <h2 class="text-base font-semibold text-accent">{m.general_title()}</h2>
      <a
        href="/api/docs"
        target="_blank"
        rel="noreferrer"
        class="rounded-lg border border-line bg-surface-muted px-2.5 py-1 text-xs font-medium text-accent-ink hover:border-accent"
      >
        {m.settings_api_docs()} ↗
      </a>
    </div>
    <div class="max-w-xl space-y-4">
      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.general_ui_language()}</span>
        <span class="text-[11px] text-ink-muted">{m.general_ui_language_desc()}</span>
        <SearchableSelect
          options={uiLanguageOptions}
          bind:value={settings.general.ui_language}
          searchable={false}
        />
      </div>

      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.general_home_country()}</span>
        <span class="text-[11px] text-ink-muted">{m.general_home_country_desc()}</span>
        <SearchableSelect
          options={countryOptions}
          bind:value={settings.general.home_country}
          searchable={true}
          searchPlaceholder={m.setup_country_search()}
        />
      </div>

      <div class="flex flex-col gap-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-medium text-ink-secondary">{m.general_inbox_folder()}</span>
          {#if isFromEnv('general.torrent_dir', settings.general.torrent_dir)}
            <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
          {/if}
        </div>
        <span class="text-[11px] text-ink-muted">{m.general_inbox_folder_desc()}</span>
        <input
          type="text"
          bind:value={settings.general.torrent_dir}
          placeholder="e.g. /mnt/Torrent"
          class="field-input"
        />
      </div>

      <div class="flex flex-col gap-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-medium text-ink-secondary">{m.general_media_folder()}</span>
          {#if isFromEnv('general.media_dir', settings.general.media_dir)}
            <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
          {/if}
        </div>
        <span class="text-[11px] text-ink-muted">{m.general_media_folder_desc()}</span>
        <input
          type="text"
          bind:value={settings.general.media_dir}
          placeholder="e.g. /mnt/Media"
          class="field-input"
        />
      </div>

      <div class="flex flex-col gap-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-medium text-ink-secondary">{m.general_move_backend()}</span>
          {#if isFromEnv('general.move_backend', settings.general.move_backend)}
            <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
          {/if}
        </div>
        <span class="text-[11px] text-ink-muted">{m.general_move_backend_desc()}</span>
        <SearchableSelect
          options={moveBackendOptions}
          bind:value={settings.general.move_backend}
          searchable={false}
        />
        {#if settings.general.move_backend === 'symlink'}
          <div class="mt-1 rounded-lg border border-accent/30 bg-accent-soft px-3 py-2 text-[11px] leading-relaxed text-ink-secondary">
            {m.general_move_symlink_note()}
          </div>
        {:else if settings.general.move_backend === 'ssh_linux' || settings.general.move_backend === 'ssh_windows'}
          <div class="mt-1 rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-[11px] leading-relaxed text-ink-muted">
            {m.general_move_ssh_note()}
          </div>
        {/if}
      </div>

      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.general_scan_interval()}</span>
        <span class="text-[11px] text-ink-muted">{m.general_scan_interval_desc()}</span>
        <input type="number" min="10" max="86400" bind:value={settings.general.scan_interval_sec} class="field-input" />
      </div>

      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.general_stable_scans()}</span>
        <span class="text-[11px] text-ink-muted">
          {m.general_stable_scans_desc()}
        </span>
        <input type="number" min="0" max="60" bind:value={settings.general.stable_scans_required} class="field-input" />
      </div>

      <div class="flex flex-col gap-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-medium text-ink-secondary">{m.general_ignored_names()}</span>
          {#if isFromEnv('general.ignore_names', (settings.general.ignore_names ?? []).join(', '))}
            <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
          {/if}
        </div>
        <span class="text-[11px] text-ink-muted">{m.general_ignored_names_desc()}</span>
        <PatternTagInput
          bind:values={settings.general.ignore_names}
          placeholder={m.general_ignored_names_placeholder()}
        />
      </div>

      <div class="flex flex-col gap-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-medium text-ink-secondary">{m.general_public_url()}</span>
          {#if isFromEnv('general.web_ui_public_url', settings.general.web_ui_public_url)}
            <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
          {/if}
        </div>
        <span class="text-[11px] text-ink-muted">{m.general_public_url_desc()}</span>
        <input
          type="url"
          bind:value={settings.general.web_ui_public_url}
          placeholder="e.g. http://192.168.1.10:8787"
          class="field-input font-mono text-xs"
        />
      </div>

      <div class="flex items-start gap-2.5 border-t border-line-subtle pt-4">
        <input
          type="checkbox"
          bind:checked={settings.general.allow_unknown_token_fallback}
          class="mt-0.5 cursor-pointer accent-accent"
        />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.general_unknown_fallback()}</span>
          <span class="block text-xs text-ink-muted">{m.general_unknown_fallback_desc()}</span>
        </div>
      </div>

      <div class="flex items-start gap-2.5 border-t border-line-subtle pt-4">
        <input
          type="checkbox"
          bind:checked={settings.general.split_mixed_packs}
          class="mt-0.5 cursor-pointer accent-accent"
        />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.general_split_mixed()}</span>
          <span class="block text-xs text-ink-muted">{m.general_split_mixed_desc()}</span>
        </div>
      </div>
    </div>
  </div>
</div>
