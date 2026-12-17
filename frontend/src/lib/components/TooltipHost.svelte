<script lang="ts">
  import { onDestroy, onMount, tick } from 'svelte';

  let visible = $state(false);
  let text = $state('');
  let sub = $state('');
  let top = $state(0);
  let left = $state(0);
  let activeEl: HTMLElement | null = null;
  let tipEl: HTMLDivElement | undefined = $state();
  let showTimer: ReturnType<typeof setTimeout> | null = null;

  const SHOW_DELAY_MS = 150;
  const GAP_PX = 8;
  const EDGE_PAD_PX = 8;

  function clearTimer() {
    if (showTimer !== null) {
      clearTimeout(showTimer);
      showTimer = null;
    }
  }

  function hide() {
    clearTimer();
    activeEl = null;
    visible = false;
  }

  async function positionFor(el: HTMLElement) {
    await tick();
    if (!tipEl || activeEl !== el) return;
    const rect = el.getBoundingClientRect();
    const tipRect = tipEl.getBoundingClientRect();
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    const docWidth = Math.max(document.documentElement.clientWidth, document.documentElement.scrollWidth);
    const spaceAbove = rect.top - EDGE_PAD_PX;
    const spaceBelow = window.innerHeight - rect.bottom - EDGE_PAD_PX;

    let nextTop = rect.top + scrollY - tipRect.height - GAP_PX;
    if (spaceAbove < tipRect.height + GAP_PX && spaceBelow > spaceAbove) {
      nextTop = rect.bottom + scrollY + GAP_PX;
    }
    nextTop = Math.max(EDGE_PAD_PX, nextTop);

    let nextLeft = rect.left + scrollX + rect.width / 2 - tipRect.width / 2;
    nextLeft = Math.max(EDGE_PAD_PX, Math.min(docWidth - tipRect.width - EDGE_PAD_PX, nextLeft));

    top = Math.round(nextTop);
    left = Math.round(nextLeft);
  }

  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return {
      destroy() {
        node.remove();
      },
    };
  }

  function scheduleShow(el: HTMLElement) {
    const nextText = (el.getAttribute('data-tooltip') || '').trim();
    if (!nextText) return;
    const nextSub = (el.getAttribute('data-tooltip-sub') || '').trim();
    if (activeEl === el && visible && text === nextText && sub === nextSub) return;

    clearTimer();
    activeEl = el;
    text = nextText;
    sub = nextSub;

    showTimer = setTimeout(() => {
      if (activeEl !== el || !el.isConnected) return;
      visible = true;
      void positionFor(el);
    }, SHOW_DELAY_MS);
  }

  function handlePointerOver(e: PointerEvent) {
    if (e.pointerType === 'touch') return;
    const target = e.target as Element | null;
    const el = target?.closest?.('[data-tooltip]') as HTMLElement | null;
    if (el) {
      scheduleShow(el);
    } else if (activeEl) {
      hide();
    }
  }

  function handlePointerOut(e: PointerEvent) {
    if (!activeEl) return;
    const related = e.relatedTarget as Element | null;
    if (related && activeEl.contains(related)) return;
    const nextEl = related?.closest?.('[data-tooltip]') as HTMLElement | null;
    if (nextEl && nextEl !== activeEl) {
      scheduleShow(nextEl);
    } else if (!nextEl) {
      hide();
    }
  }

  function handleFocusIn(e: FocusEvent) {
    const target = e.target as Element | null;
    const el = target?.closest?.('[data-tooltip]') as HTMLElement | null;
    if (el) scheduleShow(el);
  }

  function handleFocusOut() {
    hide();
  }

  function handleDismiss() {
    if (visible || showTimer !== null) hide();
  }

  function handleKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') handleDismiss();
  }

  onMount(() => {
    document.addEventListener('pointerover', handlePointerOver, true);
    document.addEventListener('pointerout', handlePointerOut, true);
    document.addEventListener('pointerdown', handleDismiss, true);
    document.addEventListener('focusin', handleFocusIn, true);
    document.addEventListener('focusout', handleFocusOut, true);
    document.addEventListener('scroll', handleDismiss, true);
    document.addEventListener('keydown', handleKeydown, true);
  });

  onDestroy(() => {
    clearTimer();
    document.removeEventListener('pointerover', handlePointerOver, true);
    document.removeEventListener('pointerout', handlePointerOut, true);
    document.removeEventListener('pointerdown', handleDismiss, true);
    document.removeEventListener('focusin', handleFocusIn, true);
    document.removeEventListener('focusout', handleFocusOut, true);
    document.removeEventListener('scroll', handleDismiss, true);
    document.removeEventListener('keydown', handleKeydown, true);
  });
</script>

{#if visible && text}
  <div
    use:portal
    bind:this={tipEl}
    role="tooltip"
    style={`top: ${top}px; left: ${left}px;`}
    class="pointer-events-none absolute z-[80] max-w-xs rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[11px] leading-snug shadow-lg"
  >
    <div class={sub ? 'font-semibold text-ink' : 'font-medium text-ink'}>{text}</div>
    {#if sub}
      <div class="mt-0.5 text-ink-muted">{sub}</div>
    {/if}
  </div>
{/if}
