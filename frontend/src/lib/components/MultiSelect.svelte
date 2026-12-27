<script lang="ts">
  import { Check, ChevronDown, Search, X } from 'lucide-svelte';
  import * as m from '../../paraglide/messages';
  import Chip from './Chip.svelte';
  import DropdownMenu from './DropdownMenu.svelte';
  import type { SelectOption } from '../types';

  const AUTO_SEARCH_THRESHOLD = 8;

  interface Props {
    options: SelectOption[];
    values: string[];
    placeholder?: string;
    searchPlaceholder?: string;
    searchable?: boolean | 'auto';
    allowCustom?: boolean;
    showValueInDropdown?: boolean;
    onvalues?: (values: string[]) => void;
  }

  let {
    options,
    values = $bindable<string[]>([]),
    placeholder = '',
    searchPlaceholder = '',
    searchable = 'auto',
    allowCustom = true,
    showValueInDropdown = false,
    onvalues,
  }: Props = $props();

  let open = $state(false);
  let query = $state('');
  let containerEl: HTMLDivElement | undefined = $state();
  let triggerEl: HTMLButtonElement | undefined = $state();
  let searchInputEl: HTMLInputElement | undefined = $state();

  const mergedOptions = $derived.by<SelectOption[]>(() => {
    const map = new Map<string, SelectOption>();
    for (const o of options) map.set(o.value, o);
    for (const v of values) {
      if (!map.has(v)) map.set(v, { value: v, label: v });
    }
    return Array.from(map.values());
  });

  const filtered = $derived(
    query.trim()
      ? mergedOptions.filter((o) =>
          o.label.toLowerCase().includes(query.trim().toLowerCase()) ||
          o.value.toLowerCase().includes(query.trim().toLowerCase())
        )
      : mergedOptions
  );

  const showSearch = $derived(
    allowCustom
      ? true
      : searchable === 'auto'
        ? mergedOptions.length >= AUTO_SEARCH_THRESHOLD
        : searchable
  );

  const canAddCustom = $derived(
    allowCustom &&
      query.trim().length > 0 &&
      !mergedOptions.some((o) => o.value.toLowerCase() === query.trim().toLowerCase())
  );

  function labelOf(val: string): string {
    return mergedOptions.find((o) => o.value === val)?.label ?? val;
  }

  function toggleOpen() {
    open = !open;
    if (open) {
      query = '';
      if (showSearch) {
        queueMicrotask(() => searchInputEl?.focus({ preventScroll: true }));
      }
    }
  }

  function toggleValue(val: string) {
    if (values.includes(val)) {
      values = values.filter((v) => v !== val);
    } else {
      values = [...values, val];
    }
    onvalues?.(values);
  }

  function removeValue(val: string, e: MouseEvent) {
    e.stopPropagation();
    values = values.filter((v) => v !== val);
    onvalues?.(values);
  }

  function addCustom() {
    const trimmed = query.trim();
    if (!trimmed) return;
    if (!values.includes(trimmed)) {
      values = [...values, trimmed];
      onvalues?.(values);
    }
    query = '';
  }

  function handleKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      open = false;
      e.preventDefault();
      e.stopPropagation();
    } else if (e.key === 'Enter' && open && canAddCustom) {
      addCustom();
      e.preventDefault();
    }
  }
</script>

<div
  class="relative w-full"
  role="combobox"
  aria-expanded={open}
  aria-haspopup="listbox"
  aria-controls="multiselect-listbox"
  tabindex="-1"
  bind:this={containerEl}
  onkeydown={handleKeydown}
>
  <button
    bind:this={triggerEl}
    type="button"
    onclick={toggleOpen}
    class="flex min-h-[38px] w-full items-center justify-between gap-2 rounded-lg border border-line bg-surface-subtle px-2.5 py-1.5 text-left text-sm text-ink transition-colors focus:border-accent focus:outline-none"
  >
    <div class="flex flex-wrap items-center gap-1.5">
      {#if values.length === 0}
        <span class="px-0.5 text-ink-muted">{placeholder || m.select_all_no_filter()}</span>
      {:else}
        {#each values as val (val)}
          <span class="inline-flex items-center gap-1 rounded-md bg-accent-soft px-2 py-0.5 text-xs font-medium text-accent-ink">
            {labelOf(val)}
            <span
              role="button"
              tabindex="0"
              onclick={(e) => removeValue(val, e)}
              onkeydown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleValue(val); } }}
              class="rounded hover:bg-accent-soft hover:text-white"
            >
              <X class="h-3 w-3" />
            </span>
          </span>
        {/each}
      {/if}
    </div>
    <ChevronDown class={`h-4 w-4 shrink-0 text-ink-muted transition-transform ${open ? 'rotate-180' : ''}`} />
  </button>

  <DropdownMenu
    {open}
    anchor={triggerEl}
    container={containerEl}
    minWidth={220}
    estimatedHeight={280}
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
            placeholder={searchPlaceholder || m.select_search_countries()}
            class="w-full bg-transparent text-xs text-ink placeholder-ink-muted focus:outline-none"
          />
        </div>
      {/if}

      <div class="max-h-60 overflow-y-auto py-1">
        {#if canAddCustom}
          <button
            type="button"
            onclick={addCustom}
            class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-medium text-accent-ink hover:bg-surface-hover"
          >
            {m.select_add_custom({ value: query.trim() })}
          </button>
        {/if}

        {#if filtered.length === 0 && !canAddCustom}
          <div class="px-3 py-2 text-xs text-ink-muted">{m.select_no_matches()}</div>
        {:else}
          {#each filtered as opt (opt.value)}
            {@const checked = values.includes(opt.value)}
            <button
              type="button"
              title={opt.label}
              onclick={() => toggleValue(opt.value)}
              class={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm transition-colors ${
                checked ? 'bg-accent-soft text-accent-ink' : 'text-ink hover:bg-surface-hover'
              }`}
            >
              <span class="truncate">
                {opt.label}
                {#if showValueInDropdown && opt.value !== opt.label}
                  <span class="ml-1 text-xs text-ink-muted">({opt.value})</span>
                {/if}
              </span>
              <span class="flex shrink-0 items-center gap-1.5">
                {#if opt.badge}
                  <Chip variant="neutral" size="xs">{opt.badge}</Chip>
                {/if}
                {#if checked}
                  <Check class="h-3.5 w-3.5 shrink-0 text-accent" />
                {/if}
              </span>
            </button>
          {/each}
        {/if}
      </div>
  </DropdownMenu>
</div>
