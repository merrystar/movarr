<script lang="ts">
  import Button from '../components/Button.svelte';
  import SearchableSelect from '../components/SearchableSelect.svelte';
  import * as m from '../../paraglide/messages';
  import type { LogEntry, SelectOption } from '../types';

  interface Props {
    logs: LogEntry[];
    connected: boolean;
    onclear: () => void;
  }

  let { logs, connected, onclear }: Props = $props();

  const LOG_HEIGHT_KEY = 'movarr-logs-height';
  const DEFAULT_LOG_HEIGHT = 540;
  const MIN_LOG_HEIGHT = 240;
  const MAX_LOG_HEIGHT = 1400;

  function loadLogHeight(): number {
    try {
      const raw = localStorage.getItem(LOG_HEIGHT_KEY);
      const parsed = raw ? parseInt(raw, 10) : NaN;
      if (!Number.isNaN(parsed) && parsed >= MIN_LOG_HEIGHT && parsed <= MAX_LOG_HEIGHT) {
        return parsed;
      }
    } catch {
      // Ignore storage access errors
    }
    return DEFAULT_LOG_HEIGHT;
  }

  let levelFilter = $state('ALL');
  let search = $state('');
  let autoscroll = $state(true);
  let logHeight = $state(loadLogHeight());
  let viewEl: HTMLDivElement | undefined = $state();

  const levelOptions: SelectOption[] = [
    { value: 'ALL', label: m.logs_level_all() },
    { value: 'INFO', label: 'INFO+' },
    { value: 'WARNING', label: 'WARNING+' },
    { value: 'ERROR', label: 'ERROR' },
  ];

  const LEVEL_WEIGHT: Record<string, number> = {
    DEBUG: 10,
    INFO: 20,
    WARNING: 30,
    ERROR: 40,
    CRITICAL: 50,
  };

  const filtered = $derived.by(() => {
    const minW = levelFilter === 'ALL' ? 0 : (LEVEL_WEIGHT[levelFilter] ?? 0);
    const q = search.trim().toLowerCase();
    return logs.filter((e) => {
      if ((LEVEL_WEIGHT[e.level] ?? 20) < minW) return false;
      if (q && !`${e.ts} ${e.level} ${e.message}`.toLowerCase().includes(q)) return false;
      return true;
    });
  });

  $effect(() => {
    filtered.length;
    if (autoscroll && viewEl) {
      viewEl.scrollTop = viewEl.scrollHeight;
    }
  });

  $effect(() => {
    const el = viewEl;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      const h = Math.round(el.offsetHeight);
      if (h >= MIN_LOG_HEIGHT && h <= MAX_LOG_HEIGHT && Math.abs(h - logHeight) >= 2) {
        logHeight = h;
        try {
          localStorage.setItem(LOG_HEIGHT_KEY, String(h));
        } catch {
          // Ignore storage access errors
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  });

  function levelColor(lvl: string): string {
    if (lvl === 'ERROR' || lvl === 'CRITICAL') return 'text-danger-ink';
    if (lvl === 'WARNING') return 'text-warn-ink';
    if (lvl === 'INFO') return 'text-accent';
    return 'text-ink-muted';
  }
</script>

<div class="rounded-xl border border-line-subtle bg-surface p-5">
  <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
    <div class="flex items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.logs_title()}</h2>
      <span
        class={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
          connected ? 'bg-success-soft text-success-ink' : 'bg-danger-soft text-danger-ink'
        }`}
      >
        {connected ? m.logs_live() : m.logs_reconnecting()}
      </span>
    </div>

    <div class="ml-auto flex flex-wrap items-center justify-end gap-2">
      <div class="w-32">
        <SearchableSelect options={levelOptions} bind:value={levelFilter} searchable={false} />
      </div>
      <input
        type="text"
        bind:value={search}
        placeholder={m.logs_search_placeholder()}
        class="field-input w-56"
      />
      <label class="flex cursor-pointer items-center gap-1.5 px-1 text-xs text-ink-secondary">
        <input type="checkbox" bind:checked={autoscroll} class="accent-accent" />
        {m.logs_autoscroll()}
      </label>
      <Button variant="secondary" size="md" onclick={onclear}>
        {m.btn_clear()}
      </Button>
    </div>
  </div>

  <div
    bind:this={viewEl}
    style={`height: ${logHeight}px;`}
    class="min-h-[240px] max-h-[85vh] resize-y overflow-y-auto rounded-lg border border-line-subtle bg-surface-subtle p-3 font-mono text-xs leading-relaxed"
  >
    {#each filtered as entry, idx (idx)}
      <div class="whitespace-pre-wrap break-words py-0.5">
        <span class="mr-2 text-ink-muted">{entry.ts}</span>
        <span class={`mr-2 font-bold ${levelColor(entry.level)}`}>[{entry.level}]</span>
        <span class="text-ink">{entry.message}</span>
      </div>
    {/each}
  </div>
</div>
