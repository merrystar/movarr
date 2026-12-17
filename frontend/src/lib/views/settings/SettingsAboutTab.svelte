<script lang="ts">
  import { onMount } from 'svelte';
  import Chip from '../../components/Chip.svelte';
  import * as m from '../../../paraglide/messages';

  let aboutInfo = $state<Record<string, string | boolean> | null>(null);
  let loadingAbout = $state(false);

  async function loadAboutInfo() {
    loadingAbout = true;
    try {
      const res = await fetch('/api/about');
      if (res.ok) aboutInfo = await res.json();
    } catch {
      // ignore transient error
    } finally {
      loadingAbout = false;
    }
  }

  onMount(() => {
    void loadAboutInfo();
  });
</script>

<div class="rounded-xl border border-line-subtle bg-surface p-5">
  <h2 class="text-base font-semibold text-accent">{m.about_title()}</h2>
  <p class="mt-1 text-xs text-ink-muted">{m.about_subtitle()}</p>

  {#if loadingAbout && !aboutInfo}
    <div class="mt-4 text-xs text-ink-muted">{m.about_loading()}</div>
  {:else if aboutInfo}
    {#if aboutInfo.update_available && aboutInfo.latest_version}
      <div class="mt-4 flex max-w-xl flex-wrap items-center justify-between gap-3 rounded-lg border border-accent/40 bg-accent-soft px-4 py-3 text-xs">
        <span class="font-semibold text-accent-ink">
          {m.about_update_available({ version: String(aboutInfo.latest_version) })}
        </span>
        {#if aboutInfo.release_url}
          <a
            href={String(aboutInfo.release_url)}
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex h-[30px] items-center rounded-lg bg-accent px-3 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover"
          >
            {m.about_view_release()} ↗
          </a>
        {/if}
      </div>
    {/if}
    <div class="mt-4 max-w-xl divide-y divide-line-subtle rounded-lg border border-line-subtle bg-surface-subtle text-xs">
      {#each [
        [m.about_movarr_version(), `v${aboutInfo.version}`],
        [m.about_python_runtime(), String(aboutInfo.python_version || '—')],
        [m.about_python_executable(), String(aboutInfo.python_executable || '—')],
        [m.about_sqlite_version(), String(aboutInfo.sqlite_version || '—')],
        [m.about_os(), String(aboutInfo.os || '—')],
        [m.about_architecture(), String(aboutInfo.architecture || '—')],
        [m.about_environment(), String(aboutInfo.environment || '—')],
        [m.about_move_backend(), String(aboutInfo.move_backend || '—')],
        [m.about_inbox_folder(), String(aboutInfo.inbox_dir || '—')],
        [m.about_media_folder(), String(aboutInfo.media_dir || '—')],
        [m.about_db_file(), String(aboutInfo.db_file || '—')],
        [m.about_settings_file(), String(aboutInfo.settings_file || '—')],
      ] as [label, val] (label)}
        <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
          <span class="font-medium text-ink-secondary">{label}</span>
          <Chip variant="code" shape="tag">{val}</Chip>
        </div>
      {/each}
    </div>
  {/if}
</div>
