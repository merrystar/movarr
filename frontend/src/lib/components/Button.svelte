<script lang="ts">
  import type { Snippet } from 'svelte';

  type Variant = 'primary' | 'secondary' | 'danger' | 'danger-soft' | 'ghost';
  type Size = 'xs' | 'sm' | 'md';

  interface Props {
    variant?: Variant;
    size?: Size;
    type?: 'button' | 'submit' | 'reset';
    disabled?: boolean;
    title?: string;
    class?: string;
    onclick?: (e: MouseEvent) => void;
    children: Snippet;
  }

  let {
    variant = 'secondary',
    size = 'sm',
    type = 'button',
    disabled = false,
    title,
    class: extraClass = '',
    onclick,
    children,
  }: Props = $props();

  const SIZE_CLS: Record<Size, string> = {
    xs: 'h-[30px] px-2.5 text-xs',
    sm: 'h-[34px] px-3.5 text-xs',
    md: 'h-[38px] px-3.5 text-xs',
  };

  const VARIANT_CLS: Record<Variant, string> = {
    primary: 'bg-accent text-accent-fg hover:bg-accent-hover',
    secondary: 'border border-line bg-surface-muted text-ink hover:bg-surface-hover-strong',
    danger: 'bg-danger text-white hover:bg-danger-hover',
    'danger-soft': 'border border-danger/40 bg-danger-soft text-danger-ink hover:bg-danger/20',
    ghost: 'text-ink-muted hover:bg-surface-hover hover:text-ink',
  };
</script>

<button
  {type}
  {disabled}
  data-tooltip={title || undefined}
  aria-label={title || undefined}
  {onclick}
  class={`inline-flex items-center justify-center gap-1.5 rounded-lg font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${SIZE_CLS[size]} ${VARIANT_CLS[variant]} ${extraClass}`}
>
  {@render children()}
</button>
