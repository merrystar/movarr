<script lang="ts">
  import type { Snippet } from 'svelte';

  interface Props {
    variant?: 'neutral' | 'code' | 'accent' | 'success' | 'warn' | 'danger' | 'badge';
    shape?: 'pill' | 'tag';
    size?: 'xs' | 'sm' | 'badge';
    class?: string;
    title?: string;
    children: Snippet;
  }

  let {
    variant = 'neutral',
    shape = 'pill',
    size = 'xs',
    class: extraClass = '',
    title,
    children,
  }: Props = $props();

  const variantClass: Record<NonNullable<Props['variant']>, string> = {
    neutral: 'bg-surface-muted text-ink-secondary',
    code: 'bg-surface-muted font-mono text-ink-secondary',
    accent: 'bg-accent-soft text-accent-ink',
    success: 'bg-success-soft text-success-ink',
    warn: 'bg-warn-soft text-warn-ink',
    danger: 'bg-danger-soft text-danger-ink',
    badge: 'bg-danger text-white font-bold leading-none justify-center',
  };

  const shapeClass: Record<NonNullable<Props['shape']>, string> = {
    pill: 'rounded-full',
    tag: 'rounded-md',
  };

  const sizeClass: Record<NonNullable<Props['size']>, string> = {
    xs: 'px-2 py-0.5 text-[11px]',
    sm: 'px-2.5 py-0.5 text-xs',
    badge: 'h-[18px] min-w-[18px] px-1 text-[11px]',
  };
</script>

<span
  data-tooltip={title || undefined}
  class={`inline-flex items-center gap-1 font-semibold ${shapeClass[shape]} ${sizeClass[size]} ${variantClass[variant]} ${extraClass}`}
>
  {@render children()}
</span>
