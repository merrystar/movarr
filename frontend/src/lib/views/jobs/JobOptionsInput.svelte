<script lang="ts">
  import { CircleHelp } from 'lucide-svelte';
  import * as m from '../../../paraglide/messages';
  import MultiSelect from '../../components/MultiSelect.svelte';
  import type { JobOptionFlag, JobOptionValue, SelectOption } from '../../types';
  import { formatJobOptionLabel, formatJobOptionTooltip } from './jobFormatters';

  let {
    idPrefix,
    options,
    values,
    categoryOptions = [],
    disabled = false,
    layout = 'inline',
    onchange,
  }: {
    idPrefix: string;
    options: JobOptionFlag[];
    values: Record<string, JobOptionValue>;
    categoryOptions?: SelectOption[];
    disabled?: boolean;
    layout?: 'inline' | 'stacked';
    onchange: (key: string, val: JobOptionValue) => void;
  } = $props();

  const booleanOpts = $derived(options.filter((o) => o.type !== 'categories'));
  const categoryOpts = $derived(options.filter((o) => o.type === 'categories'));
</script>

<div class={layout === 'stacked' ? 'space-y-2.5' : 'mt-2 space-y-2'}>
  {#if booleanOpts.length > 0}
    <div class={layout === 'stacked' ? 'space-y-2' : 'flex flex-wrap items-center gap-4'}>
      {#each booleanOpts as opt (opt.key)}
        {@const checked = Boolean(values[opt.key] ?? opt.default)}
        <div class="flex items-center gap-2">
          <input
            id={`${idPrefix}-${opt.key}`}
            type="checkbox"
            {checked}
            {disabled}
            onchange={(e) => onchange(opt.key, (e.currentTarget as HTMLInputElement).checked)}
            class="cursor-pointer accent-accent"
          />
          <label
            for={`${idPrefix}-${opt.key}`}
            class="cursor-pointer text-xs font-medium text-ink-secondary"
          >
            {formatJobOptionLabel(opt)}
          </label>
          {#if formatJobOptionTooltip(opt.key)}
            <span
              data-tooltip={formatJobOptionTooltip(opt.key)}
              aria-label={formatJobOptionTooltip(opt.key)}
              class="inline-flex cursor-help items-center text-ink-muted transition-colors hover:text-accent"
            >
              <CircleHelp class="h-3.5 w-3.5" />
            </span>
          {/if}
        </div>
      {/each}
    </div>
  {/if}

  {#each categoryOpts as opt (opt.key)}
    {@const selectedIds = Array.isArray(values[opt.key]) ? (values[opt.key] as string[]) : []}
    <div class={layout === 'stacked' ? 'space-y-1' : 'max-w-md space-y-1'}>
      <div class="flex items-center gap-1.5">
        <span class="text-xs font-medium text-ink-secondary">{formatJobOptionLabel(opt)}</span>
        {#if formatJobOptionTooltip(opt.key)}
          <span
            data-tooltip={formatJobOptionTooltip(opt.key)}
            aria-label={formatJobOptionTooltip(opt.key)}
            class="inline-flex cursor-help items-center text-ink-muted transition-colors hover:text-accent"
          >
            <CircleHelp class="h-3.5 w-3.5" />
          </span>
        {/if}
      </div>
      <div class={disabled ? 'pointer-events-none opacity-60' : ''}>
        <MultiSelect
          options={categoryOptions}
          values={selectedIds}
          placeholder={m.job_opt_all_categories()}
          searchPlaceholder={m.job_opt_search_categories()}
          allowCustom={false}
          onvalues={(next) => onchange(opt.key, next)}
        />
      </div>
    </div>
  {/each}
</div>
