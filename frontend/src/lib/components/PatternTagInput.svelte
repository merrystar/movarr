<script lang="ts">
  import * as m from '../../paraglide/messages';

  interface Props {
    values: string[];
    placeholder?: string;
    regexTip?: string;
    addLabel?: string;
  }

  let {
    values = $bindable([]),
    placeholder = '',
    regexTip = m.adult_guard_regex_tip(),
    addLabel = m.btn_add(),
  }: Props = $props();

  let draft = $state('');
  let isRegexMode = $state(false);

  function isRegexPattern(pat: string): boolean {
    return pat.length >= 2 && pat.startsWith('/') && pat.endsWith('/');
  }

  function isGlobPattern(pat: string): boolean {
    return !isRegexPattern(pat) && (pat.includes('*') || pat.includes('?'));
  }

  function addItem() {
    let val = draft.trim();
    if (!val) return;
    if (isRegexMode && !isRegexPattern(val)) {
      val = `/${val}/`;
    }
    if (!values.includes(val)) {
      values = [...values, val];
    }
    draft = '';
  }

  function removeItem(idx: number) {
    values = values.filter((_, i) => i !== idx);
  }
</script>

<div class="space-y-2">
  {#if values.length > 0}
    <div class="flex flex-wrap gap-1.5">
      {#each values as pat, idx (`${pat}-${idx}`)}
        {@const isRe = isRegexPattern(pat)}
        {@const isGlob = isGlobPattern(pat)}
        <span
          class={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[11px] ${
            isRe
              ? 'border-accent/40 bg-accent-soft text-accent-ink'
              : isGlob
                ? 'border-warn-ink/30 bg-warn-soft text-warn-ink'
                : 'border-line bg-surface-muted text-ink-secondary'
          }`}
        >
          {#if isRe}
            <span class="rounded bg-accent/15 px-1 text-[9px] font-bold uppercase tracking-wider text-accent">RE</span>
          {:else if isGlob}
            <span class="rounded bg-warn-ink/15 px-1 text-[9px] font-bold uppercase tracking-wider text-warn-ink">GLOB</span>
          {/if}
          <span>{pat}</span>
          <button
            type="button"
            aria-label={`Remove ${pat}`}
            onclick={() => removeItem(idx)}
            class="ml-0.5 text-ink-muted hover:text-danger-ink"
          >
            ×
          </button>
        </span>
      {/each}
    </div>
  {/if}

  <div class="flex gap-2">
    <input
      type="text"
      bind:value={draft}
      onkeydown={(e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          addItem();
        }
      }}
      {placeholder}
      class="field-input flex-1 font-mono text-xs"
    />
    <button
      type="button"
      data-tooltip={regexTip}
      aria-pressed={isRegexMode}
      onclick={() => { isRegexMode = !isRegexMode; }}
      class={`h-[38px] shrink-0 rounded-lg border px-2.5 font-mono text-xs font-bold transition-colors ${
        isRegexMode
          ? 'border-accent bg-accent-soft text-accent-ink'
          : 'border-line bg-surface-muted text-ink-muted hover:bg-surface-hover-strong hover:text-ink'
      }`}
    >
      .*
    </button>
    <button
      type="button"
      onclick={addItem}
      class="h-[38px] shrink-0 rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
    >
      {addLabel}
    </button>
  </div>
</div>
