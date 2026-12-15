<script lang="ts">
  import * as m from '../../paraglide/messages';
  import PasswordInput from './PasswordInput.svelte';
  import type { SecretSummary } from '../types';

  interface Props {
    secretKey: string;
    label: string;
    description?: string;
    placeholder?: string;
    secrets: SecretSummary[];
    draftValue?: string;
    oninput: (value: string) => void;
  }

  let {
    secretKey,
    label,
    description = '',
    placeholder = '',
    secrets,
    draftValue = undefined,
    oninput,
  }: Props = $props();

  const meta = $derived(secrets.find((s) => s.key === secretKey));
  const displayValue = $derived(draftValue !== undefined ? draftValue : (meta?.value ?? ''));

  const URL_RE = /(\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|https?:\/\/[A-Za-z0-9._~:/?#[\]@!$&'*+,;=-]+|(?:www\.)?(?:themoviedb\.org|omdbapi\.com)\/[A-Za-z0-9._~:/?#[\]@!$&'*+,;=-]+)/g;

  const descParts = $derived.by(() => {
    if (!description) return [] as Array<{ text: string; href?: string }>;
    const parts: Array<{ text: string; href?: string }> = [];
    let last = 0;
    for (const match of description.matchAll(URL_RE)) {
      const idx = match.index ?? 0;
      if (idx > last) {
        parts.push({ text: description.slice(last, idx) });
      }
      if (match[2] && match[3]) {
        parts.push({ text: match[2], href: match[3] });
        last = idx + match[0].length;
        continue;
      }
      let raw = match[0];
      // Trim trailing sentence punctuation (e.g. '.' at end of English sentence)
      while (raw.endsWith('.') || raw.endsWith(',')) {
        raw = raw.slice(0, -1);
      }
      const href = raw.startsWith('http') ? raw : `https://www.${raw.replace(/^www\./, '')}`;
      parts.push({ text: raw, href });
      last = idx + raw.length;
    }
    if (last < description.length) {
      parts.push({ text: description.slice(last) });
    }
    return parts;
  });
</script>

<div class="flex flex-col gap-1">
  <div class="flex flex-wrap items-center justify-between gap-2">
    <span class="text-xs font-medium text-ink-secondary">{label}</span>
    {#if meta}
      <div class="flex items-center gap-1.5">
        {#if meta.source === 'env'}
          <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">
            {m.badge_from_env()}
          </span>
        {/if}
        <span
          class={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
            meta.configured
              ? 'bg-success-soft text-success-ink'
              : 'bg-surface-muted text-ink-muted'
          }`}
        >
          {meta.configured ? m.secret_configured() : m.secret_not_set()}
        </span>
      </div>
    {/if}
  </div>
  {#if descParts.length > 0}
    <p class="text-[11px] text-ink-muted">
      {#each descParts as part}
        {#if part.href}
          <a
            href={part.href}
            target="_blank"
            rel="noopener noreferrer"
            class="font-medium text-accent underline underline-offset-2 hover:opacity-80"
          >{part.text}</a>
        {:else}
          {part.text}
        {/if}
      {/each}
    </p>
  {/if}
  <div class="flex items-center gap-1.5">
    <div class="flex-1 min-w-0">
      <PasswordInput
        value={displayValue}
        placeholder={placeholder || m.secret_placeholder()}
        {oninput}
      />
    </div>
    {#if displayValue.trim().length > 0 && meta?.source !== 'env'}
      <button
        type="button"
        onclick={() => oninput('')}
        class="h-[38px] shrink-0 rounded-lg bg-danger px-2.5 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
      >
        {m.secret_clear()}
      </button>
    {/if}
  </div>
</div>
