<script lang="ts">
  import { Check, ChevronDown, Search } from 'lucide-svelte';
  import * as m from '../../paraglide/messages';
  import DropdownMenu from './DropdownMenu.svelte';
  import type { SelectOption } from '../types';

  const AUTO_SEARCH_THRESHOLD = 8;

  interface Props {
    options: SelectOption[];
    value: string;
    placeholder?: string;
    searchPlaceholder?: string;
    searchable?: boolean | 'auto';
    disabled?: boolean;
    compact?: boolean;
    menuMinWidth?: number;
    onchange?: (value: string) => void;
  }

  let {
    options,
    value = $bindable(''),
    placeholder = '',
    searchPlaceholder = '',
    searchable = 'auto',
    disabled = false,
    compact = false,
    menuMinWidth = 180,
    onchange,
  }: Props = $props();

  const showSearch = $derived(
    searchable === 'auto' ? options.length >= AUTO_SEARCH_THRESHOLD : searchable
  );

  let open = $state(false);
  let query = $state('');
  let highlightIdx = $state(0);
  let containerEl: HTMLDivElement | undefined = $state();
  let triggerEl: HTMLButtonElement | undefined = $state();
  let searchInputEl: HTMLInputElement | undefined = $state();

  const hasSelection = $derived(
    options.some((o) => o.value === value) || Boolean(value)
  );
  const selectedLabel = $derived(
    options.find((o) => o.value === value)?.label ?? (value || placeholder || m.select_placeholder())
  );

  const filtered = $derived(
    query.trim()
      ? options.filter((o) =>
          o.label.toLowerCase().includes(query.trim().toLowerCase()) ||
          o.value.toLowerCase().includes(query.trim().toLowerCase())
        )
      : options
  );

  const estHeight = $derived(Math.min(280, Math.max(80, filtered.length * 34 + (showSearch ? 42 : 12))));

  function toggleOpen() {
    if (disabled) return;
    open = !open;
    if (open) {
      query = '';
      highlightIdx = Math.max(0, filtered.findIndex((o) => o.value === value));
      if (showSearch) {
        queueMicrotask(() => searchInputEl?.focus({ preventScroll: true }));
      }
    }
  }

  function selectOption(opt: SelectOption) {
    value = opt.value;
    open = false;
    query = '';
    onchange?.(opt.value);
  }

  function handleKeydown(e: KeyboardEvent) {
    if (!open) return;
    if (e.key === 'Escape') {
      open = false;
      e.preventDefault();
      e.stopPropagation();
    } else if (e.key === 'ArrowDown') {
      highlightIdx = Math.min(filtered.length - 1, highlightIdx + 1);
      e.preventDefault();
    } else if (e.key === 'ArrowUp') {
      highlightIdx = Math.max(0, highlightIdx - 1);
      e.preventDefault();
    } else if (e.key === 'Enter' && filtered[highlightIdx]) {
      selectOption(filtered[highlightIdx]);
      e.preventDefault();
    }
  }
</script>

<div
  class="relative w-full"
  role="combobox"
  aria-expanded={open}
  aria-haspopup="listbox"
  aria-controls="select-listbox"
  tabindex="-1"
  bind:this={containerEl}
  onkeydown={handleKeydown}
>
  <button
    bind:this={triggerEl}
    type="button"
    {disabled}
    title={hasSelection ? selectedLabel : undefined}
    onclick={toggleOpen}
    class={`flex w-full items-center justify-between gap-2 rounded-lg border border-line bg-surface-subtle text-left text-ink transition-colors focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${
      compact ? 'h-[30px] px-2.5 text-xs' : 'h-[38px] px-3 text-sm'
    }`}
  >
    <span class={`truncate ${hasSelection ? '' : 'text-ink-muted'}`}>{selectedLabel}</span>
    <ChevronDown class={`shrink-0 text-ink-muted transition-transform ${open ? 'rotate-180' : ''} ${compact ? 'h-3.5 w-3.5' : 'h-4 w-4'}`} />
  </button>

  <DropdownMenu
    {open}
    anchor={triggerEl}
    container={containerEl}
    minWidth={menuMinWidth}
    estimatedHeight={estHeight}
    fitContent={true}
    onclose={() => { open = false; }}
  >
      {#if showSearch}
        <div class="flex items-center gap-2 border-b border-line-subtle px-2.5 py-2">
          <Search class="h-3.5 w-3.5 shrink-0 text-ink-muted" />
          <input
            bind:this={searchInputEl}
            bind:value={query}
            type="text"
            placeholder={searchPlaceholder || m.select_search_placeholder()}
            oninput={() => { highlightIdx = 0; }}
            class="w-full bg-transparent text-xs text-ink placeholder-ink-muted focus:outline-none"
          />
        </div>
      {/if}

      <div class="max-h-60 overflow-y-auto py-1">
        {#if filtered.length === 0}
          <div class="px-3 py-2 text-xs text-ink-muted">{m.select_no_matches()}</div>
        {:else}
          {#each filtered as opt, idx (opt.value + ':' + idx)}
            <button
              type="button"
              title={opt.label}
              onclick={() => selectOption(opt)}
              onmouseenter={() => { highlightIdx = idx; }}
              class={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm transition-colors ${
                idx === highlightIdx ? 'bg-accent-soft text-accent-ink' : 'text-ink hover:bg-surface-hover'
              }`}
            >
              <span class="truncate">{opt.label}</span>
              {#if opt.value === value}
                <Check class="h-3.5 w-3.5 shrink-0 text-accent" />
              {/if}
            </button>
          {/each}
        {/if}
      </div>
  </DropdownMenu>
</div>
