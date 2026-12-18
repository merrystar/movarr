<script lang="ts">
  import * as m from '../../paraglide/messages';
  import type { SettingsRecommendation } from '../types';

  let {
    recommendations,
    runningId = null,
    onrundryrun,
    onopenjobs,
    ondismiss,
  }: {
    recommendations: SettingsRecommendation[];
    runningId?: string | null;
    onrundryrun: (rec: SettingsRecommendation) => void;
    onopenjobs: (rec: SettingsRecommendation) => void;
    ondismiss: (recId: string) => void;
  } = $props();

  function bannerTitle(rec: SettingsRecommendation): string {
    if (rec.id === 'refresh_metadata') return m.refresh_banner_title();
    return m.reorg_banner_title();
  }

  function bannerDesc(rec: SettingsRecommendation): string {
    const categories = rec.categories.join(', ');
    if (rec.id === 'refresh_metadata') {
      return m.refresh_banner_desc({ categories, count: rec.count });
    }
    if (rec.count > 0) {
      return m.reorg_banner_desc_count({ categories, count: rec.count });
    }
    return m.reorg_banner_desc_existing({ categories });
  }
</script>

{#if recommendations.length > 0}
  <div class="mb-4 space-y-2.5">
    {#each recommendations as rec (rec.id)}
      <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/40 bg-accent-soft px-4 py-3">
        <div class="min-w-0">
          <div class="text-xs font-semibold text-accent-ink">{bannerTitle(rec)}</div>
          <div class="mt-0.5 text-xs text-ink-secondary">{bannerDesc(rec)}</div>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={runningId !== null}
            onclick={() => onrundryrun(rec)}
            class="h-[32px] rounded-lg bg-accent px-3 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {m.reorg_banner_dry_run()}
          </button>
          <button
            type="button"
            onclick={() => onopenjobs(rec)}
            class="h-[32px] rounded-lg border border-line bg-surface px-3 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover"
          >
            {m.reorg_banner_open_jobs()}
          </button>
          <button
            type="button"
            onclick={() => ondismiss(rec.id)}
            class="h-[32px] rounded-lg px-2.5 text-xs font-medium text-ink-muted hover:text-ink"
          >
            {m.reorg_banner_dismiss()}
          </button>
        </div>
      </div>
    {/each}
  </div>
{/if}
