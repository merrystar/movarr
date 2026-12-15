<script lang="ts">
  import type { Snippet } from 'svelte';

  interface Props {
    open: boolean;
    anchor: HTMLElement | undefined;
    container?: HTMLElement | undefined;
    minWidth?: number;
    estimatedHeight?: number;
    onclose: () => void;
    children: Snippet;
  }

  let {
    open,
    anchor,
    container,
    minWidth = 180,
    estimatedHeight = 260,
    onclose,
    children,
  }: Props = $props();

  let menuEl: HTMLDivElement | undefined = $state();

  function applyPosition(node: HTMLElement | undefined = menuEl) {
    if (!anchor || !node) return;
    const rect = anchor.getBoundingClientRect();
    const width = Math.min(Math.max(rect.width, minWidth), Math.max(220, window.innerWidth - 16));
    const spaceBelow = window.innerHeight - rect.bottom - 8;
    const spaceAbove = rect.top - 8;
    const openUp = spaceBelow < estimatedHeight && spaceAbove > spaceBelow;
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    const docWidth = Math.max(document.documentElement.clientWidth, document.documentElement.scrollWidth);
    const left = Math.max(8, Math.min(rect.left + scrollX, docWidth - width - 8));

    node.style.left = `${left}px`;
    node.style.width = `${width}px`;
    if (openUp) {
      node.style.top = `${Math.max(8, rect.top + scrollY - 4)}px`;
      node.style.transform = 'translateY(-100%)';
    } else {
      node.style.top = `${rect.bottom + scrollY + 4}px`;
      node.style.transform = '';
    }
  }

  // Mount dropdown directly under document.body with synchronous positioning so it never reflows at static flow
  function portal(node: HTMLElement) {
    applyPosition(node);
    document.body.appendChild(node);
    return {
      destroy() {
        node.remove();
      },
    };
  }

  $effect(() => {
    if (open && anchor && menuEl) {
      applyPosition(menuEl);
    }
  });

  function handleWindowClick(e: MouseEvent) {
    if (!open) return;
    const target = e.target as Node;
    const path = typeof e.composedPath === 'function' ? e.composedPath() : [];
    const insideAnchor = Boolean(
      container
        ? container.contains(target) || path.includes(container)
        : anchor && (anchor.contains(target) || path.includes(anchor))
    );
    const insideMenu = Boolean(menuEl && (menuEl.contains(target) || path.includes(menuEl)));
    if (!insideAnchor && !insideMenu) {
      onclose();
    }
  }

  function handleWindowResize() {
    if (!open) return;
    applyPosition();
  }
</script>

<svelte:window
  onclick={handleWindowClick}
  onresize={handleWindowResize}
/>

{#if open}
  <div
    use:portal
    bind:this={menuEl}
    class="absolute z-[60] overflow-hidden rounded-lg border border-line bg-surface shadow-xl"
  >
    {@render children()}
  </div>
{/if}
