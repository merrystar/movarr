<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { RefreshCw } from 'lucide-svelte';
  import Button from './Button.svelte';
  import Chip from './Chip.svelte';
  import Modal from './Modal.svelte';
  import SearchableSelect from './SearchableSelect.svelte';
  import * as m from '../../paraglide/messages';
  import type { DownloadBackendInfo, DownloadItem, SelectOption } from '../types';

  interface Props {
    ontoast: (msg: string) => void;
    pendingNames?: string[];
  }

  let { ontoast, pendingNames = [] }: Props = $props();
  const pendingSet = $derived(new Set(pendingNames));

  let enabled = $state(false);
  let loaded = $state(false);
  let backends = $state<DownloadBackendInfo[]>([]);
  let items = $state<DownloadItem[]>([]);
  let magnetInput = $state('');
  let selectedBackend = $state('');
  let adding = $state(false);
  let refreshing = $state(false);
  let dragging = $state(false);
  let busyKeys = $state<Record<string, boolean>>({});
  let fileInputEl: HTMLInputElement | undefined = $state();
  let confirmRemoveItem = $state<DownloadItem | null>(null);
  let deleteLocalFiles = $state(false);

  const enabledBackends = $derived(backends.filter((b) => b.enabled));
  const backendOptions = $derived<SelectOption[]>(
    enabledBackends.map((b) => ({ value: b.id, label: b.label }))
  );

  $effect(() => {
    if (enabledBackends.length > 0 && !enabledBackends.some((b) => b.id === selectedBackend)) {
      selectedBackend = enabledBackends[0].id;
    }
  });

  let fetchInFlight = false;

  async function fetchDownloads(manual = false) {
    if (fetchInFlight && !manual) return;
    fetchInFlight = true;
    if (manual) refreshing = true;
    try {
      const res = await fetch('/api/downloads');
      if (!res.ok) return;
      const data = await res.json();
      enabled = Boolean(data.enabled);
      backends = Array.isArray(data.backends) ? data.backends : [];
      items = Array.isArray(data.items) ? data.items : [];
      loaded = true;
    } catch {
      // ignore transient polling errors
    } finally {
      fetchInFlight = false;
      if (manual) refreshing = false;
    }
  }

  let pollTimer: ReturnType<typeof setInterval> | null = null;
  onMount(() => {
    void fetchDownloads();
    pollTimer = setInterval(() => {
      if (!document.hidden) void fetchDownloads();
    }, 5000);
  });
  onDestroy(() => {
    if (pollTimer) clearInterval(pollTimer);
  });

  function formatBytes(bytes: number): string {
    if (!bytes || bytes <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let v = bytes;
    let idx = 0;
    while (v >= 1024 && idx < units.length - 1) {
      v /= 1024;
      idx += 1;
    }
    return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[idx]}`;
  }

  function formatSpeed(bps: number): string {
    return bps > 0 ? `${formatBytes(bps)}/s` : '—';
  }

  function formatPercent(progress: number): string {
    if (progress >= 1) return '100%';
    if (progress <= 0) return '0%';
    const floored = Math.min(99.9, Math.floor(progress * 1000) / 10);
    return `${floored.toFixed(1)}%`;
  }

  function formatEta(sec: number): string {
    if (!sec || sec < 0 || sec > 8640000) return '—';
    const h = Math.floor(sec / 3600);
    const min = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (h > 0) return `${h}h ${min}m`;
    if (min > 0) return `${min}m ${s}s`;
    return `${s}s`;
  }

  function stateBadge(state: string): [string, string] {
    switch (state) {
      case 'downloading':
        return ['bg-accent-soft text-accent', m.downloads_state_downloading()];
      case 'retrieving_metadata':
        return ['bg-warn-soft text-warn-ink', m.downloads_state_retrieving_metadata()];
      case 'seeding':
      case 'completed':
        return ['bg-success-soft text-success-ink', state === 'seeding' ? m.downloads_state_seeding() : m.downloads_state_completed()];
      case 'paused':
        return ['bg-surface-muted text-ink-muted', m.downloads_state_paused()];
      case 'checking':
        return ['bg-warn-soft text-warn-ink', m.downloads_state_checking()];
      case 'moving':
        return ['bg-warn-soft text-warn-ink', m.downloads_state_moving()];
      case 'queued':
        return ['bg-surface-muted text-ink-secondary', m.downloads_state_queued()];
      case 'error':
        return ['bg-danger-soft text-danger-ink', m.downloads_state_error()];
      default:
        return ['bg-surface-muted text-ink-muted', state];
    }
  }

  async function addMagnet() {
    const magnet = magnetInput.trim();
    if (!magnet) return;
    adding = true;
    try {
      const res = await fetch('/api/downloads/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ magnet, backend: selectedBackend }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        magnetInput = '';
        ontoast(data.detail || m.downloads_toast_added());
        await fetchDownloads();
      } else {
        ontoast(m.downloads_toast_add_failed({ detail: String(data.detail || res.status) }));
      }
    } catch (err) {
      ontoast(m.downloads_toast_add_error({ error: String(err) }));
    } finally {
      adding = false;
    }
  }

  function arrayBufferToBase64(buf: ArrayBuffer): string {
    const bytes = new Uint8Array(buf);
    let binary = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  async function uploadTorrentFile(file: File) {
    if (!file.name.toLowerCase().endsWith('.torrent')) {
      ontoast(m.downloads_toast_invalid_file());
      return;
    }
    adding = true;
    try {
      const buf = await file.arrayBuffer();
      const res = await fetch('/api/downloads/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          torrent_base64: arrayBufferToBase64(buf),
          filename: file.name,
          backend: selectedBackend,
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        ontoast(data.detail || m.downloads_toast_added_file({ name: file.name }));
        await fetchDownloads();
      } else {
        ontoast(m.downloads_toast_upload_failed({ detail: String(data.detail || res.status) }));
      }
    } catch (err) {
      ontoast(m.downloads_toast_upload_error({ error: String(err) }));
    } finally {
      adding = false;
      if (fileInputEl) fileInputEl.value = '';
    }
  }

  function handleFileChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    if (file) void uploadTorrentFile(file);
  }

  function handleDrop(e: DragEvent) {
    e.preventDefault();
    dragging = false;
    const file = e.dataTransfer?.files?.[0];
    if (file) void uploadTorrentFile(file);
  }

  async function runDownloadAction(
    it: DownloadItem,
    action: 'pause' | 'resume' | 'remove',
    deleteFiles = false
  ) {
    const key = `${it.backend}:${it.id}`;
    busyKeys[key] = true;
    try {
      const res = await fetch(
        `/api/downloads/${encodeURIComponent(it.backend)}/${encodeURIComponent(it.id)}/action`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action, delete_files: deleteFiles }),
        }
      );
      const data = await res.json();
      if (res.ok && data.ok) {
        await fetchDownloads();
      } else {
        ontoast(m.downloads_toast_action_failed({ detail: String(data.detail || res.status) }));
      }
    } catch (err) {
      ontoast(m.downloads_toast_action_error({ error: String(err) }));
    } finally {
      busyKeys[key] = false;
    }
  }
</script>

{#if loaded && enabled}
  <div
    class={`mb-4 rounded-xl border p-5 transition-colors ${
      dragging
        ? 'border-accent bg-accent-soft/40'
        : 'border-line-subtle bg-surface'
    }`}
    ondragover={(e) => {
      e.preventDefault();
      dragging = true;
    }}
    ondragleave={() => {
      dragging = false;
    }}
    ondrop={handleDrop}
    role="region"
    aria-label={m.downloads_title()}
  >
    <div class="mb-3.5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="text-base font-semibold text-accent">{m.downloads_title()}</h2>
          <Chip variant="neutral" shape="pill">{items.length}</Chip>
        </div>
        <p class="mt-0.5 text-xs text-ink-muted">{m.downloads_subtitle()}</p>
      </div>
      <div class="flex items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          class="!px-2"
          title={m.btn_refresh()}
          disabled={refreshing}
          onclick={() => void fetchDownloads(true)}
        >
          <RefreshCw class={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
        </Button>
      </div>
    </div>

    <!-- Add Magnet / Upload .torrent bar -->
    <div class="mb-4 flex flex-wrap items-center gap-2">
      {#if enabledBackends.length > 1}
        <div class="w-40 shrink-0">
          <SearchableSelect
            options={backendOptions}
            bind:value={selectedBackend}
            searchable={false}
          />
        </div>
      {/if}
      <input
        type="text"
        bind:value={magnetInput}
        placeholder={m.downloads_magnet_placeholder()}
        disabled={adding}
        onkeydown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            void addMagnet();
          }
        }}
        class="field-input min-w-[220px] flex-1 font-mono text-xs"
      />
      <Button
        variant="primary"
        size="md"
        disabled={adding || !magnetInput.trim()}
        onclick={() => void addMagnet()}
      >
        {adding ? '...' : m.downloads_add_btn()}
      </Button>
      <input
        bind:this={fileInputEl}
        type="file"
        accept=".torrent,application/x-bittorrent"
        class="hidden"
        onchange={handleFileChange}
      />
      <Button
        variant="secondary"
        size="md"
        disabled={adding}
        onclick={() => fileInputEl?.click()}
      >
        {m.downloads_upload_btn()}
      </Button>
    </div>

    {#if dragging}
      <div class="mb-3 rounded-lg border-2 border-dashed border-accent bg-accent-soft/60 py-6 text-center text-xs font-semibold text-accent-ink">
        {m.downloads_drop_hint()}
      </div>
    {/if}

    {#if items.length === 0}
      <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-6 text-center text-xs text-ink-muted">
        {m.downloads_empty()}
      </div>
    {:else}
      <div class="overflow-x-auto">
        <table class="w-full border-collapse text-sm">
          <thead>
            <tr class="border-b border-line text-left text-xs uppercase tracking-wider text-ink-muted">
              <th class="px-3 py-2">{m.downloads_col_name()}</th>
              <th class="px-3 py-2">{m.downloads_col_progress()}</th>
              <th class="px-3 py-2">{m.downloads_col_speed_eta()}</th>
              <th class="px-3 py-2">{m.downloads_col_status()}</th>
              <th class="px-3 py-2 text-right">{m.downloads_col_actions()}</th>
            </tr>
          </thead>
          <tbody>
            {#each items as it (`${it.backend}:${it.id}`)}
              {@const [badgeClass, badgeLabel] = stateBadge(it.status)}
              {@const pct = it.progress >= 1 ? 100 : Math.min(99.9, Math.floor(it.progress * 1000) / 10)}
              {@const pctLabel = formatPercent(it.progress)}
              {@const isBusy = Boolean(busyKeys[`${it.backend}:${it.id}`])}
              <tr class="border-b border-line-subtle align-middle transition-colors hover:bg-surface-subtle">
                <td class="max-w-md px-3 py-2.5">
                  <div class="flex items-center gap-2">
                    <span class="truncate font-medium text-ink" data-tooltip={it.name}>{it.name}</span>
                    {#if enabledBackends.length > 1}
                      <span class="shrink-0 rounded bg-surface-muted px-1.5 py-0.5 text-[10px] font-semibold uppercase text-ink-muted">
                        {it.backend === 'qbittorrent' ? 'qBit' : 'TR'}
                      </span>
                    {/if}
                  </div>
                  <div class="mt-0.5 text-[11px] text-ink-muted">
                    {formatBytes(it.downloaded_bytes)} / {formatBytes(it.size_bytes)}
                  </div>
                </td>
                <td class="whitespace-nowrap px-3 py-2.5">
                  <div class="flex items-center gap-2">
                    <div class="h-1.5 w-28 shrink-0 overflow-hidden rounded-full bg-surface-muted">
                      <div
                        class={`h-full rounded-full transition-all ${
                          it.status === 'error' ? 'bg-danger' : pct >= 100 ? 'bg-success' : 'bg-accent'
                        }`}
                        style={`width: ${pct}%`}
                      ></div>
                    </div>
                    <span class="w-12 shrink-0 text-right font-mono text-[11px] text-ink-secondary">{pctLabel}</span>
                  </div>
                </td>
                <td class="whitespace-nowrap px-3 py-2.5 font-mono text-xs text-ink-secondary">
                  <div>↓ {formatSpeed(it.download_speed)}</div>
                  <div class="text-[11px] text-ink-muted">
                    ↑ {formatSpeed(it.upload_speed)} · {formatEta(it.eta_sec)}
                  </div>
                </td>
                <td class="whitespace-nowrap px-3 py-2.5">
                  <div class="flex flex-col items-start gap-1">
                    <span
                      class={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${badgeClass}`}
                      data-tooltip={it.status === 'error' && it.error_detail ? it.error_detail : undefined}
                    >
                      {badgeLabel}
                    </span>
                    {#if it.status === 'error' && it.error_detail}
                      <span class="max-w-[200px] truncate text-[11px] text-danger-ink" data-tooltip={it.error_detail}>
                        {it.error_detail}
                      </span>
                    {/if}
                    {#if pendingSet.has(it.name)}
                      <Chip variant="warn">{m.downloads_state_in_queue()}</Chip>
                    {/if}
                  </div>
                </td>
                <td class="whitespace-nowrap px-3 py-2.5 text-right">
                  <div class="inline-flex items-center gap-1.5">
                    {#if it.status === 'paused'}
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={isBusy}
                        onclick={() => void runDownloadAction(it, 'resume')}
                      >
                        {m.downloads_btn_resume()}
                      </Button>
                    {:else}
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={isBusy}
                        onclick={() => void runDownloadAction(it, 'pause')}
                      >
                        {m.downloads_btn_pause()}
                      </Button>
                    {/if}
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={isBusy}
                      onclick={() => {
                        confirmRemoveItem = it;
                        deleteLocalFiles = false;
                      }}
                    >
                      {m.btn_remove()}
                    </Button>
                  </div>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </div>
{/if}

<Modal
  open={confirmRemoveItem !== null}
  title={m.downloads_remove_title()}
  maxWidth="max-w-sm"
  onclose={() => {
    confirmRemoveItem = null;
  }}
>
  {#if confirmRemoveItem}
    <p class="text-xs leading-relaxed text-ink-secondary">
      {m.downloads_remove_desc({ name: confirmRemoveItem.name })}
    </p>
    <div class="mt-3 flex items-start gap-2.5 rounded-lg border border-line-subtle bg-surface-subtle p-3">
      <input
        type="checkbox"
        bind:checked={deleteLocalFiles}
        class="mt-0.5 cursor-pointer accent-danger"
      />
      <span class="text-xs text-ink">{m.downloads_remove_delete_files()}</span>
    </div>
  {/if}
  {#snippet actions()}
    <Button
      variant="secondary"
      size="sm"
      onclick={() => {
        confirmRemoveItem = null;
      }}
    >
      {m.btn_cancel()}
    </Button>
    <Button
      variant="danger"
      size="sm"
      onclick={() => {
        if (confirmRemoveItem) {
          const target = confirmRemoveItem;
          const del = deleteLocalFiles;
          confirmRemoveItem = null;
          void runDownloadAction(target, 'remove', del);
        }
      }}
    >
      {m.btn_remove()}
    </Button>
  {/snippet}
</Modal>
