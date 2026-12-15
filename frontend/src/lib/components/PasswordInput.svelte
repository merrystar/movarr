<script lang="ts">
  import { Eye, EyeOff } from 'lucide-svelte';
  import * as m from '../../paraglide/messages';

  interface Props {
    value?: string;
    placeholder?: string;
    oninput?: (value: string) => void;
    onchange?: (value: string) => void;
  }

  let {
    value = '',
    placeholder = '',
    oninput,
    onchange,
  }: Props = $props();

  let visible = $state(false);
</script>

<div class="flex items-center gap-1.5">
  <input
    type={visible ? 'text' : 'password'}
    value={value ?? ''}
    {placeholder}
    autocomplete="new-password"
    oninput={(e) => oninput?.(e.currentTarget.value)}
    onchange={(e) => onchange?.(e.currentTarget.value)}
    class="field-input flex-1 min-w-0"
  />
  <button
    type="button"
    tabindex="-1"
    data-tooltip={visible ? m.pw_hide() : m.pw_show()}
    aria-label={visible ? m.pw_hide() : m.pw_show()}
    onclick={() => { visible = !visible; }}
    class="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-lg border border-line bg-surface-muted text-ink-secondary transition-colors hover:bg-surface-hover-strong hover:text-ink"
  >
    {#if visible}
      <EyeOff class="h-4 w-4" />
    {:else}
      <Eye class="h-4 w-4" />
    {/if}
  </button>
</div>
