<script lang="ts">
  import type { Snippet } from 'svelte';
  import { fade, fly } from 'svelte/transition';

  interface Props {
    open: boolean;
    title: string;
    maxWidth?: string;
    onclose?: () => void;
    children: Snippet;
    actions?: Snippet;
  }

  let {
    open,
    title,
    maxWidth = 'max-w-md',
    onclose,
    children,
    actions,
  }: Props = $props();

  // Mount modal directly under document.body so ancestor CSS transforms (e.g. .page-enter) never trap position:fixed
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return {
      destroy() {
        node.remove();
      },
    };
  }

  function handleKeydown(e: KeyboardEvent) {
    if (open && e.key === 'Escape' && onclose) {
      e.preventDefault();
      onclose();
    }
  }
</script>

<svelte:window onkeydown={handleKeydown} />

{#if open}
  <div
    use:portal
    transition:fade={{ duration: 140 }}
    role="dialog"
    aria-modal="true"
    aria-label={title}
    tabindex="-1"
    onclick={(e) => {
      if (e.target === e.currentTarget && onclose) onclose();
    }}
    onkeydown={(e) => {
      if (e.key === 'Escape' && onclose) onclose();
    }}
    class="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 px-4 pt-12 pb-8 backdrop-blur-[2px] sm:pt-16"
  >
    <div
      transition:fly={{ y: -16, duration: 180 }}
      class={`w-full ${maxWidth} rounded-xl border border-line bg-surface p-5 shadow-2xl`}
    >
      <h3 class="text-base font-semibold text-ink">{title}</h3>
      <div class="mt-2 text-xs leading-relaxed text-ink-secondary">
        {@render children()}
      </div>
      {#if actions}
        <div class="mt-5 flex flex-wrap justify-end gap-2">
          {@render actions()}
        </div>
      {/if}
    </div>
  </div>
{/if}
